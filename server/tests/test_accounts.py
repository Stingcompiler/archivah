"""WORK_ORDER 9 and I12: one person's prepaid account."""

import threading
import uuid
from datetime import timedelta

import pytest
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.db import DatabaseError, connection, connections, transaction
from django.test import TestCase
from django.utils import timezone

from accounts import credit
from accounts.models import CreditLedger, TopUp
from core.invariants import run
from core.models import AuditEntry, FileObject, Role, Tenant
from core.tenancy import tenant_context
from documents.models import Document, FieldValue

from .conftest import PASSWORD, Client, op
from .test_documents import desk, engines, photo, seen  # noqa: F401  (fixtures)
from .test_payments import CREDITS, ROWS, xlsx


@pytest.fixture
def person(db, settings, engines, sign_in, work):  # noqa: F811
    """Someone who signed up, and the platform's own organisation that receives the money."""
    owner = sign_in("platform", "owner", Role.ADMIN)
    owner.account = owner.ask("post", "accounts", {"bank": "b", "number": "1"}, 201)["id"]
    settings.ARCHIVAH = {**settings.ARCHIVAH, "SELF_SIGNUP": True, "FREE_UNITS": 3, "UNIT_PRICE_MINOR": 10_000,
                         "PLATFORM_TENANT": str(owner.tenant.id)}  # fmt: skip
    client = Client()
    client.ask("post", "public/signup", {"name": "فاطمة", "phone": "٠٩١١ ٢٢٢ ٣٣٣", "password": PASSWORD}, 201)
    login = {"login": "0911222333", "password": PASSWORD, "client_id": str(uuid.uuid7())}
    session = client.ask("post", "session", login)
    client.owner, client.tenant = owner, Tenant.objects.get(id=session["tenant"]["id"])
    client.batch = client.ask("post", "batches", {"name": "أوراقي", "mode": "convert"}, 201)["id"]

    def add(pages=1):
        keys = [client.upload(photo(100 + i), "document")[1] for i in range(pages)]
        result = client.push(op("document.create", batch_id=client.batch, captures=keys))[0]
        work()
        return result

    client.add, client.credit = add, lambda: client.ask("get", "credit")
    return client


def test_sign_up_is_closed_until_the_owner_opens_it(db):
    body = {"name": "x", "phone": "0911222333", "password": PASSWORD}
    assert Client().ask("post", "public/signup", body, 403)["code"] == "signup_closed"


def test_sign_up_once_for_each_phone_and_with_a_limit(person):
    body = {"name": "x", "phone": "0911222333", "password": PASSWORD}
    assert Client().ask("post", "public/signup", body, 409)["code"] == "phone_taken"
    codes = [Client().post("/api/v1/public/signup", body, format="json").status_code for _ in range(6)]
    assert codes[-1] == 429


def test_pages_cost_units_and_unread_pages_come_back(person, engines):  # noqa: F811
    assert person.credit()["balance"] == 3
    assert person.add(2)["status"] == "applied" and person.credit()["balance"] == 1
    refused = person.add(2)
    assert refused["code"] == "no_credit" and person.credit()["balance"] == 1
    assert Document.unscoped.count() == 1  # nothing was taken for it, and nothing was made
    engines[0].say = lambda n: None
    person.add(1)
    assert person.credit()["balance"] == 1
    assert run()["I12"] == 0


def test_i12_in_the_database(person):
    with tenant_context(person.tenant.id):
        for change in ({"units": -4}, {"units": -4, "balance": 99}):
            with pytest.raises(DatabaseError), transaction.atomic():
                CreditLedger(kind="spent", **change).save()
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("update accounts_creditledger set units = 100")


def test_a_transfer_becomes_units_only_after_the_statement(person, work):
    row, owner = CREDITS[0], person.owner
    body = {"account_id": person.credit()["accounts"][0]["id"], "reference": row["ref"], "amount": row["credit"],
            "paid_on": str(row["date"])}  # fmt: skip
    sent = person.ask("post", "credit/topups", body, 201)
    assert sent["status"] == "waiting" and person.credit()["balance"] == 3
    file, _ = owner.upload(xlsx(ROWS), "table")
    owner.ask("post", "statements", {"account_id": owner.account, "file_id": file}, 201)
    work()
    claim = owner.ask("get", "claims?list=matched")["claims"][0]
    assert claim["payer_name"] == "فاطمة" and person.credit()["balance"] == 3
    owner.ask("post", f"claims/{claim['id']}/confirm", {"version": claim["version"]})
    units = row["credit"] // 10_000
    assert person.credit()["balance"] == 3 + units and person.credit()["topups"][0]["status"] == "credited"
    owner.ask("post", f"claims/{claim['id']}/reverse", {"version": claim["version"] + 1, "note": "مرتجع"})
    assert person.credit()["balance"] == 3 and TopUp.unscoped.get().status == "reversed"
    assert not any(run().values())


def test_deleting_leaves_nothing_of_the_document(person):
    done = person.add(1)["entity"]["id"]
    read = person.ask("get", f"documents/{done}")["document"]
    person.push(op("document.review", done, fields_seen=seen(read, **{"page-1": "سر شخصي جداً"})))
    stored = list(FileObject.unscoped.filter(tenant=person.tenant).values_list("storage_key", flat=True))
    assert len(stored) == 2 and all(default_storage.exists(k) for k in stored)
    with TestCase.captureOnCommitCallbacks(execute=True):
        person.ask("post", f"documents/{done}/purge")
    assert not any(default_storage.exists(k) for k in stored)
    assert FieldValue.unscoped.count() == Document.unscoped.count() == 0
    assert person.pull(f"batch:{person.batch}")["changes"][-1]["deleted"] is True
    log = str(list(AuditEntry.unscoped.filter(tenant=person.tenant).values()))
    assert "document.purged" in log and "سر شخصي" not in log
    assert not any(run().values())


def test_old_documents_go_by_themselves(person, desk):  # noqa: F811
    person.add(1)
    kept = desk.add(desk.batch())
    Document.unscoped.update(created_at=timezone.now() - timedelta(days=8))
    call_command("nightly")
    assert [str(d.id) for d in Document.unscoped.all()] == [kept]  # an organisation's archive stays (R3)
    desk.ask("post", f"documents/{kept}/purge", status=404)


@pytest.mark.django_db(transaction=True)
def test_spending_at_the_same_moment_never_goes_below_zero(person):
    results, barrier = [], threading.Barrier(5)

    def spend():
        barrier.wait()
        try:
            with tenant_context(person.tenant.id), transaction.atomic():
                credit.spend(1, uuid.uuid7())
            results.append("ok")
        except Exception as why:
            results.append(type(why).__name__)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=spend) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["ApiError", "ApiError", "ok", "ok", "ok"]
