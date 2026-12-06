"""Bounded plan/execute orchestration over the existing generation services."""
import json
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from time import monotonic
from typing import Callable, TypedDict

from django.conf import settings
from django.utils import timezone
from langgraph.graph import END, START, StateGraph

from apps.knowledge.models import AgentRun, Document, MemoryTrace
from . import generator
from .agent_runtime import AgentCancelled, AgentRuntime, BudgetExceeded, agent_stage, runtime_scope
from .llm import call_llm_required
from .question_parser import parse_questions
from .rag import is_direct_conversation
from .rag import is_model_identity
from .model_config import model_scope, resolve_provider

logger = logging.getLogger(__name__)


class OrchestrationError(ValueError):
    def __init__(self, message: str, run: dict):
        super().__init__(message)
        self.run = run


def _generated(gen, options: dict) -> dict:
    content = {
        'id': gen.id, 'title': gen.title, 'type': gen.gen_type,
        'content': gen.content, 'used_llm': gen.used_llm,
        'citations': gen.citations, 'rag': gen.rag_metadata,
        'created_at': gen.created_at.strftime('%Y-%m-%d %H:%M'),
    }
    if gen.gen_type == 'question':
        content.update(questions=parse_questions(gen.content, options['question_type']),
                       question_type=options['question_type'])
    return content


def _document_action(task: str, ids: list[int], prompt: str, options: dict) -> dict:
    if task == 'extract':
        text, used_llm, doc = generator.extract_knowledge(ids[0])
    else:
        text, used_llm, doc = generator.expand_document(ids[0], options.get('content'))
    return {
        'title': doc.title, 'type': task, 'content': text,
        'document_id': doc.id, 'used_llm': used_llm, 'citations': [],
        'rag': {'status': 'not_grounded'},
    }


@dataclass(frozen=True)
class AgentSpec:
    label: str
    handler: Callable
    requires_prompt: bool = True
    single_document: bool = False


# Registry values are callables, never model-selected Python names or imports.
AGENTS = {
    'chat': AgentSpec('直接对话、模型身份和无需文档的通用问答', lambda ids, p, o: _generated(generator.generate_chat(ids, p), o)),
    'summary': AgentSpec('带引用的知识摘要', lambda ids, p, o: _generated(generator.generate_summary(ids, p), o), False),
    'outline': AgentSpec('带引用的知识大纲', lambda ids, p, o: _generated(generator.generate_outline(ids, p), o), False),
    'qa': AgentSpec('基于知识库回答问题', lambda ids, p, o: _generated(generator.generate_qa(ids, p), o)),
    'article': AgentSpec('带引用的文章', lambda ids, p, o: _generated(generator.generate_article(ids, p, o['style']), o)),
    'question': AgentSpec('生成练习题', lambda ids, p, o: _generated(generator.generate_questions(ids, p, o['question_type'], o['question_count']), o)),
    'explain': AgentSpec('带引用的概念解释', lambda ids, p, o: _generated(generator.generate_explanation(ids, p), o)),
    'exam': AgentSpec('生成测试卷', lambda ids, p, o: _generated(generator.generate_exam_paper(ids, p), o)),
    'extract': AgentSpec('从单篇文档抽取知识', lambda ids, p, o: _document_action('extract', ids, p, o), False, True),
    'expand': AgentSpec('为单篇文档撰写笔记', lambda ids, p, o: _document_action('expand', ids, p, o), False, True),
}


def list_agents() -> list[dict]:
    return [{'id': key, 'description': spec.label, 'single_document': spec.single_document,
             'requires_prompt': spec.requires_prompt} for key, spec in AGENTS.items()]


def _options(data: dict, defaults: dict | None = None) -> dict:
    options = {**(defaults or {'question_type': 'choice', 'question_count': 1, 'style': 'blog'}), **data}
    count = options['question_count']
    if type(count) is not int or not 1 <= count <= 20:
        raise ValueError('question_count 必须是 1 到 20 的整数')
    if options['question_type'] not in ('choice', 'judge', 'short', 'calc'):
        raise ValueError('不支持的题型')
    if options['style'] not in ('blog', 'report', 'note'):
        raise ValueError('不支持的文章风格')
    return options


