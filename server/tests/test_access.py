"""Signing in, devices, and isolation for every endpoint (R9)."""

import logging
import uuid

import pytest
from rest_framework.test import APIClient

from config.logs import SafeFormatter
from core.models import Membership, Note, Role

from .conftest import PASSWORD, op
from .test_files import store
from .test_isolation import CORE, tenant_endpoints

API = "/api/v1"


def attempt(client=None, **changes):
    data = {"login": "sara@example.test", "password": PASSWORD, "client_id": str(uuid.uuid7())} | changes
    return (client or APIClient()).post(f"{API}/session", data, format="json")


def test_session_says_who_is_signed_in(sign_in):
    a = sign_in(role=Role.ENTRY)
    session = a.get(f"{API}/session").json()
    assert (session["signed_in"], session["role"], session["can_write"]) == (True, "entry", True)
    assert a.delete(f"{API}/session").json()["signed_in"] is False
    assert a.get(f"{API}/sync/pull?scope=notes").status_code == 401
    admin = sign_in(name="omar")
    assert [d["id"] for d in admin.get(f"{API}/devices").json()["devices"]] == [admin.device_id]


def test_bad_credentials_say_nothing_about_which_part(sign_in):
    sign_in()
    wrong, unknown = attempt(password="wrong"), attempt(login="nobody@example.test")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() and wrong.json()["code"] == "bad_credentials"


def test_repeated_guesses_are_stopped(sign_in):
    sign_in()
    codes = [attempt(password="wrong").status_code for _ in range(10)]
    assert codes[-1] == 429 and attempt().json()["code"] == "throttled"


def test_phone_logins_accept_arabic_digits(sign_in):
    a = sign_in()
    a.user.login = "0912345678"
    a.user.save()
    assert attempt(login="٠٩١٢ ٣٤٥ ٦٧٨").status_code == 200


def test_a_user_of_two_tenants_chooses_one(sign_in):
    sign_in("a"), sign_in("b")
    answer = attempt().json()
    assert answer["code"] == "choose_tenant" and [t["name"] for t in answer["details"]["tenants"]] == ["a", "b"]
    assert attempt(tenant_id=answer["details"]["tenants"][1]["id"]).json()["tenant"]["name"] == "b"
    assert attempt(tenant_id=str(uuid.uuid7())).json()["code"] == "no_tenant"


def test_csrf_is_required(sign_in):
    sign_in()
    strict = APIClient(enforce_csrf_checks=True)
    assert attempt(strict).status_code == 403
    token = strict.get(f"{API}/session").json()["csrf_token"]
    signed = strict.post(
        f"{API}/session",
        {"login": "sara@example.test", "password": PASSWORD, "client_id": str(uuid.uuid7())},
        format="json",
        headers={"X-CSRFToken": token},
    )
    assert signed.status_code == 200
    body = {"ops": [op("note.create", body="x")]}
    assert strict.post(f"{API}/sync/push", body, format="json").status_code == 403
    fresh = {"X-CSRFToken": signed.json()["csrf_token"]}
    assert strict.post(f"{API}/sync/push", body, format="json", headers=fresh).status_code == 200


def test_a_revoked_device_stops_at_once(sign_in):
    admin, phone = sign_in(), sign_in(name="omar", role=Role.ENTRY)
    assert phone.get(f"{API}/devices").status_code == 403
    assert {d["user"] for d in admin.get(f"{API}/devices").json()["devices"]} == {"sara", "omar"}
    assert admin.post(f"{API}/devices/{phone.device_id}/revoke").status_code == 200
    assert phone.get(f"{API}/sync/pull?scope=notes").json()["code"] == "session_ended"
    assert phone.get(f"{API}/session").json()["signed_in"] is False


def test_a_removed_member_or_closed_tenant_stops_at_once(sign_in):
    a, b = sign_in("a"), sign_in("b", "omar")
    Membership.unscoped.filter(user=a.user).update(active=False)
    b.tenant.active = False
    b.tenant.save()
    for client in (a, b):
        assert client.get(f"{API}/sync/pull?scope=notes").status_code == 401


