"""Is the server well? Run by cron and not by the workers, since they are part of what is watched.

What is already known to be wrong is kept in a file and not in the database, for the same reason. A machine that is
off tells nobody: that is what the heartbeat is for, an outside service that complains when it stops hearing it.
"""

import json
import os
import shutil
import statistics
import time
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.core.mail import EmailMessage
from django.db import DatabaseError, connection
from django.db.models import Count, Min, Q
from django.db.models.functions import Greatest
from django.utils import timezone
from redis import Redis

from . import jobs
from .models import Breach, Job, Pulse, SyncConflict, SyncOp

REMIND = timedelta(hours=24)
TIMEOUT = 10
FAULTS = 5  # server errors in a quarter of an hour
DISK_SHARE, DISK_BYTES = 0.10, 2 * 1024**3
REFUSED_SHARE, REFUSED_FROM = 0.25, 20
# What the engine writes in a second, in its own word pieces. On our server it is 19 to 22 when all is well, and it was
# 1 when its model did not fit in memory. A busy neighbour takes some of it, and that is no fault.
READING_SLOW = 7.0
READINGS, READINGS_FROM, READINGS_KEPT = 5, 3, 24 * 60 * 60
# A batch of scanned pages takes long to read, and that is no fault.
LATE = {"default": timedelta(minutes=15), "webhooks": timedelta(minutes=15), "reading": timedelta(hours=2)}
QUEUES = {"default": "المهام العامة", "webhooks": "الإشعارات الصادرة", "reading": "قراءة الصور"}
# What must keep happening: how long without it is too long, and its name.
PULSES = {
    "workers": (timedelta(minutes=5), "عمل العمال"),
    "nightly": (timedelta(hours=26), "أعمال الليل"),
    "backup": (timedelta(hours=26), "النسخ الاحتياطي"),
    "drill": (timedelta(days=40), "تجربة الاستعادة"),
}


class Unknown(Exception):
    """It cannot be told now, because something it needs is itself broken."""