def _request(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError('请求体必须是 JSON 对象')
    task = data.get('type', 'auto')
    if not isinstance(task, str) or task not in (*AGENTS, 'auto'):
        raise ValueError('未知 Agent 任务类型')
    ids = data.get('document_ids', [])
    if not isinstance(ids, list) or len(ids) > 50 or any(type(i) is not int or i <= 0 for i in ids):
        raise ValueError('document_ids 必须是正整数数组，最多 50 篇文档')
    ids = list(dict.fromkeys(ids))
    ready = set(Document.objects.filter(id__in=ids, status='ready').values_list('id', flat=True))
    if set(ids) - ready:
        raise ValueError('指定的文档不存在或尚未就绪')
    raw = data.get('prompt', '') if task in ('summary', 'qa', 'chat', 'auto') else data.get('topic', data.get('prompt', ''))
    if not isinstance(raw, str) or len(raw) > 10000:
        raise ValueError('prompt/topic 必须是文本，最多 10000 字符')
    prompt = generator.normalize_topic(raw)
    if (task == 'auto' or AGENTS[task].requires_prompt) and not prompt:
        raise ValueError('请输入问题或任务主题')
    if task != 'auto' and AGENTS[task].single_document and len(ids) != 1:
        raise ValueError('此任务需要且仅支持一篇指定文档')
    content = data.get('content')
    if content is not None and (not isinstance(content, str) or len(content) > 100000):
        raise ValueError('content 必须是文本，最多 100000 字符')
    options = _options({k: data[k] for k in ('question_type', 'question_count', 'style') if k in data})
    options['content'] = content
    mode = data.get('mode', 'auto')
    if mode not in ('auto', 'chat', 'knowledge'):
        raise ValueError('mode 必须是 auto、chat 或 knowledge')
    thinking = data.get('thinking', False)
    if type(thinking) is not bool:
        raise ValueError('thinking 必须是布尔值')
    history = data.get('history', [])
    if (not isinstance(history, list) or len(history) > 12 or any(
        not isinstance(m, dict) or m.get('role') not in ('user', 'assistant') or
        not isinstance(m.get('content'), str) or len(m['content']) > 2000 for m in history
    ) or sum(len(m['content']) for m in history) > 12000):
        raise ValueError('history 最多 12 条用户或助手消息，每条 2000 字符，总长 12000 字符')
    history = [{'role': m['role'], 'content': m['content']} for m in history]
    provider = resolve_provider(data.get('provider'))
    return {'task': task, 'document_ids': ids, 'prompt': prompt, 'options': options,
            'mode': mode, 'thinking': thinking, 'history': history, 'provider': provider}


def _validate_plan(raw: object, request: dict, max_steps: int) -> list[dict]:
    if not isinstance(raw, dict) or set(raw) != {'steps'}:
        raise ValueError('规划结果必须只包含 steps')
    steps = raw['steps']
    if not isinstance(steps, list) or not 1 <= len(steps) <= max_steps:
        raise ValueError(f'规划必须包含 1 到 {max_steps} 个步骤')
    plan, seen = [], set()
    allowed = {'id', 'task', 'prompt', 'depends_on', 'question_type', 'question_count', 'style'}
    for step in steps:
        if not isinstance(step, dict) or set(step) - allowed:
            raise ValueError('规划步骤包含不允许的字段')
        sid, task = step.get('id'), step.get('task')
        if not isinstance(sid, str) or not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_]{0,31}', sid) or sid in seen:
            raise ValueError('规划步骤 ID 无效或重复')
        if not isinstance(task, str) or task not in AGENTS:
            raise ValueError('规划使用了未注册的 Agent')
        prompt = step.get('prompt', request['prompt'])
        if not isinstance(prompt, str) or len(prompt) > 10000 or (AGENTS[task].requires_prompt and not prompt.strip()):
            raise ValueError('规划步骤主题无效')
        deps = step.get('depends_on', [])
        if (not isinstance(deps, list) or any(not isinstance(d, str) for d in deps)
                or len(set(deps)) != len(deps) or not set(deps) <= seen):
            raise ValueError('步骤依赖必须指向已出现的步骤，不能循环或向前引用')
        if AGENTS[task].single_document and len(request['document_ids']) != 1:
            raise ValueError('文档 Agent 需要且仅支持一篇指定文档')
        if AGENTS[task].single_document and deps:
            raise ValueError('抽取和扩写直接读取指定文档，不接受前置生成结果')
        options = _options({k: step[k] for k in ('question_type', 'question_count', 'style') if k in step},
                           request['options'])
        plan.append({'id': sid, 'task': task, 'prompt': prompt.strip(), 'depends_on': deps,
                     'options': options})
        seen.add(sid)
    return plan


