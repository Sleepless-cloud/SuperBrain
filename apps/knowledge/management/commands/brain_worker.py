"""Persistent queue worker, independently restartable from the web server."""
import logging
import signal
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from django.core.management.base import BaseCommand
from django.db import OperationalError, close_old_connections

from apps.knowledge.models import BrainTask
from apps.knowledge.services.brain_team import _execute_job, refresh_interrupted
from apps.knowledge.services.agent_runtime import cancel_active_run

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Run the SuperBrain persistent collaboration queue worker'

    def add_arguments(self, parser):
        parser.add_argument('--concurrency', type=int, default=2)

    def handle(self, *args, **options):
        stop = Event()
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        concurrency = max(1, min(options['concurrency'], 4))
        pending = {}
        self.stdout.write(f'SuperBrain worker ready · concurrency={concurrency}')
        with ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix='brain-job') as pool:
            while not stop.is_set():
                for task_id, (future, _) in list(pending.items()):
                    if future.done():
                        try:
                            future.result()
                        except Exception:
                            logger.exception('SuperBrain worker failed to complete task %s', task_id)
                        del pending[task_id]
                try:
                    close_old_connections()
                    refresh_interrupted()
                    available = concurrency - len(pending)
                    if available > 0:
                        queued = BrainTask.objects.filter(run__status='queued').exclude(pk__in=pending).order_by('pk')[:available]
                        for task in queued:
                            pending[task.pk] = (pool.submit(_execute_job, task.pk), str(task.run_id))
                except OperationalError:
                    # A fresh web container may still be applying migrations.
                    close_old_connections()
                stop.wait(1)
            for _, run_id in pending.values():
                cancel_active_run(run_id)
        close_old_connections()
