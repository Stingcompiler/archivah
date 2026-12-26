"""R9 for every endpoint of the units: organisation b meets organisation a's ids and gets nothing.

The endpoints come from the URL table, so a new one is tried without being listed. One that takes a new kind of
id, or a create that is not described here, fails until someone describes it.
"""

import re

import pytest
from django.urls import get_resolver

from core.models import Role
from core.tenant_view import TenantView
from documents.models import Document, FieldValue, Subject
from documents.ready import READY
from payments.models import BankTransaction, ClaimReading, Payer, PaymentClaim, StatementImport

from .conftest import op
from .test_documents import photo, seen
from .test_payments import CREDITS, ROWS, xlsx

CORE = {
    "sync/push", "sync/pull", "devices", "devices/<uuid:device_id>/revoke", "uploads", "uploads/<uuid:upload_id>",
    "uploads/<uuid:upload_id>/parts/<int:number>", "uploads/<uuid:upload_id>/complete", "files/<uuid:file_id>/link",
}  # fmt: skip


def tenant_endpoints() -> dict:
    found = {}
    for unit in get_resolver().url_patterns:
        for p in unit.url_patterns:
            if issubclass(p.callback.cls, TenantView):
                found[str(p.pattern)] = p.callback.cls
    return found


@pytest.fixture
def world(sign_in, work):
    """Organisation a with one of everything. Returns (b's client, a's ids by the name used in addresses)."""
    a = sign_in("a")
    account = a.ask("post", "accounts", {"bank": "بنك الاختبار", "number": "777001"}, 201)["id"]
    a.ask("post", "payers", {"payers": [{"external_id": "A-1", "name": "سر المؤسسة الأولى"}]}, 201)
    file, _ = a.upload(xlsx(ROWS), "table")
    a.ask("post", "statements", {"account_id": account, "file_id": file}, 201)
    work()
    row = CREDITS[0]
    picture, capture = a.upload(b"%PDF-1.4 a")
    a.push(op("claim.create", payer_name="سر المؤسسة الأولى", reference=row["ref"], amount=row["credit"],
              paid_on=str(row["date"]), capture_id=capture))  # fmt: skip
    key = a.ask("post", "keys", {"name": "سر المؤسسة الأولى"}, 201)["id"]
    hook = a.ask("post", "webhooks", {"url": "https://a.example.com/x", "events": ["claim.confirmed"]}, 201)["id"]
    a.ask("post", "members", {"login": "new@example.test", "name": "سر المؤسسة الأولى", "role": "entry"}, 201)
    people = a.ask("get", "members")
    template = a.ask("post", "templates", READY["certificate"] | {"ready": "certificate"}, 201)["id"]
    batch = a.ask("post", "batches", {"name": "سر المؤسسة الأولى", "template_id": template}, 201)["id"]
    _, paper = a.upload(photo(), "document")
    document = a.push(op("document.create", batch_id=batch, captures=[paper]))[0]["entity"]["id"]
    work()
    read = a.ask("get", f"documents/{document}")["document"]
    done = op(
        "document.review", document, fields_seen=seen(read, name="سر المؤسسة الأولى"), decision="approved", note="x"
    )
    assert a.push(done)[0]["status"] == "applied"
    record = read["record"]["id"]
    token = a.ask("post", f"records/{record}/tokens", {"shown": ["name"]}, 201)["id"]
    ids = {
        "template_id": template,
        "batch_id": batch,
        "document_id": document,
        "record_id": record,
        "token_id": token,
        "subject_id": Subject.unscoped.get().id,
        "account_id": account,
        "import_id": StatementImport.unscoped.get().id,
        "claim_id": PaymentClaim.unscoped.get().id,
        "reading_id": ClaimReading.unscoped.get().id,
        "key_id": key,
        "endpoint_id": hook,
        "delivery_id": hook,
        "member_id": people["members"][0]["id"],
        "invitation_id": people["invitations"][0]["id"],
        "file_id": picture,
        "capture_id": capture,
    }
    return a, sign_in("b", "omar"), ids