class OrchestratorState(TypedDict):
    request: dict
    runtime: AgentRuntime
    run: AgentRun
    plan: list[dict]
    steps: list[dict]
    cursor: int
    max_steps: int


def _snapshot(state: OrchestratorState, **changes) -> None:
    run, runtime = state['run'], state['runtime']
    run.plan = changes.get('plan', state['plan'])
    run.steps = changes.get('steps', state['steps'])
    run.metrics = runtime.metrics()
    run.trace = {'events': runtime.events, 'model_calls': runtime.calls}
    run.save(update_fields=['plan', 'steps', 'metrics', 'trace'])


def _memory_query(request):
    """Prefer personal evidence for remembered encounters, without an extra model call."""
    if request['mode'] != 'auto':
        return False
    query = request['prompt']
    if re.search(r'总结|摘要|大纲|出题|出卷|扩写|写(?:文章|笔记)|生成.*题', query):
        return False
    if re.search(r'我(?:之前|以前|昨天|前天|上次|前几天|最近).*?(?:看|读|学|刷|遇|记)|'
                 r'我(?:保存|收藏|记录)的|帮我找回|记不清|忘记.*?(?:谁|什么|内容)|记忆收件箱', query):
        return True
    recent = [m['content'] for m in request['history'] if m['role'] == 'user'][-2:]
    haystack = (query + (' ' + ' '.join(recent) if re.match(r'^(?:那|他|她|它|这个|这篇)', query) else '')).lower()
    for trace in MemoryTrace.objects.select_related('document').order_by('-created_at')[:500]:
        cues = trace.cues + trace.structured.get('cues', [])
        cues += re.split(r'[·|：:，,\s]+', trace.document.title)
        if any(isinstance(cue, str) and len(cue.strip()) >= 2 and cue.strip().lower() in haystack for cue in cues):
            return True
    return False


def _plan(state: OrchestratorState) -> dict:
    request = state['request']
    with agent_stage('plan'):
        if is_model_identity(request['prompt']) or (request['task'] == 'auto' and (request['mode'] == 'chat' or (
            request['mode'] == 'auto' and is_direct_conversation(request['prompt'])
        ))):
            plan = [{'id': 'step1', 'task': 'chat', 'prompt': request['prompt'],
                     'depends_on': [], 'options': request['options']}]
        elif request['task'] == 'auto' and _memory_query(request):
            plan = [{'id': 'step1', 'task': 'qa', 'prompt': request['prompt'],
                     'depends_on': [], 'options': request['options']}]
        elif request['task'] == 'auto':
            response = call_llm_required(
                '你是个人知识库任务调度器。根据用户要求规划最少的执行步骤，禁止添加用户未要求的任务。'
                '问候、闲聊、模型身份和无需文档的通用问题使用 chat；'
                '用户明确要求根据知识库、课程资料或选中文档回答时才使用 qa。'
                '知识库模式禁止 chat；自动模式有选中文档时优先使用文档相关能力。'
                '只有用户明确要求总结或摘要时才使用 summary。'
                '仅使用给出的能力；文档范围由服务端固定，不能指定或更换文档。'
                '无依赖的任务 depends_on 为 []，需要上一步结果的任务才声明依赖。'
                '所有依赖必须指向排在前面的步骤。单文档任务只在用户选中一篇文档时使用。'
                'extract 和 expand 直接读取选中文档，depends_on 必须为 []。'
                'expand 使用选中文档和编辑器内容，不接受 prompt 作为扩写指令。'
                '仅输出 JSON，不输出思维过程：'
                '{"steps":[{"id":"step1","task":"summary","prompt":"主题",'
                '"depends_on":[],"question_count":3,"question_type":"choice","style":"blog"}]}。'
                'question_count/question_type/style 可省略以继承用户设置。',
                json.dumps({'request': request['prompt'], 'mode': request['mode'],
                            'document_count': len(request['document_ids']),
                            'max_steps': state['max_steps'], 'options': {
                                k: request['options'][k] for k in ('question_type', 'question_count', 'style')
                            }, 'capabilities': list_agents()}, ensure_ascii=False),
                temperature=0, max_tokens=1536, timeout=25, max_retries=0,
            )
            try:
                raw = json.loads(re.sub(r'^```(?:json)?\s*|\s*```$', '', response.strip(), flags=re.I))
                plan = _validate_plan(raw, request, state['max_steps'])
                if request['mode'] == 'knowledge':
                    for step in plan:
                        if step['task'] == 'chat':
                            step['task'] = 'qa'
            except (TypeError, ValueError) as exc:
                raise ValueError('Agent 规划格式无效：' + str(exc)) from exc
        else:
            plan = [{'id': 'step1', 'task': request['task'], 'prompt': request['prompt'],
                     'depends_on': [], 'options': request['options']}]
    _snapshot(state, plan=plan)
    state['runtime'].emit('plan', steps=[{'id': s['id'], 'task': s['task'],
                                        'label': AGENTS[s['task']].label} for s in plan])
    return {'plan': plan}


