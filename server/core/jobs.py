"""Background work that survives a crash: run later, tried again, and kept when it fails for good (ARCHITECTURE 10)."""

import logging
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from .models import Job
from .tenancy import tenant_context

log = logging.getLogger("archivah.jobs")
HELD = timedelta(minutes=15)  # a worker that dies gives its job back after this


class GiveUp(Exception):
    """Trying again would not help."""


class Lost(Exception):
    """Another worker has the job now. What this one still holds must not be written."""


_mine: ContextVar[tuple | None] = ContextVar("job", default=None)  # (id, attempt)


def still_mine() -> None:
    """Long work calls this between its steps, inside the transaction that keeps each: it renews the hold."""
    if (held := _mine.get()) is None:
        return
    until = timezone.now() + HELD
    if not Job.unscoped.filter(id=held[0], attempts=held[1], status=Job.Status.RUNNING).update(locked_until=until):
        raise Lost


@dataclass(frozen=True)
class Kind:
    run: Callable  # (entity_id)
    queue: str
    delays: tuple[int, ...]  # seconds before each further try
    failed: Callable | None  # (entity_id, code), once, when there are no tries left
    patient: bool = False  # nobody is looking at a screen for it: the others in its queue go first


kinds: dict[str, Kind] = {}


def job(
    name: str,
    *,
    queue: str = "default",
    delays: tuple[int, ...] = (10, 60, 300),
    failed: Callable | None = None,
    patient: bool = False,
):
    def add(run):
        kinds[name] = Kind(run, queue, delays, failed, patient)
        return run

    return add


def enqueue(kind: str, entity_id, *, delay: int = 0) -> Job:
    row = Job(kind=kind, entity_id=entity_id, run_at=timezone.now() + timedelta(seconds=delay))
    row.save()
    if not delay:
        transaction.on_commit(lambda: announce(row))
    return row


def announce(row: Job) -> None:
    """Tell the workers. If the queue is down, the sweep finds the job in the table."""
    if not settings.CELERY_BROKER_URL:
        return
    from .tasks import run_job

    kind = kinds[row.kind]
    try:  # in Redis the smaller number goes first
        run_job.apply_async([str(row.id)], queue=kind.queue, priority=9 if kind.patient else 0, retry=False)
    except Exception as why:
        log.warning("queue unavailable: %s", type(why).__name__)


def _due():
    now = timezone.now()
    return Q(status=Job.Status.WAITING, run_at__lte=now) | Q(status=Job.Status.RUNNING, locked_until__lt=now)


def run(job_id) -> bool:
    """Runs the job if nobody else has it. Safe to call any number of times."""
    taken = Job.unscoped.filter(_due(), id=job_id).update(
        status=Job.Status.RUNNING, locked_until=timezone.now() + HELD, attempts=F("attempts") + 1
    )
    if not taken:
        return False
    row = Job.unscoped.get(id=job_id)
    kind = kinds[row.kind]
    token = _mine.set((row.id, row.attempts))
    try:
        return _run(row, kind)
    except Lost:
        log.warning("job %s %s: another worker has it", row.kind, row.id)
        return True
    finally:
        _mine.reset(token)


def _run(row: Job, kind: Kind) -> bool:
    with tenant_context(row.tenant_id):
        error, final = "", False
        try:
            if row.attempts > len(kind.delays) + 1:  # it took its worker down each time
                raise GiveUp("worker_lost")
            kind.run(row.entity_id)
        except Lost:
            raise
        except GiveUp as why:
            error, final = str(why)[:200] or "given_up", True
        except Exception as why:
            error, final = type(why).__name__, row.attempts > len(kind.delays)
            log.warning("job %s %s failed: %s", row.kind, row.id, error, exc_info=settings.DEBUG)
        still_mine()
        if not error:
            row.status, row.finished_at = Job.Status.DONE, timezone.now()
        elif final:
            row.status, row.finished_at = Job.Status.FAILED, timezone.now()
            if kind.failed:
                kind.failed(row.entity_id, error)
        else:
            row.status = Job.Status.WAITING
            row.run_at = timezone.now() + timedelta(seconds=kind.delays[row.attempts - 1])
        row.error, row.locked_until = error, None
        row.save(update_fields=["status", "finished_at", "run_at", "error", "locked_until"])
    return True


def due(limit: int = 500) -> list[Job]:
    return list(Job.unscoped.filter(_due()).order_by("run_at")[:limit])


def run_all(rounds: int = 20) -> int:
    """Everything due now, here. For tests and for a machine without workers."""
    done = 0
    for _ in range(rounds):
        if not (rows := due()):
            break
        done += sum(run(row.id) for row in rows)
    return done
