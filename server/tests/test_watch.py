"""Monitoring, checked by breaking things. The backup scripts' part is in test_backup.py."""

import io
import json
import threading
import uuid
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from django.core import mail
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.db import DatabaseError, connection, connections
from django.utils import timezone
from PIL import Image

from core import jobs, watch
from core.errors import server_error
from core.models import Breach, Job, Pulse, SyncOp, pulse
from core.tasks import sweep
from core.tenancy import tenant_context
from reading.engine import Unreadable, engines

from .conftest import op

NOW = timezone.now


class Server(HTTPServer):
    """The site, the chat channel, the heartbeat service and the reading engine, in one."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.health, self.refuse, self.said, self.beats = b'{"ok": true}', set(), [], 0
        self.url = f"http://127.0.0.1:{self.server_port}"
        threading.Thread(target=self.serve_forever, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    def answer(self, body=b""):
        name = self.path.strip("/").split("/")[-1]
        self.send_response(500 if name in self.server.refuse else 200)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        beat = self.path == "/beat"
        if beat and "beat" not in self.server.refuse:
            self.server.beats += 1
        self.answer(b"" if beat else self.server.health)

    def do_POST(self):
        sent = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "messages" in sent:  # a page for the reading engine
            return self.answer(self.server.page.encode())
        text = sent["text"]
        if "chat" not in self.server.refuse:
            self.server.said.append(text)  # before the answer: the test goes on as soon as it has it
        self.answer()

    def log_message(self, *args):
        pass


@pytest.fixture
def outside(db, settings, tmp_path):
    server = Server()
    settings.SITE = server.url
    settings.WATCH = {"EMAILS": [], "URL": f"{server.url}/chat", "HEARTBEAT_URL": f"{server.url}/beat",
                      "STATE": tmp_path / "deep" / "watch.json"}  # fmt: skip
    settings.MAILERS = {"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}}
    for name in watch.PULSES:
        pulse(name)
    yield server
    server.shutdown()
    server.server_close()


def rounds(n=1):
    for _ in range(n):
        call_command("watch")


def later(monkeypatch, **more):
    monkeypatch.setattr(watch.timezone, "now", lambda: NOW() + timedelta(**more))


def test_told_once_then_reminded_then_told_it_is_over(outside, monkeypatch):
    rounds(3)
    assert (outside.said, outside.beats) == ([], 3)
    outside.health = b"<html>a page of something else</html>"
    rounds()
    assert outside.said == []  # once may be a restart
    rounds(3)
    [first] = outside.said
    assert "تنبيه" in first and "الموقع لا يفتح" in first
    monkeypatch.setattr(watch, "REMIND", timedelta(0))
    rounds()
    assert "ما زالت قائمة" in outside.said[1]
    outside.health = b'{"ok": true}'
    rounds(2)
    assert len(outside.said) == 3 and "كل شيء يعمل" in outside.said[2]
    assert outside.beats == 10


def test_an_alert_that_did_not_arrive_is_sent_again(outside, settings):
    outside.refuse = {"health", "chat"}
    rounds()
    for _ in range(2):
        with pytest.raises(CommandError, match="no alert could be sent"):
            rounds()
    assert outside.beats == 1  # silence is how the outside service learns of it
    settings.WATCH["EMAILS"] = ["operator@example.test"]
    with pytest.raises(CommandError, match="url: HTTPError"):  # one way worked, the other is reported
        rounds()
    assert "الموقع لا يفتح (500)" in mail.outbox[0].body and "تنبيه" in mail.outbox[0].subject
    outside.refuse = {"chat"}
    with pytest.raises(CommandError):
        rounds()
    assert "انتهت" in mail.outbox[1].body


def test_nobody_to_tell_is_an_error(outside, settings):
    settings.WATCH["URL"] = ""
    with pytest.raises(CommandError, match="nobody would hear"):
        rounds()


def test_without_the_database_it_still_tells_and_takes_nothing_as_over(outside, monkeypatch):
    pulse("backup", ok=False)
    rounds(2)
    assert "فشلت آخر محاولة" in outside.said[0]

    def down(*args, **kwargs):
        raise DatabaseError

    with monkeypatch.context() as broken:
        broken.setattr(connections["default"], "cursor", down)
        rounds(2)
    assert len(outside.said) == 2 and "قاعدة البيانات لا تجيب" in outside.said[1]
    rounds()
    assert "انتهت" in outside.said[2] and "النسخ الاحتياطي" not in outside.said[2]


def test_a_broken_check_does_not_silence_the_others(outside, monkeypatch):
    monkeypatch.setitem(watch.ALONE, "disk", lambda: 1 / 0)
    pulse("nightly", ok=False)
    rounds(2)
    assert "ZeroDivisionError" in outside.said[0] and "أعمال الليل" in outside.said[0]


@pytest.mark.parametrize(
    "name, past",
    [("workers", {"minutes": 6}), ("nightly", {"hours": 27}), ("backup", {"hours": 27}), ("drill", {"days": 41})],
)
def test_what_stopped_happening_is_noticed(outside, name, past):
    assert name not in watch.look()[0]
    Pulse.objects.filter(name=name).update(ok_at=NOW() - timedelta(**past))
    assert "آخر مرة منذ" in watch.look()[0][name]
    pulse(name)
    assert name not in watch.look()[0]
    pulse(name, ok=False)
    assert "فشلت" in watch.look()[0][name]
    Pulse.objects.filter(name=name).delete()
    with connection.cursor() as cursor:  # a server that never did it, and is old enough to have
        cursor.execute("update django_migrations set applied = %s", [NOW() - timedelta(hours=1)])
        assert (name in watch.look()[0]) == (name == "workers")
        cursor.execute("update django_migrations set applied = %s", [NOW() - timedelta(days=60)])
    assert "لم يحدث" in watch.look()[0][name]


def test_the_workers_and_the_night_leave_their_mark(db, monkeypatch):
    sweep()
    call_command("nightly")
    assert set(Pulse.objects.exclude(ok_at=None).values_list("name", flat=True)) == {"workers", "nightly"}
    monkeypatch.setattr("links.upkeep.nightly", lambda: 1 / 0)
    with pytest.raises(CommandError):
        call_command("nightly")
    row = Pulse.objects.get(name="nightly")
    assert row.failed_at > row.ok_at


def test_jobs_that_wait_too_long_or_fail(outside, sign_in):
    with tenant_context(sign_in().tenant.id):

        def add(kind, minutes=0, **more):
            return Job(kind=kind, entity_id=uuid.uuid7(), run_at=NOW() - timedelta(minutes=minutes), **more).save()

        add("document.read", 60)  # a batch of pages takes long
        add("statement.import", -60)  # not due yet
        add("statement.import", 60, status="running", locked_until=NOW() + timedelta(minutes=5))  # being done
        add("webhook.deliver", status="failed", finished_at=NOW())  # the customer's address
        add("receipt.read", status="failed", finished_at=NOW(), error="unreadable")  # the picture
        add("statement.import", status="failed", finished_at=NOW() - timedelta(days=2), error="KeyError")
        assert watch.look()[0] == {}
        add("statement.import", 20)
        add("statement.import", 60, status="running", locked_until=NOW() - timedelta(minutes=1))  # its worker died
        add("document.read", 130)
        add("document.read", status="failed", finished_at=NOW(), error="URLError")
    wrong = watch.look()[0]
    assert "المهام العامة (2 تنتظر، أقدمها منذ 20 دقيقة)" in wrong["late_jobs"]
    assert "قراءة الصور (2 تنتظر، أقدمها منذ 2 ساعة)" in wrong["late_jobs"]
    assert "الإشعارات" not in wrong["late_jobs"] and wrong["failed_jobs"].startswith("1 ")


def test_errors_refusals_and_invariants(outside, sign_in, capsys):
    phone = sign_in()
    for _ in range(4):
        server_error(None)
    phone.push(*[op("note.create", body="x") for _ in range(16)], *[op("note.create", body="") for _ in range(3)])
    assert watch.look()[0] == {}
    server_error(None)
    phone.push(*[op("note.create", body="") for _ in range(3)])
    Breach.objects.create(name="I1", found=1)
    wrong = watch.look()[0]
    assert set(wrong) == {"errors", "refused_changes", "invariants"}
    assert "6 من 22" in wrong["refused_changes"] and "I1" in wrong["invariants"]
    call_command("watch", show=True)
    said = capsys.readouterr().out
    assert "sync, last hour: 6 refused of 22" in said and "3 wrong" in said and outside.said == []
    assert SyncOp.unscoped.count() == 22


def test_a_disk_that_fills(outside, monkeypatch):
    usage = type("Usage", (), {"free": 5 * 1024**3, "total": 100 * 1024**3})
    monkeypatch.setattr(watch.shutil, "disk_usage", lambda path: usage)
    assert "القرص" in watch.look()[0]["disk"]


def test_a_queue_server_that_is_down(outside, settings):
    settings.CELERY_BROKER_URL = "redis://127.0.0.1:1/0"
    assert "Redis" in watch.look()[0]["queue"]


@pytest.fixture
def engine(outside, settings):
    """A reading engine that says how fast it wrote. `write` reads one page at that speed."""
    settings.ARCHIVAH = settings.ARCHIVAH | {"OCR_URL": outside.url, "OCR_NAME": "test", "OCR_SECOND_URL": ""}
    picture = io.BytesIO()
    Image.new("RGB", (60, 40), "white").save(picture, "PNG")

    def write(*speeds, pieces=200, text="نص الصفحة"):
        for speed in speeds:
            timings = {"predicted_n": pieces, "predicted_per_second": speed}
            choice = {"message": {"content": text}, "finish_reason": "stop"}
            outside.page = json.dumps({"choices": [choice]} | ({"timings": timings} if speed is not None else {}))
            [reader] = engines(False)
            reader.read(picture.getvalue())

    return write


def test_reading_that_slows_is_told_once_and_then_that_it_is_over(outside, engine, capsys):
    engine(20, 21, 19)
    rounds(2)
    assert outside.said == []
    engine(1.1)  # one slow page is no news
    rounds(2)
    assert outside.said == []
    engine(1.0, 1.2)
    rounds(3)
    [told] = outside.said
    assert "قراءة الصور بطيئة: يكتب المحرك 1.2 مقطع في الثانية" in told
    call_command("watch", show=True)
    assert "reading test: 21.0, 19.0, 1.1, 1.0, 1.2 pieces a second, slow under 7" in capsys.readouterr().out
    engine(20, 20, 20)
    rounds()
    assert len(outside.said) == 2 and "انتهت" in outside.said[1] and "كل شيء يعمل" in outside.said[1]


def test_no_reading_lately_is_neither_slow_nor_well(outside, engine):
    assert watch.look() == ({}, {"slow_reading"})
    engine(1, 1, 1)
    rounds(2)
    assert len(outside.said) == 1
    cache.clear()  # a day without a page, or the queue server began again
    rounds(2)
    assert len(outside.said) == 1
    engine(20, 20, 20)
    rounds()
    assert "انتهت" in outside.said[1]


def test_what_says_nothing_about_the_speed(outside, engine, settings, monkeypatch):
    engine(1, 1, 1, pieces=5)
    engine(None, None, None)
    assert watch.reading_speeds() == {"test": []}
    with pytest.raises(Unreadable):
        engine(1, text="1" * 40)  # a page that got stuck was still written at some speed
    assert watch.reading_speeds() == {"test": [1]}

    def never(*args, **kwargs):
        raise TimeoutError

    with monkeypatch.context() as slow, pytest.raises(TimeoutError):
        slow.setattr("reading.engine.urllib.request.urlopen", never)
        engine(20)
    assert watch.reading_speeds() == {"test": [1, 0.0]}  # so slow that nobody waited for its end
    settings.ARCHIVAH = settings.ARCHIVAH | {"OCR_URL": ""}
    assert watch.look() == ({}, set())  # reading is off


def test_a_page_is_read_when_its_speed_cannot_be_kept(engine, monkeypatch):
    def down(*args, **kwargs):
        raise ConnectionError

    monkeypatch.setattr(cache, "get", down)
    engine(20)
    assert "slow_reading" in watch.look()[1]


def test_every_job_belongs_to_a_watched_queue():
    assert {kind.queue for kind in jobs.kinds.values()} <= set(watch.LATE) == set(watch.QUEUES)


def test_the_test_message(outside):
    call_command("watch", test=True)
    assert "التنبيهات تصل" in outside.said[0] and outside.beats == 0