def _execute(state: OrchestratorState) -> dict:
    step = state['plan'][state['cursor']]
    runtime, request = state['runtime'], state['request']
    runtime.step_id = step['id']
    previous = {s['id']: s for s in state['steps']}
    started = monotonic()
    result = {'id': step['id'], 'task': step['task'], 'status': 'running'}
    runtime.emit('step_start', task=step['task'], title=AGENTS[step['task']].label)
    blocked = [d for d in step['depends_on'] if previous[d]['status'] != 'completed']
    if blocked:
        result.update(status='skipped', error={'code': 'dependency_failed', 'message': '前置步骤未成功',
                                              'dependencies': blocked})
        runtime.event('dispatch', 'skipped', dependencies=blocked)
    else:
        try:
            with agent_stage('dispatch'):
                prompt = step['prompt']
                if step['depends_on'] and step['task'] != 'expand':
                    # Derived text can guide the next task; RAG must still cite original chunks.
                    context = [{'step_id': d, 'content': previous[d]['content']['content'][:2000]}
                               for d in step['depends_on']]
                    prompt += '\n前置任务结果（仅用于任务衔接，事实仍须由原文支持）：\n' + json.dumps(context, ensure_ascii=False)
                content = AGENTS[step['task']].handler(request['document_ids'], prompt, step['options'])
                status = ('insufficient_evidence' if content['rag'].get('status') == 'insufficient_evidence'
                          else 'completed')
                result.update(status=status, content=content)
        except Exception as exc:
            code = getattr(exc, 'code', 'execution_error')
            if code == 'execution_error':
                logger.exception('Agent step failed run=%s step=%s', runtime.run_id, step['id'])
            message = str(exc) if isinstance(exc, ValueError) else 'Agent 执行失败，请稍后重试'
            result.update(status='cancelled' if isinstance(exc, AgentCancelled) else
                          'budget_exceeded' if isinstance(exc, BudgetExceeded) else 'failed',
                          error={'code': code, 'message': message})
    result['elapsed_ms'] = round((monotonic() - started) * 1000)
    steps = [*state['steps'], result]
    _snapshot(state, steps=steps)
    runtime.emit('step_complete', step=result)
    return {'steps': steps, 'cursor': state['cursor'] + 1}


def _next(state: OrchestratorState) -> str:
    if state['runtime'].cancel_event.is_set() or state['steps'][-1]['status'] == 'cancelled':
        return 'finish'
    return 'execute' if state['cursor'] < len(state['plan']) else 'finish'


@lru_cache(maxsize=1)
def get_orchestrator_graph():
    graph = StateGraph(OrchestratorState)
    graph.add_node('plan', _plan)
    graph.add_node('execute', _execute)
    graph.add_node('finish', lambda state: {})
    graph.add_edge(START, 'plan')
    graph.add_edge('plan', 'execute')
    graph.add_conditional_edges('execute', _next, {'execute': 'execute', 'finish': 'finish'})
    graph.add_edge('finish', END)
    return graph.compile()


