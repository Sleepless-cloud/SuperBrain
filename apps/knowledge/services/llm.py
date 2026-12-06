import logging
import os
import re
from time import monotonic

from django.conf import settings

from .agent_runtime import AgentCancelled, BudgetExceeded, ModelCallError, current_runtime
from .model_config import default_provider, provider_overrides, resolve_provider

logger = logging.getLogger(__name__)


def get_provider_config(provider: str | None = None) -> dict:
    """获取指定 LLM 提供商配置（参考 CircuitEval LLM_PROVIDERS 结构）。"""
    providers = getattr(settings, 'LLM_PROVIDERS', {})
    name = resolve_provider(provider)
    config = {**providers.get(name, {}), **provider_overrides(name)}
    config['provider'] = name

    env_key = f'{name.upper()}_API_KEY'
    api_key = (config.get('api_key') or os.getenv(env_key) or '').strip()
    if api_key:
        config['api_key'] = api_key
    return config


def llm_available(provider: str | None = None) -> bool:
    config = get_provider_config(provider)
    return bool(config.get('api_key'))


def list_providers() -> list[dict]:
    """列出已配置的 LLM 提供商及可用状态。"""
    providers = getattr(settings, 'LLM_PROVIDERS', {})
    default = default_provider()
    items = []
    for key, cfg in providers.items():
        if key == 'default_provider' or not isinstance(cfg, dict):
            continue
        cfg = get_provider_config(key)
        items.append({
            'id': key,
            'name': cfg.get('name', key),
            'model': cfg.get('model', ''),
            'api_base': cfg.get('api_base', ''),
            'available': llm_available(key),
            'is_default': key == default,
            'supports_thinking': supports_thinking(cfg),
            'omit_temperature': bool(cfg.get('omit_temperature', False)),
            'reasoning_effort': cfg.get('reasoning_effort', ''),
        })
    return items


def get_active_provider() -> dict:
    """返回当前默认提供商信息。"""
    config = get_provider_config()
    return {
        'id': config.get('provider'),
        'name': config.get('name'),
        'model': config.get('model'),
        'available': llm_available(),
        'supports_thinking': supports_thinking(config),
    }


def supports_thinking(config: dict) -> bool:
    """保守识别已知思考模型；部署方也可显式覆盖，不向旧模型发送思考参数。"""
    explicit = config.get('supports_thinking')
    if type(explicit) is bool:
        return explicit
    model = config.get('model', '').lower()
    return (config.get('provider') == 'deepseek' or
            (config.get('provider') == 'openai' and bool(re.match(r'^(?:o[1-9]|gpt-[5-9])', model))) or
            any(part in model for part in ('reasoner', 'thinking', 'qwen3', 'glm-4.5', 'glm-4.6', 'glm-4.7', 'glm-5')))


def identity_prompt(config):
    return ('\n运行时身份（由应用配置提供，不是检索资料）：你是 SuperBrain 学习与记忆助手，'
            f"本次实际调用的服务商是 {config.get('name') or config['provider']}，模型标识是 {config.get('model')}。"
            '用户问你是谁、确认模型名或比较身份时，准确使用以上信息；'
            '模型标识是部署配置，不能声称独立验证了供应商内部权重。'
            '不要把文档中的人物、模型或代理当成你自己。')


def completion_arguments(config, messages, temperature, tokens, thinking=False):
    """Provider-specific parameters are applied to streaming and ordinary calls alike."""
    model = config.get('model', '')
    arguments = {'model': model, 'messages': messages}
    modern_openai = config['provider'] == 'openai'
    reasoning_openai = modern_openai and bool(re.match(r'^(?:o[1-9]|gpt-[5-9])', model))
    arguments['max_completion_tokens' if modern_openai else 'max_tokens'] = tokens
    if not config.get('omit_temperature') and not reasoning_openai:
        arguments['temperature'] = temperature
    if reasoning_openai:
        arguments['reasoning_effort'] = (config.get('reasoning_effort') or 'high') if thinking else 'low'
    elif modern_openai and config.get('reasoning_effort'):
        arguments['reasoning_effort'] = config['reasoning_effort']
    if supports_thinking(config):
        if config['provider'] == 'qwen':
            arguments['extra_body'] = {'enable_thinking': thinking}
        elif config['provider'] in ('deepseek', 'zhipu') and 'reasoner' not in model:
            arguments['extra_body'] = {'thinking': {'type': 'enabled' if thinking else 'disabled'}}
    return arguments


def _read_usage(call, usage):
    if call is not None and usage is not None:
        call.update(prompt_tokens=getattr(usage, 'prompt_tokens', None),
                    completion_tokens=getattr(usage, 'completion_tokens', None))