def test_every_endpoint_is_isolated(sign_in):
    """The shared core. The units are in test_isolation.py, which also finds any endpoint nobody covered."""
    a, b = sign_in("a"), sign_in("b", "omar")
    create = op("note.create", body="secret of a")
    a.push(create)
    upload = a.post(
        f"{API}/uploads", {"size": 5, "sha256": "0" * 64}, format="json", headers={"Idempotency-Key": "k" * 10}
    ).json()["id"]
    stored = store(a, b"%PDF-1.4 a")["file_id"]
    raw = {"data": b"12345", "content_type": "application/octet-stream"}
    checks = {
        "sync/push": lambda: (
            b.push(op("note.update", create["entity_id"], body="b", base_version=1))[0]["code"] == "not_found"
            and b.push(op("note.create", create["entity_id"], body="b"))[0]["entity"] is None
        ),
        "sync/pull": lambda: b.pull()["changes"] == [] and b.pull()["next"] == 0,
        "devices": lambda: [d["id"] for d in b.get(f"{API}/devices").json()["devices"]] == [b.device_id],
        "devices/<uuid:device_id>/revoke": lambda: b.post(f"{API}/devices/{a.device_id}/revoke").status_code == 404,
        "uploads": lambda: (
            b.post(
                f"{API}/uploads", {"size": 9, "sha256": "1" * 64}, format="json", headers={"Idempotency-Key": "k" * 10}
            ).status_code
            == 201
        ),
        "uploads/<uuid:upload_id>": lambda: b.get(f"{API}/uploads/{upload}").status_code == 404,
        "uploads/<uuid:upload_id>/parts/<int:number>": lambda: (
            b.put(f"{API}/uploads/{upload}/parts/0", **raw).status_code == 404
        ),
        "uploads/<uuid:upload_id>/complete": lambda: b.post(f"{API}/uploads/{upload}/complete").status_code == 404,
        "files/<uuid:file_id>/link": lambda: b.get(f"{API}/files/{stored}/link").status_code == 404,
    }
    assert set(checks) == CORE and CORE <= set(tenant_endpoints())
    for name, isolated in checks.items():
        assert isolated(), name
    assert Note.unscoped.get().body == "secret of a"
    assert APIClient().get(f"{API}/sync/pull?scope=notes").status_code == 401


def test_errors_have_one_shape(client, db):
    for path in ("/nowhere", f"{API}/nowhere", f"{API}/devices"):
        assert set(client.get(path).json()) == {"code", "message_ar", "details"}
    assert client.get(f"{API}/health").json() == {"ok": True}


def test_r5_logs_never_hold_the_message():
    try:
        raise ValueError("account 123456 of a customer")
    except ValueError as why:
        record = logging.LogRecord("x", logging.ERROR, "", 0, "failed", (), (type(why), why, why.__traceback__))
    text = SafeFormatter("{message}", style="{").format(record)
    assert "ValueError" in text and "123456" not in text


@pytest.mark.parametrize("missing", ["ARCHIVAH_SECRET_KEY", "ARCHIVAH_DB_PASSWORD"])
def test_production_needs_its_secrets(missing):
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, "-c", "import config.settings"],
        capture_output=True,
        text=True,
        env={
            "ARCHIVAH_ENV": "production",
            "PATH": "",
            **{
                k: "x"
                for k in (
                    "ARCHIVAH_SECRET_KEY",
                    "ARCHIVAH_HOSTS",
                    "ARCHIVAH_ORIGINS",
                    "ARCHIVAH_DB_NAME",
                    "ARCHIVAH_DB_USER",
                    "ARCHIVAH_DB_PASSWORD",
                )
                if k != missing
            },
        },
    )
    assert result.returncode and f"{missing} is required" in result.stderr


def test_a_lost_device_is_told_to_erase_itself(sign_in):
    admin, phone, other = sign_in(name="omar"), sign_in(name="sara"), sign_in(name="huda", role=Role.REVIEWER)

    def asks(who, device_id):
        return who.get(f"{API}/session", {"device": device_id}).json().get("wipe", False)

    listed = lambda: {d["id"]: d for d in admin.get(f"{API}/devices").json()["devices"]}  # noqa: E731
    assert not asks(phone, phone.device_id)
    admin.post(f"{API}/devices/{phone.device_id}/revoke", {"wipe": True}, format="json")
    assert listed()[phone.device_id]["wipe"] and listed()[phone.device_id]["wipe_told_at"] is None
    assert asks(phone, phone.device_id)
    assert asks(APIClient(), phone.device_id)  # also when its session is long over
    assert listed()[phone.device_id]["wipe_told_at"]

    # Ended without the word "lost": nothing is erased, and it leaves the list.
    admin.post(f"{API}/devices/{other.device_id}/revoke")
    assert not asks(other, other.device_id) and other.device_id not in listed()
    assert not asks(APIClient(), "nonsense") and not asks(APIClient(), str(uuid.uuid7()))
