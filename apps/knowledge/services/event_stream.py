"""Bridge the synchronous bounded workflow to a cancellable SSE response."""
import json
import logging
from queue import Empty, Full, Queue
from threading import Event, Thread
from time import monotonic

from django.db import close_old_connections
from django.utils import timezone

from apps.knowledge.models import AgentRun
from .agent_runtime import AgentCancelled, cancel_active_run
from .orchestrator import OrchestrationError, run_agent

logger = logging.getLogger(__name__)


def agent_event_stream(data):
    queue = Queue(maxsize=256)
    cancelled = Event()
    run_id = [None]
    terminal = False
    last_cancel_check = 0

    def publish(event):
        if event['event'] == 'start':
            run_id[0] = event['run_id']
        while not cancelled.is_set():
            try:
                queue.put(event, timeout=0.2)
                return
            except Full:
                continue
        raise AgentCancelled('已停止本次生成')

    def execute():
        close_old_connections()
        final_event = None
        try:
            run = run_agent(data, event_sink=publish, cancel_event=cancelled)
            contents = [s['content'] for s in run['steps'] if 'content' in s]
            final_event = {'event': 'done', 'success': True, 'orchestration': run,
                           'contents': contents, 'content': contents[-1] if contents else None}
        except OrchestrationError as exc:
            kind = 'cancelled' if exc.run['status'] == 'cancelled' else 'error'
            final_event = {'event': kind, 'message': str(exc), 'orchestration': exc.run}
        except AgentCancelled:
            pass
        except Exception:
            if not cancelled.is_set():
                logger.exception('Streaming Agent failed')
                final_event = {'event': 'error', 'message': '生成失败，请稍后重试'}
        finally:
            close_old_connections()
        if final_event and not cancelled.is_set():
            try:
                publish(final_event)
            except AgentCancelled:
                pass

    worker = Thread(target=execute, name='agent-stream', daemon=True)
    worker.start()
    try:
        yield ': connected\n\n'
        while True:
            now = monotonic()
            if run_id[0] and now - last_cancel_check > 0.4:
                last_cancel_check = now
                if AgentRun.objects.filter(pk=run_id[0], cancel_requested_at__isnull=False).exists():
                    # SSE 请求和后台线程在同一进程，即使取消接口命中了另一个 worker，
                    # 此处也能关闭正在等待首个 Token 的上游连接。
                    cancel_active_run(run_id[0])
                    cancelled.set()
                    yield 'event: cancelled\ndata: {"event":"cancelled","message":"已停止本次生成"}\n\n'
                    terminal = True
                    break
            try:
                event = queue.get(timeout=0.5)
            except Empty:
                if not worker.is_alive():
                    yield 'event: cancelled\ndata: {"event":"cancelled","message":"已停止本次生成"}\n\n'
                    terminal = True
                    break
                yield ': keep-alive\n\n'
                continue
            if event['event'] in ('done', 'error', 'cancelled'):
                terminal = True
            yield f"event: {event['event']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            if terminal:
                break
    finally:
        if not terminal:
            cancelled.set()
            if run_id[0]:
                cancel_active_run(run_id[0])
                AgentRun.objects.filter(pk=run_id[0], finished_at__isnull=True).update(
                    cancel_requested_at=timezone.now(),
                )