def _stream_completion(client, config, arguments, runtime, call):
    """转发供应商的真实增量，规划 JSON 和核验内容不会经此函数发送。"""
    if config.get('provider') in ('deepseek', 'openai', 'qwen'):
        arguments['stream_options'] = {'include_usage': True}
    runtime.emit('answer_start', stage=runtime.stage, model=config.get('model'),
                 provisional=runtime.stage == 'rag.generate')
    fragments = []
    stream = client.chat.completions.create(**arguments, stream=True)
    runtime.add_closer(stream.close)
    try:
        for chunk in stream:
            runtime.check()
            _read_usage(call, getattr(chunk, 'usage', None))
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            reasoning = getattr(delta, 'reasoning_content', None)
            if isinstance(reasoning, str) and reasoning:
                runtime.emit('reasoning_delta', text=reasoning)
            content = getattr(delta, 'content', None)
            if isinstance(content, str) and content:
                fragments.append(content)
                runtime.emit('answer_delta', text=content)
        runtime.check()
    finally:
        runtime.remove_closer(stream.close)
        stream.close()
    return ''.join(fragments)


AGENT_FAILED = 'Agent 调用失败，请配置 API Key 后重试'


def require_llm(provider: str | None = None) -> None:
    if not llm_available(provider):
        raise ModelCallError(AGENT_FAILED, 'model_unavailable')


def call_llm_required(
    system_prompt: str,
    user_prompt: str,
    provider: str | None = None,
    *,
    temperature: float | None = None,
    max_tokens: int | None = None,
    timeout: float = 120.0,
    max_retries: int = 1,
) -> str:
    """调用 LLM，未配置或调用失败时抛出 ValueError。"""
    require_llm(provider)
    result = call_llm(
        system_prompt,
        user_prompt,
        provider,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout=timeout,
        max_retries=max_retries,
    )
    if not result or not result.strip():
        raise ModelCallError('模型未返回有效内容，请重试', 'empty_response')
    return result.strip()


def call_llm(
    system_prompt: str,
    user_prompt: str,
    provider: str | None = None,
    *,
    temperature: float | None = None,
    max_tokens: int | None = None,
    timeout: float = 120.0,
    max_retries: int = 1,
) -> str | None:
    """调用 OpenAI 兼容接口（默认智谱 GLM）。"""
    config = get_provider_config(provider)
    api_key = config.get('api_key')
    if not api_key:
        logger.info('LLM 未配置 API Key，跳过调用 (provider=%s)', config.get('provider'))
        return None

    api_base = config.get('api_base', 'https://open.bigmodel.cn/api/paas/v4')
    model = config.get('model', 'glm-4-flash')
    temp = temperature if temperature is not None else config.get('temperature', 0.7)
    tokens = max_tokens if max_tokens is not None else config.get('max_tokens', 4096)

    runtime = current_runtime()
    call = runtime.begin_call(config.get('provider'), model) if runtime else None
    if runtime:
        timeout = min(timeout, runtime.check())
        # SDK 内部重试不计入单次 create；统一调度时禁用，确保调用预算可计数。
        max_retries = 0
    started = monotonic()
    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key, base_url=api_base, timeout=timeout, max_retries=max_retries)
        if runtime:
            runtime.add_closer(client.close)
        visible = runtime and runtime.streaming and runtime.stage in ('rag.generate', 'rag.fallback', 'dispatch')
        messages = [
                {'role': 'system', 'content': system_prompt + identity_prompt(config)},
        ]
        if runtime and runtime.stage in ('rag.fallback', 'rag.generate'):
            messages.extend(runtime.history)
        messages.append({'role': 'user', 'content': user_prompt})
        arguments = completion_arguments(config, messages, temp, tokens, runtime.thinking if runtime else False)
        if visible:
            content = _stream_completion(client, config, arguments, runtime, call)
        else:
            resp = client.chat.completions.create(**arguments)
            content = resp.choices[0].message.content
            _read_usage(call, resp.usage)
        if call is not None:
            call['status'] = 'completed' if content and content.strip() else 'empty_response'
        logger.info(
            'LLM 调用成功 provider=%s model=%s chars=%s',
            config.get('provider'), model, len(content or ''),
        )
        return content
    except Exception as exc:
        if isinstance(exc, AgentCancelled) or (runtime and runtime.cancel_event.is_set()):
            if call is not None:
                call.update(status='cancelled', error_code='cancelled')
            raise AgentCancelled('已停止本次生成') from exc
        if isinstance(exc, BudgetExceeded):
            if call is not None:
                call.update(status='budget_exceeded', error_code='budget_exceeded')
            raise
        status = getattr(exc, 'status_code', None)
        code = ('model_timeout' if 'timeout' in type(exc).__name__.lower() else
                'model_rate_limited' if status == 429 else
                'model_auth_error' if status in (401, 403) else 'model_error')
        if call is not None:
            call.update(status='failed', error_code=code)
        logger.exception(
            'LLM 调用失败 provider=%s model=%s: %s',
            config.get('provider'), model, exc,
        )
        messages = {
            'model_timeout': '模型请求超时，请稍后重试',
            'model_rate_limited': '模型服务限流，请稍后重试',
            'model_auth_error': '模型服务认证失败，请检查 API Key 和权限',
        }
        raise ModelCallError(messages.get(code, '模型服务调用失败，请稍后重试'), code) from exc
    finally:
        if call is not None:
            call['elapsed_ms'] = round((monotonic() - started) * 1000)
        if 'client' in locals():
            if runtime:
                runtime.remove_closer(client.close)
            client.close()
