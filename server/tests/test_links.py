"""Client systems: keys in, signed notifications out, and jobs that survive a bad day (WORK_ORDER 6.8, 6.9)."""

import contextlib
import json
import socket
import threading
import time
from datetime import timedelta

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from core import jobs
from core.models import Breach, Job, Role
from core.tenancy import tenant_context
from links import webhooks
from links.models import ApiKey, WebhookDelivery, WebhookEndpoint

from .conftest import Client, op
from .test_payments import CREDITS, desk, paid, pdf  # noqa: F401  (fixtures)


@pytest.fixture
def system(paid):  # noqa: F811
    """A client's own system, with a key and no session."""
    client = Client()
    client.owner = paid
    secret = paid.ask("post", "keys", {"name": "نظام القبول"}, 201)["key"]
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {secret}")
    client.secret = secret
    return client


def body(row=None, **changes):
    row = row or CREDITS[0]
    return {"payer_name": "x", "reference": row["ref"], "amount": row["credit"], "paid_on": str(row["date"]),
            "external_id": "ERP-9"} | changes  # fmt: skip


def test_a_system_sends_a_claim_and_asks_about_it(system):
    first = system.ask("post", "claims", body(), 201, Idempotency_Key="erp-000001")
    again = system.ask("post", "claims", body(), 201, Idempotency_Key="erp-000001")
    assert first == again and first["status"] == "matched"
    reused = system.ask("post", "claims", body(amount=5), 409, Idempotency_Key="erp-000001")
    assert reused["code"] == "idempotency_key_reused"
    assert [c["id"] for c in system.ask("get", "claims?external_id=ERP-9")["claims"]] == [first["id"]]
    assert set(system.ask("get", f"claims/{first['id']}")) == {"claim"}  # no bank rows, no history


def test_a_key_opens_only_what_it_should(system):
    claim = system.ask("post", "claims", body(), 201)
    assert system.ask("get", "transactions", status=403)["code"] == "permission_denied"
    for method, path in (("get", "members"), ("get", "keys"), ("post", "claims/confirm"), ("get", "statements"),
                         ("post", f"claims/{claim['id']}/confirm"), ("get", "reports/claims"), ("get", "sync/pull"),
                         ("get", "settings"), ("post", "uploads")):  # fmt: skip
        system.ask(method, path, status=403)
    reader = Client()
    made = system.owner.ask("post", "keys", {"name": "r", "can_read_transactions": True}, 201)
    reader.credentials(HTTP_AUTHORIZATION=f"Bearer {made['key']}")
    assert reader.ask("get", "transactions")["transactions"]
    system.owner.ask("post", f"keys/{made['id']}/revoke")
    reader.ask("get", "transactions", status=401)
    assert system.secret not in str(list(ApiKey.unscoped.values()))
    bad = Client()
    bad.credentials(HTTP_AUTHORIZATION=f"Bearer {system.secret[:-1]}x")
    assert bad.ask("get", "claims", status=401)["code"] == "bad_key"


def test_papers_need_their_own_permission(system):
    nobody = "0199aaaa-0000-7000-8000-000000000001"
    for method, path in (("get", "records"), ("get", f"documents/{nobody}"), ("post", f"records/{nobody}/reference")):
        assert system.ask(method, path, status=403)["code"] == "permission_denied"
    reader = Client()
    made = system.owner.ask("post", "keys", {"name": "r", "can_read_documents": True}, 201)
    reader.credentials(HTTP_AUTHORIZATION=f"Bearer {made['key']}")
    assert reader.ask("get", "records")["records"] == []
    reader.ask("get", f"documents/{nobody}", status=404)
    reader.ask("get", "transactions", status=403)
    assert {k["name"]: k["can_read_documents"] for k in system.owner.ask("get", "keys")["keys"]}["r"]


@pytest.fixture
def receiver(monkeypatch):
    """Stands in for the client's server. `answers` holds the statuses it will give."""

    class Receiver:
        got, answers = [], []

    def send(url, content, headers):
        Receiver.got.append((url, content, headers))
        return Receiver.answers.pop(0) if Receiver.answers else 200

    monkeypatch.setattr(webhooks, "send", send)
    Receiver.got, Receiver.answers = [], []
    return Receiver


