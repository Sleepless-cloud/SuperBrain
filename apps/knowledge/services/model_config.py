"""Local model preferences. Secrets never leave the server in API responses."""
import json
import os
import fcntl
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from threading import RLock
from urllib.parse import urlparse

from django.conf import settings

ROLES = {
    'reader': '理解与结构', 'researcher': '背景与关联',
    'critic': '独立核查', 'tutor': '回忆与教学',
}
_selected = ContextVar('selected_model_provider', default=None)
_lock = RLock()


def _path():
    return Path(settings.BASE_DIR) / 'data' / 'model-settings.json'


def preferences():
    try:
        data = json.loads(_path().read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def default_provider():
    return preferences().get('default_provider') or settings.LLM_PROVIDERS.get('default_provider', 'zhipu')


def resolve_provider(provider=None):
    name = provider or _selected.get() or default_provider()
    if not isinstance(name, str) or name not in settings.LLM_PROVIDERS or name == 'default_provider':
        raise ValueError('未知模型提供商，请在模型设置中选择已支持的提供商')
    return name


def provider_overrides(name):
    return preferences().get('providers', {}).get(name, {})


def role_provider(role, fallback=None):
    return preferences().get('roles', {}).get(role) or fallback or default_provider()


@contextmanager
def model_scope(provider=None):
    token = _selected.set(resolve_provider(provider))
    try:
        yield
    finally:
        _selected.reset(token)


def save_preferences(data):
    if not isinstance(data, dict):
        raise ValueError('配置必须是 JSON 对象')
    _path().parent.mkdir(parents=True, exist_ok=True)
    with _lock, _file_lock():
        prefs = preferences()
        providers = prefs.setdefault('providers', {})
        if 'provider' in data:
            name = resolve_provider(data['provider'])
            cfg = dict(providers.get(name, {}))
            for field in ('model', 'api_base'):
                if field in data:
                    value = data[field]
                    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 500:
                        raise ValueError('模型名与 API 地址不能为空，且不能超过 500 字符')
                    cfg[field] = value.strip()
            if 'api_base' in cfg:
                parsed = urlparse(cfg['api_base'])
                if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
                    raise ValueError('请输入完整的 HTTP(S) API Base 地址，不要包含密钥或查询参数')
            key = data.get('api_key')
            if key is not None:
                if not isinstance(key, str) or len(key) > 4000:
                    raise ValueError('API Key 格式不正确')
                if key.strip():
                    cfg['api_key'] = key.strip()
            if data.get('clear_saved_key') is True:
                cfg.pop('api_key', None)
            for field in ('supports_thinking', 'omit_temperature'):
                if field in data:
                    if type(data[field]) is not bool:
                        raise ValueError('模型选项必须是布尔值')
                    cfg[field] = data[field]
            if 'reasoning_effort' in data:
                if data['reasoning_effort'] not in ('', 'none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'):
                    raise ValueError('不支持的 reasoning_effort')
                cfg['reasoning_effort'] = data['reasoning_effort']
            providers[name] = cfg
        if 'default_provider' in data:
            prefs['default_provider'] = resolve_provider(data['default_provider'])
        if 'roles' in data:
            if not isinstance(data['roles'], dict) or set(data['roles']) - set(ROLES):
                raise ValueError('未知的 Agent 角色')
            prefs['roles'] = {r: resolve_provider(p) if p else '' for r, p in data['roles'].items()}
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix='.model-settings-', dir=path.parent)
        temp = Path(temp_name)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                json.dump(prefs, handle, ensure_ascii=False, indent=2)
            os.chmod(temp, 0o600)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


@contextmanager
def _file_lock():
    fd = os.open(_path().parent / '.model-settings.lock', os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def public_preferences():
    from .llm import list_providers
    prefs = preferences()
    return {'default_provider': default_provider(), 'providers': list_providers(),
            'roles': {r: {'label': label, 'provider': prefs.get('roles', {}).get(r, '')}
                      for r, label in ROLES.items()}}