def _span(length: timedelta) -> str:
    minutes = int(length.total_seconds() // 60)
    if minutes < 120:
        return f"{minutes} دقيقة"
    return f"{minutes // 60} ساعة" if minutes < 72 * 60 else f"{minutes // 1440} يوماً"


# Numbers

_BUCKET = 300


def count_fault() -> None:
    key = f"faults:{int(time.time()) // _BUCKET}"
    try:
        cache.add(key, 0, 4 * _BUCKET)
        cache.incr(key)
    except Exception:  # noqa: S110  the answer to the user matters more than the count
        pass


def faults() -> int:
    now = int(time.time()) // _BUCKET
    return sum(cache.get_many([f"faults:{now - n}" for n in range(3)]).values())


def note_reading(engine: str, speed: float) -> None:
    """Keeps the speeds of the last few pages. One page alone proves nothing."""
    try:
        cache.set(f"speeds:{engine}", [*cache.get(f"speeds:{engine}", []), speed][-READINGS:], READINGS_KEPT)
    except Exception:  # noqa: S110  the page matters more than its speed
        pass


def reading_speeds() -> dict[str, list[float]]:
    names = (settings.ARCHIVAH[f"{which}_NAME"] for which in ("OCR", "OCR_SECOND") if settings.ARCHIVAH[f"{which}_URL"])
    return {name: cache.get(f"speeds:{name}", []) for name in names}


def queues() -> dict[str, tuple[int, timedelta]]:
    """For each queue: how many jobs are due, and how long the oldest has waited."""
    now, found = timezone.now(), {}
    for name in QUEUES:
        kinds = [k for k, kind in jobs.kinds.items() if kind.queue == name]
        row = (
            Job.unscoped.filter(jobs._due(), kind__in=kinds)
            .annotate(since=Greatest("run_at", "locked_until"))  # a lost worker's job waits since its hold ended
            .aggregate(n=Count("id"), oldest=Min("since"))
        )
        found[name] = (row["n"], now - row["oldest"] if row["oldest"] else timedelta(0))
    return found


def sync_refusals() -> tuple[int, int]:
    """Changes the server refused in the last hour, out of all it received."""
    row = SyncOp.unscoped.filter(at__gt=timezone.now() - timedelta(hours=1)).aggregate(
        n=Count("id"), refused=Count("id", filter=Q(status="rejected"))
    )
    return row["refused"], row["n"]


def disks() -> dict[str, tuple[int, int]]:
    """Free and total bytes, once for each disk."""
    found = {}
    for path in (Path("/"), Path(settings.MEDIA_ROOT)):
        if path.exists():
            found.setdefault(os.stat(path).st_dev, (str(path), shutil.disk_usage(path)))
    return {path: (usage.free, usage.total) for path, usage in found.values()}


def numbers() -> dict[str, str]:
    refused, received = sync_refusals()
    conflicts = SyncConflict.unscoped.filter(status=SyncConflict.Status.OPEN).aggregate(
        n=Count("id"), at=Min("created_at")
    )
    return (
        {f"queue {name}": f"{n} due, oldest {int(age.total_seconds())} s" for name, (n, age) in queues().items()}
        | {"sync, last hour": f"{refused} refused of {received}"}
        | {
            "open conflicts": f"{conflicts['n']}"
            + (f", oldest {timezone.now() - conflicts['at']}" if conflicts["n"] else "")
        }
        | {"server errors, 15 min": str(faults())}
        | {
            f"reading {name}": (", ".join(f"{s:.1f}" for s in speeds) or "nothing in a day")
            + f" pieces a second, slow under {READING_SLOW:.0f}"
            for name, speeds in reading_speeds().items()
        }
        | {
            f"disk {path}": f"{free / 1024**3:.1f} of {all_ / 1024**3:.1f} GB free"
            for path, (free, all_) in disks().items()
        }
        | {p.name: f"ok {p.ok_at}, failed {p.failed_at}" for p in Pulse.objects.order_by("name")}
    )


# Checks. Each returns what is wrong in the owner's words, or nothing.


def database() -> str | None:
    try:
        with connection.cursor() as cursor:
            cursor.execute(f"set statement_timeout = '{TIMEOUT}s'")
    except DatabaseError:
        return "قاعدة البيانات لا تجيب."


def site() -> str | None:
    address = settings.SITE if "://" in settings.SITE else f"https://{settings.SITE}"
    try:
        with urllib.request.urlopen(f"{address.rstrip('/')}/api/v1/health", timeout=TIMEOUT) as answer:  # noqa: S310
            if json.load(answer).get("ok") is True:
                return None
        why = "جواب غير متوقع"
    except Exception as problem:
        why = str(getattr(problem, "code", "")) or type(problem).__name__
    return f"الموقع لا يفتح ({why})."


def queue_server() -> str | None:
    if not settings.CELERY_BROKER_URL:
        return None
    try:
        with Redis.from_url(
            settings.CELERY_BROKER_URL, socket_timeout=TIMEOUT, socket_connect_timeout=TIMEOUT
        ) as redis:
            redis.ping()
    except Exception:
        return "خادم الطابور Redis لا يجيب. المهام تتأخر، وحد محاولات الدخول لا يعمل."


def disk() -> str | None:
    low = [p for p, (free, all_) in disks().items() if free < DISK_BYTES or free / all_ < DISK_SHARE]
    return f"القرص يكاد يمتلئ: {'، '.join(low)}." if low else None


def errors() -> str | None:
    try:
        n = faults()
    except Exception as why:
        raise Unknown from why  # the cache is the queue server, which has its own check
    return f"{n} أخطاء في الخادم خلال ربع ساعة. التفاصيل في سجل الخادم." if n >= FAULTS else None


def slow_reading() -> str | None:
    try:
        measured = reading_speeds()
    except Exception as why:
        raise Unknown from why
    slow = [statistics.median(s) for s in measured.values() if len(s) >= READINGS_FROM]
    if slow and min(slow) < READING_SLOW:
        return (
            f"قراءة الصور بطيئة: يكتب المحرك {min(slow):.1f} مقطع في الثانية، والحد الأدنى {READING_SLOW:.0f}. "
            "قد تستغرق الصفحة الواحدة دقائق."
        )
    if any(len(s) < READINGS_FROM for s in measured.values()):
        raise Unknown  # too few pages lately: neither slow nor well again
    return None


def late_jobs() -> str | None:
    late = [f"{QUEUES[q]} ({n} تنتظر، أقدمها منذ {_span(age)})" for q, (n, age) in queues().items() if age > LATE[q]]
    return f"مهام متأخرة: {'، '.join(late)}." if late else None


def failed_jobs() -> str | None:
    # Not a notification: that is the customer's own address, and their admin sees it. Nor a picture nobody can read.
    ours = [k for k, kind in jobs.kinds.items() if kind.queue != "webhooks"]
    n = Job.unscoped.filter(
        status=Job.Status.FAILED, kind__in=ours, finished_at__gt=timezone.now() - timedelta(hours=24)
    ).exclude(error__in=["unreadable", "no_engine"]).count()  # fmt: skip
    return f"{n} مهام فشلت نهائياً خلال يوم." if n else None


def invariants() -> str | None:
    broken = sorted(Breach.objects.filter(cleared_at=None).values_list("name", flat=True))
    return f"ثوابت مكسورة: {'، '.join(broken)}. اعتماد المدفوعات متوقف." if broken else None


def refused_changes() -> str | None:
    refused, received = sync_refusals()
    if received >= REFUSED_FROM and refused / received >= REFUSED_SHARE:
        return f"الخادم رفض {refused} من {received} من تغييرات الأجهزة خلال ساعة."


def _pulse(name: str) -> str | None:
    limit, title = PULSES[name]
    row = Pulse.objects.filter(name=name).first() or Pulse(name=name)
    if row.failed_at and (row.ok_at is None or row.failed_at > row.ok_at):
        return f"{title}: فشلت آخر محاولة منذ {_span(timezone.now() - row.failed_at)}."
    since = row.ok_at
    if since is None:  # a new server has until its first time comes
        with connection.cursor() as cursor:
            cursor.execute("select min(applied) from django_migrations")
            since = cursor.fetchone()[0]
    age = timezone.now() - since
    if age > limit:
        return f"{title}: " + (f"آخر مرة منذ {_span(age)}." if row.ok_at else "لم يحدث منذ تشغيل الخادم.")


ALONE: dict[str, Callable] = {"database": database, "site": site, "queue": queue_server, "disk": disk, "errors": errors,
                          "slow_reading": slow_reading}  # fmt: skip
NEED_DATABASE: dict[str, Callable] = {
    "late_jobs": late_jobs, "failed_jobs": failed_jobs, "invariants": invariants, "refused_changes": refused_changes,
} | {name: (lambda name=name: _pulse(name)) for name in PULSES}  # fmt: skip


def look() -> tuple[dict[str, str], set[str]]:
    """What is wrong now, and what could not be told."""
    wrong, unknown = {}, set()
    for name, check in (ALONE | NEED_DATABASE).items():
        if name in NEED_DATABASE and "database" in wrong:
            unknown.add(name)
            continue
        try:
            if text := check():
                wrong[name] = text
        except Unknown:
            unknown.add(name)
        except Exception as why:  # one broken check must not silence the others
            unknown.add(name)
            wrong[f"check {name}"] = f"تعذّر الفحص {name} ({type(why).__name__})."
    return wrong, unknown


# Telling


def _post(url: str, body: bytes | None = None) -> None:
    request = urllib.request.Request(url, body, {"Content-Type": "application/json"} if body else {})  # noqa: S310
    with urllib.request.urlopen(request, timeout=TIMEOUT):  # noqa: S310
        pass


def tell(text: str) -> list[str]:
    """Through every channel. Returns those that failed, and raises when none worked."""
    ways: dict[str, Callable] = {}
    if to := settings.WATCH["EMAILS"]:
        subject, _, body = text.partition("\n")
        ways["email"] = lambda: EmailMessage(subject, body.strip(), settings.DEFAULT_FROM_EMAIL, to).send()
    if url := settings.WATCH["URL"]:
        ways["url"] = lambda: _post(url, json.dumps({"text": text}).encode())
    failed = []
    for name, send in ways.items():
        try:
            send()
        except Exception as why:  # the type only: an address may hold a secret
            failed.append(f"{name}: {type(why).__name__}")
    if len(failed) == len(ways):
        raise RuntimeError("no alert could be sent: " + (", ".join(failed) or "no channel is set"))
    return failed


def _load(path: Path) -> dict:
    try:
        known = json.loads(path.read_text())
        return {k: v for k, v in known.items() if {"since", "seen", "told", "text"} <= v.keys()}
    except OSError, ValueError, AttributeError:
        return {}


def _save(path: Path, known: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_suffix(".new")
    fresh.write_text(json.dumps(known, ensure_ascii=False))
    fresh.replace(path)


def round_() -> list[str]:
    """One look, and one message when there is news. Returns the channels that failed."""
    path, now = settings.WATCH["STATE"], timezone.now()
    known, (wrong, unknown) = _load(path), look()
    new, still, over = [], [], []
    for name, text in wrong.items():
        entry = known.setdefault(name, {"since": now.isoformat(), "seen": 0, "told": None})
        entry |= {"text": text, "seen": entry["seen"] + 1}
        if entry["told"]:
            if now - datetime.fromisoformat(entry["told"]) >= REMIND:
                still.append(name)
        elif entry["seen"] >= 2:  # once may be a restart
            new.append(name)
    for name in [n for n in known if n not in wrong and n not in unknown]:
        if known[name]["told"]:
            over.append(name)
        else:
            del known[name]
    failed: list[str] = []
    _save(path, known)  # first: a round that is cut must not begin counting again
    if new or still or over:

        def lines(names, age=False):
            since = {n: f" منذ {_span(now - datetime.fromisoformat(known[n]['since']))}" * age for n in names}
            return [f"- {known[n]['text']}{since[n]}" for n in names]

        parts = [("مشكلة جديدة:", lines(new)), ("ما زالت قائمة:", lines(still, age=True)), ("انتهت:", lines(over))]
        place = settings.SITE.split("://")[-1].rstrip("/")
        state = "تنبيه" if new or still else "كل شيء يعمل" if not wrong else "انتهت مشكلة"
        said = ["\n".join([title, *rows]) for title, rows in parts if rows]
        failed = tell("\n\n".join([f"أرشيفه {place}: {state}", *said]))
        for name in new + still:
            known[name]["told"] = now.isoformat()
        for name in over:
            del known[name]
        _save(path, known)
    if beat := settings.WATCH["HEARTBEAT_URL"]:
        try:
            _post(beat)
        except Exception as why:
            failed.append(f"heartbeat: {type(why).__name__}")
    return failed