def test_notifications_are_signed_and_tried_again(paid, receiver, work):  # noqa: F811
    hook = paid.ask("post", "webhooks", {"url": "https://erp.example.com/in", "events": ["claim.confirmed"]}, 201)
    receiver.answers = [500]
    paid.decide(paid.claim(), "confirm")
    work()
    assert len(receiver.got) == 1 and Job.unscoped.filter(status="waiting", kind="webhook.deliver").count() == 1
    Job.unscoped.filter(status="waiting").update(run_at=timezone.now())
    work()
    (url, content, headers), (_, _, second) = receiver.got
    assert url == "https://erp.example.com/in" and headers["Archivah-Delivery"] == second["Archivah-Delivery"]
    expected = webhooks.signature(hook["secret"], headers["Archivah-Timestamp"], content)
    assert headers["Archivah-Signature"] == f"sha256={expected}"
    sent = json.loads(content)
    assert sent["event"] == "claim.confirmed" and sent["data"]["amount"] == CREDITS[0]["credit"]
    assert "description" not in content.decode() and "balance" not in content.decode()
    assert WebhookDelivery.unscoped.get().status == "delivered"
    assert hook["secret"] not in WebhookEndpoint.unscoped.get().secret


def test_a_dead_receiver_is_given_up_after_a_day_and_shown(paid, receiver, work):  # noqa: F811
    paid.ask("post", "webhooks", {"url": "https://erp.example.com/in", "events": ["claim.confirmed"]}, 201)
    receiver.answers = [503] * 50
    paid.decide(paid.claim(), "confirm")
    for _ in range(20):
        work()
        Job.unscoped.filter(status="waiting").update(run_at=timezone.now())
    assert len(receiver.got) == 1 + len(webhooks.DELAYS)
    assert timedelta(hours=23) < timedelta(seconds=sum(webhooks.DELAYS)) < timedelta(hours=26)
    failed = paid.ask("get", "webhooks")["failed"]
    assert [f["answer"] for f in failed] == ["503"]
    receiver.answers = []
    paid.ask("post", f"webhooks/deliveries/{failed[0]['id']}/retry")
    work()
    assert paid.ask("get", "webhooks")["failed"] == []


@pytest.mark.parametrize(
    "url", ["http://erp.example.com", "https://localhost/x", "https://127.0.0.1/x", "https://10.0.0.8/x",
            "https://[::1]/x", "https://169.254.169.254/latest", "https://user:pass@example.com/"]
)  # fmt: skip
def test_a_notification_cannot_reach_inside(url, monkeypatch):
    monkeypatch.setattr(webhooks.socket, "create_connection", lambda *a, **k: pytest.fail("it connected"))
    with pytest.raises(webhooks.Refused):
        webhooks.send(url, b"{}", {})


def test_a_job_whose_worker_died_runs_again_but_not_forever(sign_in, monkeypatch):
    a, ran = sign_in(), []
    monkeypatch.setitem(jobs.kinds, "test", jobs.Kind(ran.append, "default", (0,), None))
    with tenant_context(a.tenant.id):
        row = jobs.enqueue("test", a.tenant.id)
    lost = {"status": "running", "locked_until": timezone.now() - timedelta(minutes=1)}
    Job.unscoped.filter(id=row.id).update(**lost, attempts=1)
    assert jobs.run_all() == 1 and ran == [a.tenant.id]
    assert jobs.run(row.id) is False  # done is done
    Job.unscoped.filter(id=row.id).update(**lost, attempts=2)
    jobs.run_all()
    row.refresh_from_db()
    assert (row.status, row.error, len(ran)) == ("failed", "worker_lost", 1)


def test_long_work_keeps_its_job(sign_in, monkeypatch):
    """The hold ends in the middle and another worker looks. The late one writes nothing."""
    a, ran = sign_in(), []

    def slow(entity_id):
        ran.append(1)
        if len(ran) == 1:
            jobs.still_mine()  # renewed: nobody else may take it
            assert jobs.run(row.id) is False
            Job.unscoped.filter(id=row.id).update(locked_until=timezone.now() - timedelta(seconds=1))
            assert jobs.run(row.id) is True  # taken and finished by another
            jobs.still_mine()
            pytest.fail("it went on without its job")

    monkeypatch.setitem(jobs.kinds, "test", jobs.Kind(slow, "default", (0,), None))
    with tenant_context(a.tenant.id):
        row = jobs.enqueue("test", a.tenant.id)
    jobs.run(row.id)
    row.refresh_from_db()
    assert (row.status, row.error, row.attempts, len(ran)) == ("done", "", 2, 2)


def test_every_address_is_tried(monkeypatch):
    found = [(0, 0, 0, "", (ip, 443)) for ip in ("2606:2800:220:1::1", "93.184.216.34")]
    monkeypatch.setattr(webhooks.socket, "getaddrinfo", lambda *a, **k: found)
    tried = []

    def connect(address, timeout):
        tried.append(address[0])
        raise OSError("no route")

    monkeypatch.setattr(webhooks.socket, "create_connection", connect)
    with pytest.raises(OSError):
        webhooks.send("https://erp.example.com/", b"{}", {})
    assert tried == ["93.184.216.34", "2606:2800:220:1::1"]