BODIES = {
    "accounts/<uuid:account_id>/active": {"active": False},
    "statements/<uuid:import_id>/columns": {"roles": []},
    "statements/<uuid:import_id>/void": {"note": "x"},
    r"^claims/(?P<claim_id>[0-9a-f-]{36})/(?P<action>confirm|reject|reverse)$": {"version": 1, "note": "x"},
    "templates/<uuid:template_id>": {"name": "x", "fields": READY["certificate"]["fields"]},
    "batches/<uuid:batch_id>/lease": {"count": 1},
    "records/<uuid:record_id>/tokens": {"shown": ["name"]},
    "documents/<uuid:document_id>/type": {"type": "text"},
    "documents/<uuid:document_id>/file": {"none": True},
    "subjects/<uuid:subject_id>": {"name": "x"},
    "members/<uuid:member_id>": {"role": Role.ADMIN, "active": False},
}
# Creates and searches: what b sends, with a's ids in it, and the answer b must get.
CREATES = {
    "statements": lambda i: ({"account_id": i["account_id"], "file_id": i["file_id"]}, 404),
    "claims/confirm": lambda i: ({"ids": [str(i["claim_id"])]}, 200),  # answers for each one: all "not found"
    "readings": lambda i: ({"capture_id": i["capture_id"]}, 404),
    "batches": lambda i: ({"name": "x", "template_id": i["template_id"]}, 400),
    "documents": lambda i: ({}, 403),  # for client systems
    "credit/topups": lambda i: ({}, 404),  # for one person's account
    "payers/import": lambda i: ({"file_id": i["file_id"]}, 400),
}
# These name no other row.
OWN = {
    "accounts",
    "payers",
    "keys",
    "webhooks",
    "members",
    "settings",
    "claims",
    "templates",
    "inbox",
}  # these name no other row


def test_no_endpoint_shows_or_changes_another_organisation(world):
    a, b, ids = world
    kinds = (BankTransaction, Document, FieldValue, Payer, PaymentClaim, StatementImport, Subject)
    before = {m: list(m.unscoped.filter(tenant=a.tenant).order_by("id").values()) for m in kinds}
    secret = {str(i) for i in ids.values()} | {"سر المؤسسة الأولى", "777001"}
    for pattern, view in tenant_endpoints().items():
        if pattern in CORE:
            continue
        path = re.sub(r"\^|\$|\(\?P<action>(\w+)[^)]*\)", r"\1", pattern)
        path = re.sub(r"\(\?P<(\w+)>[^)]*\)|<\w+:(\w+)>", lambda m: str(ids[m[1] or m[2]]), path)
        has_id = path != pattern
        if hasattr(view, "get"):
            query = "?start=2020-01-01&end=2030-01-01" if pattern.startswith("reports") else ""
            allowed = not isinstance(view.roles, set | frozenset) or Role.ADMIN in view.roles
            hidden = has_id or pattern == "credit"
            answer = b.ask("get", path + query, status=404 if hidden else 200) if allowed else ""
            assert not [s for s in secret if s in str(answer)], pattern
        if hasattr(view, "post"):
            if has_id:
                b.ask("post", path, BODIES.get(pattern), 404)
            elif pattern in CREATES:
                body, status = CREATES[pattern](ids)
                answer = b.ask("post", path, body, status)
                if pattern == "claims/confirm":
                    assert answer["confirmed"] == [] and answer["left"][0]["code"] == "not_found"
            else:
                assert pattern in OWN, f"{pattern}: describe its create in CREATES"
    for model, rows in before.items():
        assert list(model.unscoped.filter(tenant=a.tenant).order_by("id").values()) == rows
    wrong = b.push(op("claim.create", payer_name="x", reference="12345678", amount=1, paid_on="2026-11-01",
                      account_id=ids["account_id"], capture_id=ids["capture_id"]))[0]  # fmt: skip
    assert wrong["status"] == "rejected"
    sent = {"batch_id": ids["batch_id"], "captures": [ids["capture_id"]]}
    late = {"decision": "rejected", "note": "x"}
    for kind, target, data in (("document.create", None, sent), ("document.review", ids["document_id"], late)):
        answer = b.push(op(kind, target, **data))[0]
        assert answer["status"] == "rejected" and answer["entity"] is None
    assert b.pull(f"batch:{ids['batch_id']}")["changes"] == []