def serialize_run(run: AgentRun, *, include_trace: bool = False) -> dict:
    data = {
        'run_id': str(run.id), 'status': run.status, 'task': run.task,
        'document_ids': run.document_ids, 'plan': run.plan, 'steps': run.steps,
        'metrics': run.metrics, 'error': run.error,
        'created_at': run.created_at.isoformat(),
        'finished_at': run.finished_at.isoformat() if run.finished_at else None,
        'cancel_requested_at': run.cancel_requested_at.isoformat() if run.cancel_requested_at else None,
    }
    if include_trace:
        data['trace'] = run.trace
    return data


def run_agent(data: dict, *, event_sink=None, cancel_event=None) -> dict:
    request = _request(data)
    max_steps = max(1, min(int(getattr(settings, 'AGENT_MAX_STEPS', 4)), 8))
    runtime = AgentRuntime(
        run_id='', max_llm_calls=max(1, int(getattr(settings, 'AGENT_MAX_LLM_CALLS', 24))),
        timeout_seconds=max(1, float(getattr(settings, 'AGENT_TIMEOUT_SECONDS', 210))),
        streaming=event_sink is not None, emit_callback=event_sink,
        mode=request['mode'], thinking=request['thinking'], history=request['history'],
    )
    if cancel_event is not None:
        runtime.cancel_event = cancel_event
    run = AgentRun.objects.create(task=request['task'], document_ids=request['document_ids'])
    runtime.run_id = str(run.id)
    runtime.cancel_probe = lambda: AgentRun.objects.filter(pk=run.pk, cancel_requested_at__isnull=False).exists()
    state = {'request': request, 'runtime': runtime, 'run': run, 'plan': [], 'steps': [],
             'cursor': 0, 'max_steps': max_steps}
    with runtime_scope(runtime), model_scope(request['provider']):
        try:
            runtime.emit('start', run_id=str(run.id))
            result = get_orchestrator_graph().invoke(state, {'recursion_limit': max_steps + 5})
            run.steps = result['steps']
            statuses = {s['status'] for s in run.steps}
            if 'cancelled' in statuses or runtime.cancel_event.is_set():
                run.status = 'cancelled'
            elif statuses == {'completed'}:
                run.status = 'completed'
            elif statuses == {'insufficient_evidence'}:
                run.status = 'insufficient_evidence'
            elif 'completed' in statuses or 'insufficient_evidence' in statuses:
                run.status = 'partial'
            else:
                run.status = 'budget_exceeded' if 'budget_exceeded' in statuses else 'failed'
            errors = [s['error'] for s in run.steps if 'error' in s]
            run.error = errors[0] if errors else {}
        except Exception as exc:
            run.status = ('cancelled' if isinstance(exc, AgentCancelled) else
                          'budget_exceeded' if isinstance(exc, BudgetExceeded) else 'failed')
            run.error = {'code': getattr(exc, 'code', 'planning_error' if isinstance(exc, ValueError)
                                        else 'orchestration_error'),
                         'message': str(exc) if isinstance(exc, ValueError) else 'Agent 调度失败，请稍后重试'}
            if isinstance(exc, ValueError):
                logger.warning('Agent orchestration rejected run=%s code=%s', run.id, run.error['code'])
            else:
                logger.exception('Agent orchestration failed run=%s', run.id)
        finally:
            run.refresh_from_db(fields=['cancel_requested_at'])
            if run.cancel_requested_at and run.status not in ('failed', 'budget_exceeded'):
                run.status = 'cancelled'
                run.error = {'code': 'cancelled', 'message': '已停止本次生成'}
            run.metrics = runtime.metrics()
            run.trace = {'events': runtime.events, 'model_calls': runtime.calls}
            run.finished_at = timezone.now()
            run.save(update_fields=['status', 'steps', 'error', 'metrics', 'trace', 'finished_at'])
    payload = serialize_run(run)
    if run.status in ('failed', 'budget_exceeded', 'cancelled'):
        raise OrchestrationError(run.error.get('message', '已停止本次生成'), payload)
    return payload