@pytest.mark.parametrize("ip", ["64:ff9b::a9fe:a9fe", "::7f00:1", "::ffff:10.0.0.1", "2002:a00:1::", "224.0.0.1"])
def test_an_inside_address_in_another_form_is_refused(ip, monkeypatch):
    monkeypatch.setattr(webhooks.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (ip, 443))])
    with pytest.raises(webhooks.Refused):
        webhooks._addresses("erp.example.com", 443)


@pytest.mark.parametrize("lines, wanted", [([b"HTTP/1.1 2", b"04 No Content\r\n"], 204), ([b"x"] * 40, None)])
def test_a_receiver_that_drips_does_not_hold_the_worker(lines, wanted, monkeypatch):
    door = socket.create_server(("127.0.0.1", 0))

    def drip():
        with door, door.accept()[0] as line, contextlib.suppress(OSError):
            for piece in lines:
                line.sendall(piece)
                time.sleep(0.05)

    threading.Thread(target=drip, daemon=True).start()
    monkeypatch.setattr(webhooks, "TIMEOUT", 0.4)
    monkeypatch.setattr(webhooks, "_private_allowed", lambda: True)
    url, began = f"http://127.0.0.1:{door.getsockname()[1]}/", time.monotonic()
    if wanted:
        assert webhooks.send(url, b"{}", {}) == wanted
    else:
        with pytest.raises(TimeoutError):
            webhooks.send(url, b"{}", {})
    assert time.monotonic() - began < 1


def test_nightly_finds_a_broken_invariant(paid, capsys):  # noqa: F811
    from core.models import Note

    call_command("nightly")
    with pytest.raises(CommandError):
        paid.push(op("note.create", body="x"))
        Note.unscoped.update(version=2)  # past the journal
        call_command("nightly")
    assert Breach.objects.get().name == "I6"


# ------------------------------------------------------------ people


def test_invite_join_and_change(sign_in):
    a = sign_in()
    made = a.ask("post", "members", {"login": "٠٩١٢٣٤٥٦٧٨", "name": "سلمى", "role": "finance"}, 201)
    token, guest = made["path"].split("#")[1], Client()
    seen = guest.ask("post", "public/invitations/accept", {"token": token})
    assert seen["login"] == "0912345678" and "has_account" not in seen
    assert (
        guest.ask("post", "public/invitations/accept", {"token": token, "password": "12345"}, 400)["code"]
        == "weak_password"
    )
    guest.ask("post", "public/invitations/accept", {"token": token, "password": "كلمة مرور طويلة"}, 201)
    assert guest.ask("post", "public/invitations/accept", {"token": token}, 410)["code"] == "invitation_ended"
    member = next(m for m in a.ask("get", "members")["members"] if m["name"] == "سلمى")
    a.ask("post", f"members/{member['id']}", {"role": "reviewer", "active": False})
    me = next(m for m in a.ask("get", "members")["members"] if m["me"])
    assert a.ask("post", f"members/{me['id']}", {"role": "entry", "active": True}, 409)["code"] == "own_membership"


def test_an_invitation_does_not_open_an_existing_account(sign_in):
    a = sign_in("a")
    sign_in("b", "omar")
    made = a.ask("post", "members", {"login": "omar@example.test", "name": "x", "role": Role.ADMIN}, 201)
    token = made["path"].split("#")[1]
    guest, body = Client(), {"token": token, "password": "a brand new password"}
    assert "has_account" not in guest.ask("post", "public/invitations/accept", {"token": token})
    assert guest.ask("post", "public/invitations/accept", body, 401)["code"] == "bad_credentials"
    tries = [
        guest.post("/api/v1/public/invitations/accept", body, format="json", REMOTE_ADDR=f"9.9.9.{i}").status_code
        for i in range(12)
    ]
    assert tries[-1] == 429  # from other addresses too


def test_settings_page_address_is_one_of_a_kind(sign_in):
    a, b = sign_in("a"), sign_in("b", "omar")
    assert a.ask("post", "settings", {"page_open": True}, 400)["code"] == "page_needs_address"
    a.ask("post", "settings", {"page_slug": "one-place", "page_open": True, "name": "اسم جديد"})
    assert b.ask("post", "settings", {"page_slug": "one-place"}, 409)["code"] == "address_taken"
    assert a.ask("get", "session")["tenant"]["name"] == "اسم جديد"
