"""Request-local execution budget and model telemetry shared by nested workflows."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Event, RLock
from time import monotonic
from typing import Callable


class AgentCancelled(ValueError):
    code = 'cancelled'


_active_runs = {}
_active_lock = RLock()


def cancel_active_run(run_id: str) -> None:
    with _active_lock:
        runtime = _active_runs.get(str(run_id))
    if runtime:
        runtime.cancel()


class BudgetExceeded(ValueError):
    code = 'budget_exceeded'


class ModelCallError(ValueError):
    def __init__(self, message: str, code: str = 'model_error'):
        super().__init__(message)
        self.code = code


@dataclass
class AgentRuntime:
    run_id: str
    max_llm_calls: int
    timeout_seconds: float
    started: float = field(default_factory=monotonic)
    step_id: str = 'plan'
    stage: str = 'plan'
    calls: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    streaming: bool = False
    emit_callback: Callable | None = field(default=None, repr=False)
    cancel_event: Event = field(default_factory=Event, repr=False)
    cancel_probe: Callable | None = field(default=None, repr=False)
    mode: str = 'auto'
    thinking: bool = False
    history: list[dict] = field(default_factory=list, repr=False)
    _last_cancel_check: float = 0
    _closers: list = field(default_factory=list, repr=False)
    _closers_lock: RLock = field(default_factory=RLock, repr=False)
    _budget_lock: RLock = field(default_factory=RLock, repr=False)

    def check(self) -> float:
        now = monotonic()
        if self.cancel_probe and now - self._last_cancel_check >= 0.25:
            self._last_cancel_check = now
            if self.cancel_probe():
                self.cancel()
        if self.cancel_event.is_set():
            raise AgentCancelled('已停止本次生成')
        remaining = self.timeout_seconds - (monotonic() - self.started)
        if remaining <= 0:
            raise BudgetExceeded('Agent 执行时间预算已耗尽')
        return remaining

    def emit(self, event: str, **data) -> None:
        if self.emit_callback and not self.cancel_event.is_set():
            self.emit_callback({'event': event, 'step_id': self.step_id, **data})

    def add_closer(self, closer) -> None:
        with self._closers_lock:
            self._closers.append(closer)
        if self.cancel_event.is_set():
            closer()

    def remove_closer(self, closer) -> None:
        with self._closers_lock:
            if closer in self._closers:
                self._closers.remove(closer)

    def cancel(self) -> None:
        self.cancel_event.set()
        with self._closers_lock:
            closers = list(self._closers)
        for closer in closers:
            try:
                closer()
            except Exception:
                pass

    def begin_call(self, provider: str, model: str) -> dict:
        self.check()
        call = {
            'step_id': self.step_id, 'stage': self.stage,
            'provider': provider, 'model': model, 'status': 'running',
            'prompt_tokens': None, 'completion_tokens': None,
        }
        with self._budget_lock:
            if len(self.calls) >= self.max_llm_calls:
                raise BudgetExceeded('Agent 模型调用次数预算已耗尽')
            self.calls.append(call)
        return call

    def fork(self, step_id: str, stage: str):
        """Isolated role context with one atomic budget and one cancellation signal."""
        return AgentRuntime(
            run_id=self.run_id, max_llm_calls=self.max_llm_calls,
            timeout_seconds=self.timeout_seconds, started=self.started,
            step_id=step_id, stage=stage, calls=self.calls, events=self.events,
            cancel_event=self.cancel_event, cancel_probe=self.cancel_probe,
            _closers=self._closers, _closers_lock=self._closers_lock, _budget_lock=self._budget_lock,
        )

    def event(self, stage: str, status: str, **details) -> None:
        self.events.append({
            'step_id': self.step_id, 'stage': stage, 'status': status,
            'elapsed_ms': round((monotonic() - self.started) * 1000), **details,
        })
        self.emit('progress', stage=stage, status=status, **details)

    def metrics(self) -> dict:
        reported = [c for c in self.calls if c['prompt_tokens'] is not None
                    and c['completion_tokens'] is not None]
        return {
            'elapsed_ms': round((monotonic() - self.started) * 1000),
            'llm_calls': len(self.calls),
            'prompt_tokens': sum(c['prompt_tokens'] for c in reported),
            'completion_tokens': sum(c['completion_tokens'] for c in reported),
            'usage_reported_calls': len(reported),
            'usage_complete': len(reported) == len(self.calls),
            'max_llm_calls': self.max_llm_calls,
            'timeout_seconds': self.timeout_seconds,
        }


_runtime: ContextVar[AgentRuntime | None] = ContextVar('agent_runtime', default=None)


def current_runtime() -> AgentRuntime | None:
    return _runtime.get()


@contextmanager
def runtime_scope(runtime: AgentRuntime):
    token = _runtime.set(runtime)
    if runtime.streaming:
        with _active_lock:
            _active_runs[runtime.run_id] = runtime
    try:
        yield runtime
    finally:
        if runtime.streaming:
            with _active_lock:
                _active_runs.pop(runtime.run_id, None)
        _runtime.reset(token)


@contextmanager
def agent_stage(stage: str):
    runtime = current_runtime()
    if runtime is None:
        yield
        return
    previous = runtime.stage
    runtime.stage = stage
    runtime.event(stage, 'started')
    try:
        runtime.check()
        yield
    except Exception as exc:
        runtime.event(stage, 'failed', error_code=getattr(exc, 'code', 'execution_error'))
        raise
    else:
        runtime.event(stage, 'completed')
    finally:
        runtime.stage = previous
