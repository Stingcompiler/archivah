"""WORK_ORDER 7.9, the acceptance of unit 2, with an engine that reads what the test tells it to."""

import io
import json
import threading
import uuid
from datetime import timedelta
from pathlib import Path

import openpyxl
import pypdfium2
import pytest
from django.db import DatabaseError, connection, connections, transaction
from django.utils import timezone
from PIL import Image

from core import jobs
from core.invariants import record, run
from core.models import FileObject, Job, Role
from core.tenancy import tenant_context
from documents import fields, processing
from documents.models import BatchLease, FieldValue, Page
from documents.ready import READY
from links.models import WebhookDelivery
from reading.engine import PageText, Unreadable

from .conftest import Client, op

PAPER = "شهادة\nالاسم: طالب {n}\nالبرنامج: علوم الحاسوب\nسنة التخرج: ٢٠٢٥\nرقم الشهادة: C-{n}"


def photo(shade=200, size=(600, 800)):
    out = io.BytesIO()
    Image.new("RGB", size, (shade, shade, shade)).save(out, "JPEG")
    return out.getvalue()


class Engine:
    name, external = "test-engine", False

    def __init__(self):
        self.calls, self.say = 0, lambda n: PAPER.format(n=n)

    def read(self, image):
        self.calls += 1
        text = self.say(self.calls)
        if text is None:
            raise Unreadable
        return PageText(text)


@pytest.fixture
def engines(monkeypatch):
    found = [Engine()]
    monkeypatch.setattr(processing, "engines", lambda allowed: [e for e in found if allowed or not e.external])
    return found


@pytest.fixture
def desk(sign_in, engines, work):
    client = sign_in("a", "sara", Role.ADMIN)

    def template(ready="certificate"):
        t = READY[ready]
        body = {"name": t["name"], "fields": t["fields"], "ready": ready}
        return client.ask("post", "templates", body, 201)

    def batch(ready="certificate", **more):
        body = {"name": "دفعة", "template_id": template(ready)["id"]} | more
        return client.ask("post", "batches", body, 201)["id"]

    def add(batch_id, *contents, who=client, **more):
        keys = [who.upload(c, "document")[1] for c in contents or [photo()]]
        result = who.push(op("document.create", batch_id=batch_id, captures=keys, **more))[0]
        assert result["status"] == "applied", result
        work()
        return result["entity"]["id"]

    client.template, client.batch, client.add = template, batch, add
    client.see = lambda d: client.ask("get", f"documents/{d}")["document"]
    return client


def seen(document, **changes):
    now = {f["key"]: f["value"] for f in document["record"]["fields"]}
    return {k: {"from": v, "to": changes.get(k, v)} for k, v in now.items()}


def approve(client, document, **changes):
    done = op("document.review", document["id"], fields_seen=seen(document, **changes), decision="approved")
    return client.push(done)[0]


def test_1_from_picture_to_export(desk):
    batch = desk.batch()
    ids = [desk.add(batch) for _ in range(3)]
    first = desk.see(ids[0])
    values = {f["key"]: f["value"] for f in first["record"]["fields"]}
    assert values == {"name": "طالب 1", "program": "علوم الحاسوب", "year": "2025", "grade": "", "serial": "C-1"}
    assert desk.ask("get", f"batches/{batch}")["batch"]["to_review"] == 3
    assert approve(desk, first, name="طالب أول")["status"] == "applied"
    assert approve(desk, desk.see(ids[1]))["status"] == "applied"

    sent = desk.ask("get", f"batches/{batch}/export?as_file=json")
    assert [r["values"]["name"] for r in sent["records"]] == ["طالب أول", "طالب 2"]  # 5: the third is not approved
    sheet = openpyxl.load_workbook(io.BytesIO(desk.ask("get", f"batches/{batch}/export"))).active
    assert [c.value for c in sheet[2]][:4] == [1, "طالب أول", "علوم الحاسوب", 2025] and sheet.max_row == 3

    assert desk.ask("post", f"batches/{batch}/complete", status=409)["code"] == "batch_unfinished"
    third = op("document.review", ids[2], decision="rejected", note="صورة مهتزة")
    assert desk.push(third)[0]["status"] == "applied"
    assert desk.ask("post", f"batches/{batch}/complete")["status"] == "completed"
    late = desk.push(op("document.create", batch_id=batch, captures=[desk.upload(photo(), "document")[1]]))[0]
    assert late["code"] == "batch_completed"
    assert not any(run().values())


def test_4_what_was_read_stays_after_every_correction(desk):
    batch = desk.batch()
    document = desk.see(desk.add(batch))
    for name in ("أ", "ب"):
        desk.push(op("document.review", document["id"], fields_seen={"name": seen(document, name=name)["name"]}))
        document = desk.see(document["id"])
    name = document["record"]["fields"][0]
    assert (name["value"], name["read_value"]) == ("ب", "طالب 1")
    for sql in ("update documents_fieldvalue set read_value = 'x'", "update documents_fieldvalue set key = 'x'"):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)


def test_an_approved_record_is_locked(desk):
    batch = desk.batch()
    document = desk.see(desk.add(batch))
    approve(desk, document)
    late = desk.push(op("document.review", document["id"], fields_seen={"name": seen(document, name="x")["name"]}))[0]
    assert late["status"] == "conflict"
    conflict = desk.pull("conflicts:mine")["changes"][-1]["data"]
    assert (conflict["field"], conflict["mine"], conflict["server"]) == ("name", "x", "طالب 1")
    mine = desk.push(op("conflict.resolve", conflict["id"], choice="mine"))[0]
    assert (mine["status"], mine["code"]) == ("rejected", "record_closed")
    assert desk.push(op("conflict.resolve", conflict["id"], choice="server"))[0]["status"] == "applied"
    for sql in ("update documents_fieldvalue set value = 'x'", "update documents_extractionrecord set status = 'x'"):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)


def test_3_two_reviewers_never_hold_the_same_record(desk, sign_in):
    batch = desk.batch()
    for _ in range(5):
        desk.add(batch)
    other = sign_in("a", "omar", Role.ENTRY)
    mine = {d["id"] for d in desk.ask("post", f"batches/{batch}/lease", {"count": 3})["documents"]}
    theirs = {d["id"] for d in other.ask("post", f"batches/{batch}/lease", {"count": 5})["documents"]}
    assert (len(mine), len(theirs)) == (3, 2) and not mine & theirs
    held = sorted(mine)[0]
    assert other.ask("post", f"documents/{held}/open", status=409)["code"] == "leased"
    change = op("document.review", held, fields_seen={"name": seen(desk.see(held), name="x")["name"]})
    assert other.push(change)[0]["code"] == "leased"
    assert {d["id"] for d in desk.ask("post", f"batches/{batch}/lease", {"count": 3})["documents"]} == mine
    assert desk.ask("post", f"batches/{batch}/release")["released"] == 3
    other.ask("post", f"documents/{held}/open")
    with tenant_context(desk.tenant.id), pytest.raises(DatabaseError), transaction.atomic():
        lease = BatchLease.objects.filter(released_at=None).first()
        BatchLease(record=lease.record, user=desk.user, device_id=desk.device_id, expires_at=timezone.now()).save()


def test_late_corrections(desk, sign_in):
    batch = desk.batch()
    a, b = (desk.see(desk.add(batch)) for _ in range(2))
    desk.ask("post", f"batches/{batch}/lease", {"count": 2})
    BatchLease.unscoped.update(expires_at=timezone.now() - timedelta(minutes=1))
    other = sign_in("a", "omar", Role.ENTRY)
    other.ask("post", f"batches/{batch}/lease", {"count": 2})
    # Nobody changed a: the late work is accepted. b was changed: the user chooses.
    assert approve(desk, a, name="متأخر")["status"] == "applied"
    other.push(op("document.review", b["id"], fields_seen={"name": seen(b, name="عمر")["name"]}))
    late = approve(desk, b, name="سارة", serial="S-9")
    assert late["status"] == "conflict" and late["entity"]["status"] == "needs_review"
    now = {f["key"]: f["value"] for f in late["entity"]["record"]["fields"]}
    assert (now["name"], now["serial"]) == ("عمر", "S-9")  # the untouched field is saved, the other waits
    conflict = desk.pull("conflicts:mine")["changes"][-1]["data"]
    assert desk.push(op("conflict.resolve", conflict["id"], choice="mine"))[0]["status"] == "applied"
    assert desk.see(b["id"])["record"]["fields"][0]["value"] == "سارة"
    assert not any(run().values())


def test_a_person_approves_what_they_saw(desk):
    """Another change they never saw stops the approval, though they did not touch that field."""
    batch = desk.batch()
    document = desk.see(desk.add(batch))
    old = seen(document)
    desk.push(op("document.review", document["id"], fields_seen={"serial": {"from": "C-1", "to": "C-7"}}))
    late = desk.push(op("document.review", document["id"], fields_seen=old, decision="approved"))[0]
    assert late["status"] == "conflict" and late["entity"]["status"] == "needs_review"
    part = op("document.review", document["id"], fields_seen={"name": old["name"]}, decision="approved")
    assert desk.push(part)[0]["code"] == "invalid"


def test_2_the_same_work_sent_twice_is_done_once(desk):
    batch = desk.batch()
    key = desk.upload(photo(), "document")[1]
    create = op("document.create", batch_id=batch, captures=[key])
    assert [desk.push(create)[0]["status"] for _ in range(3)] == ["applied", "duplicate", "duplicate"]
    jobs.run_all()
    document = desk.see(create["entity_id"])
    done = op("document.review", document["id"], fields_seen=seen(document, name="x"), decision="approved")
    assert [desk.push(done)[0]["status"] for _ in range(2)] == ["applied", "duplicate"]
    pulled = desk.pull(f"batch:{batch}")["changes"]
    assert [c["data"]["status"] for c in pulled] == ["approved"]


def test_flags(desk, engines):
    second = Engine()
    engines.append(second)
    engines[0].say = lambda n: "الاسم: سعاد\nالبرنامج: طب\nسنة التخرج: 1066"
    second.say = lambda n: "الاسم: سعد\nالبرنامج: طب\nسنة التخرج: 1066"
    batch = desk.batch()
    document = desk.see(desk.add(batch))
    flags = {f["key"]: (f["flag"], f["second_value"]) for f in document["record"]["fields"]}
    assert flags["name"] == ("engines_differ", "سعد") and flags["year"] == ("rule", "")
    assert flags["program"] == ("", "") and flags["serial"][0] == "not_read"
    refused = approve(desk, document)
    assert refused["code"] == "reason_required" and "سنة التخرج" in refused["message_ar"]
    assert approve(desk, document, year="2020")["status"] == "applied"


def test_unreadable_or_no_engine_still_gives_a_record(desk, engines):
    engines[0].say = lambda n: None
    batch = desk.batch()
    document = desk.see(desk.add(batch))
    assert document["pages"][0]["problem"] == "unreadable" and document["pages"][0]["file_id"]
    assert {f["flag"] for f in document["record"]["fields"]} == {"not_read"}
    engines.clear()
    assert desk.see(desk.add(batch))["pages"][0]["problem"] == "no_engine"


def test_6_pages_stay_home_unless_allowed(desk, engines):
    engines[0].external = True
    batch = desk.batch()
    desk.add(batch)
    assert engines[0].calls == 0
    desk.ask("post", "settings", {"external_processing": True})
    desk.add(batch)
    assert engines[0].calls == 1


def make_pdf(tmp_path, lines):
    from reportlab.pdfgen.canvas import Canvas

    canvas = Canvas(str(tmp_path / "x.pdf"))
    for line in lines:
        canvas.drawString(50, 700, line)
        canvas.showPage()
    canvas.save()
    return (tmp_path / "x.pdf").read_bytes()


def test_pdf_as_one_document_or_one_for_each_page(desk, tmp_path, engines):
    content = make_pdf(tmp_path, ["x", "y", "z"])
    batch = desk.batch()
    assert len(desk.see(desk.add(batch, content))["pages"]) == 3
    desk.add(batch, content, split=True)
    assert desk.ask("get", f"batches/{batch}")["batch"]["documents_total"] == 4
    before = engines[0].calls
    desk.add(batch, make_pdf(tmp_path, ["Name of the student and forty letters or more in it"]))
    assert engines[0].calls == before  # it holds its own text: nothing to guess
    broken = desk.push(op("document.create", batch_id=batch, captures=[desk.upload(b"%PDF-1.4 x", "document")[1]]))[0]
    assert broken["code"] == "unreadable_file"


def test_editing_a_template_leaves_old_records_alone(desk):
    batch = desk.batch()
    document = desk.see(desk.add(batch))
    batch_now = desk.ask("get", f"batches/{batch}")["batch"]
    path = f"templates/{batch_now['template']['id']}"
    fields_now = desk.ask("get", path)["fields"][:2]
    assert desk.ask("post", path, {"name": "شهادة 2", "fields": fields_now})["version"] == 2
    assert approve(desk, document)["status"] == "applied" and len(desk.see(document["id"])["record"]["fields"]) == 5
    assert len(desk.see(desk.add(batch))["record"]["fields"]) == 2
    assert len(desk.ask("get", f"{path}?version=1")["fields"]) == 5
    bad = [{"key": "x", "label": "x", "type": "text", "rules": {"regex": ".*"}}]
    desk.ask("post", path, {"name": "x", "fields": bad}, 400)


def test_archive_and_verification(desk):
    batch = desk.batch()
    document = desk.see(desk.add(batch))
    record = document["record"]["id"]
    assert desk.ask("get", "records")["records"] == []
    desk.ask("post", f"records/{record}/tokens", {"shown": ["name"]}, 404)
    approve(desk, document)
    assert [r["document_id"] for r in desk.ask("get", "records?q=الحاسوب 1")["records"]] == [document["id"]]
    assert desk.ask("get", "records?q=غيره")["records"] == []
    desk.ask("post", f"records/{record}/reference", {"external_ref": "ERP-5"})
    assert len(desk.ask("get", "records?external_ref=ERP-5")["records"]) == 1
    made = desk.ask("post", f"records/{record}/tokens", {"shown": ["name", "program", "year"]}, 201)
    guest, token = Client(), made["path"].split("#")[1]
    page = guest.ask("post", "public/verify", {"token": token})
    assert [f["value"] for f in page["fields"]] == ["طالب 1", "علوم الحاسوب", "2025"]
    assert page["statement"] == "تحقق من أرشيف المؤسسة، وليس توثيقاً رسمياً" and page["tenant"] == "a"
    desk.ask("post", f"tokens/{made['id']}/revoke")
    assert guest.ask("post", "public/verify", {"token": token}, 404)["code"] == "not_verified"  # 7


def test_converting_a_long_document(desk, engines):
    engines[0].say = lambda n: f"صفحة رقم {n}\nنص عربي مع English"
    batch = desk.ask("post", "batches", {"name": "كتاب", "mode": "convert"}, 201)["id"]
    document = desk.see(desk.add(batch, photo(200), photo(180)))
    path = f"documents/{document['id']}/export"
    desk.ask("get", path, status=404)  # not approved yet
    approve(desk, document, **{"page-2": "الصفحة المصححة"})
    text = desk.ask("get", f"{path}?as_file=md").decode()
    assert "صفحة رقم 1" in text and "الصفحة المصححة" in text and "صفحة رقم 2" not in text
    from docx import Document as Word

    assert Word(io.BytesIO(desk.ask("get", f"{path}?as_file=docx"))).paragraphs[0].text == "صفحة رقم 1"
    with pypdfium2.PdfDocument(desk.ask("get", f"{path}?as_file=pdf")) as pdf:
        found = [pdf[i].get_textpage() for i in range(2)]
        assert found[0].search("عربي").get_next() and found[1].search("المصححة").get_next()


# ------------------------------------------------------------------ invoices


def line(name, qty, price, total):
    return {"name": name, "qty": qty, "price": price, "total": total}


def test_an_invoice_must_add_up(desk, engines):
    engines[0].say = lambda n: (
        "المورد: مؤسسة تجريبية\nالتاريخ: 2026-11-03\n"
        "| الصنف | الكمية | السعر | الإجمالي |\n|---|---|---|---|\n"
        "| ورق | ٣ | 1,500.50 | 4,501.50 |\n| حبر | 1 | 900 | 900 |"
        "\nالمجموع: 5,401.50"
    )
    batch = desk.batch("invoice")
    document = desk.see(desk.add(batch))
    values = {f["key"]: f for f in document["record"]["fields"]}
    assert json.loads(values["items"]["value"])[0] == line("ورق", "3", "1500.5", "4501.5")
    assert values["total"]["value"] == "5401.5" and values["total"]["flag"] == ""
    assert approve(desk, document, total="5000")["code"] == "reason_required"
    assert approve(desk, document)["status"] == "applied"
    book = openpyxl.load_workbook(io.BytesIO(desk.ask("get", f"batches/{batch}/export")))
    assert [c.value for c in book["الأصناف"][2]] == [1, "ورق", 3, 1500.5, 4501.5]


def test_a_table_read_as_one_line():
    head = "فاتورة رقم 4471 الصنف الكمية السعر الإجمالي "
    good = head + "ورق A4 ١٢ 1500.50 18,006.00 حبر أسود 3 9000 27000 الإجمالي: 45006"
    assert json.loads(processing.table_items(good)) == [
        line("ورق A4", "12", "1500.5", "18006"),
        line("حبر أسود", "3", "9000", "27000"),
    ]
    assert processing.table_items(good.replace("27000", "27001")) == ""  # one wrong row, so none is trusted
    assert processing.table_items(head + "ورق 2 3 6 حبر 9000 الإجمالي: 9006") == ""  # a row with a missing number
    assert processing.table_items("ورق 2 3 6") == ""


# The web app checks the same cases (web/tests/fields.test.ts), so the two never drift apart.
SHARED = json.loads(Path(__file__).with_name("field_rules.json").read_text("utf-8"))


@pytest.mark.parametrize(
    ("kind", "rules", "value", "broken"),
    [*SHARED, ("date", {}, "31/02/2026", True), ("date", {}, "3 مايو 2026", False)],
)
def test_field_rules(kind, rules, value, broken):
    assert fields.broken(kind, rules, value) is broken


def test_a_client_system_sends_and_reads(desk):
    template = desk.template("invoice")["id"]
    system = Client()
    secret = desk.ask("post", "keys", {"name": "المنصرفات", "can_read_documents": True}, 201)["key"]
    system.credentials(HTTP_AUTHORIZATION=f"Bearer {secret}")

    def send(key, status=201):
        answer = system.post(f"/api/v1/documents?template_id={template}&external_ref=X-1", photo(),
                             content_type="application/octet-stream", headers={"Idempotency-Key": key})  # fmt: skip
        assert answer.status_code == status, answer.content
        return answer.json()

    first = send("invoice-1")
    assert send("invoice-1") == first and send("invoice-2")["batch_id"] == first["batch_id"]
    jobs.run_all()
    assert system.ask("get", f"documents/{first['id']}") == {"id": first["id"], "status": "needs_review"}
    document = desk.see(first["id"])
    checked = seen(document, supplier="مكتبة النيل")
    done = op("document.review", document["id"], fields_seen=checked, decision="approved", note="كما هي")
    assert desk.push(done)[0]["status"] == "applied"
    assert system.ask("get", f"documents/{first['id']}")["record"]["external_ref"] == "X-1"
    assert len(system.ask("get", "records")["records"]) == 1
    for path in ("batches", f"batches/{first['batch_id']}"):
        system.ask("get", path, status=403)


def test_who_may_do_what(desk, sign_in):
    batch = desk.batch()
    document = desk.see(desk.add(batch))
    reader, clerk = sign_in("a", "rev", Role.REVIEWER), sign_in("a", "clerk", Role.ENTRY)
    assert approve(reader, document)["code"] == "permission_denied"
    reader.ask("get", f"batches/{batch}")
    reader.ask("post", f"batches/{batch}/lease", {"count": 1}, 403)
    clerk.ask("post", "templates", {"name": "x", "fields": []}, 403)
    clerk.ask("get", f"files/{document['pages'][0]['file_id']}/link")
    assert approve(clerk, document)["status"] == "applied"


@pytest.mark.django_db(transaction=True)
def test_two_reviewers_asking_at_the_same_moment(desk, sign_in):
    batch = desk.batch()
    for _ in range(4):
        desk.add(batch)
    clients = [desk, sign_in("a", "omar", Role.ENTRY), sign_in("a", "mona", Role.ENTRY)]
    got, barrier = [], threading.Barrier(3)

    def ask(client):
        barrier.wait()
        try:
            got.append([d["id"] for d in client.ask("post", f"batches/{batch}/lease", {"count": 2})["documents"]])
        finally:
            connections.close_all()

    threads = [threading.Thread(target=ask, args=(c,)) for c in clients]
    [t.start() for t in threads]
    [t.join() for t in threads]
    everything = [d for part in got for d in part]
    assert len(got) == 3 and len(everything) == len(set(everything)) == 4


def test_nothing_is_read_twice_after_a_crash(desk, engines):
    """A worker that died after saving leaves nothing behind to repeat."""
    batch = desk.batch()
    document = desk.add(batch)
    with tenant_context(desk.tenant.id):
        processing.read(document)
    assert engines[0].calls == 1 and FieldValue.unscoped.count() == 5 and Page.unscoped.count() == 1


# ------------------------------------------------------------ found in the review


def exhaust():
    """Every try of every job, without the waits."""
    for _ in range(6):
        jobs.run_all()
        Job.unscoped.filter(status="waiting").update(run_at=timezone.now())


def test_a_client_system_hears_of_an_approval(desk):
    desk.ask("post", "webhooks", {"url": "https://erp.example.com/in", "events": ["record.approved"]}, 201)
    document = desk.see(desk.add(desk.batch()))
    assert approve(desk, document)["status"] == "applied"
    assert WebhookDelivery.unscoped.get().data["values"]["name"]


def test_without_the_engine_a_person_still_has_the_picture(desk, engines):
    def down(n):
        raise ConnectionError

    engines[0].say = down
    document = desk.add(desk.batch())
    exhaust()
    seen_now = desk.see(document)
    assert seen_now["status"] == "needs_review" and seen_now["pages"][0]["file_id"]
    assert FileObject.unscoped.count() == 2  # the picture as sent and as prepared, however many tries


def test_a_page_read_once_is_not_read_again(desk, engines):
    ok, batch = engines[0].say, desk.batch()
    engines[0].say = lambda n: ok(n) if n != 2 else 1 / 0
    document = desk.add(batch, photo(1), photo(2), photo(3))
    exhaust()
    assert engines[0].calls == 4 and desk.see(document)["status"] == "needs_review"
    assert not any(p["problem"] for p in desk.see(document)["pages"])


def test_a_second_worker_does_not_repeat_the_first(desk, engines):
    ok = engines[0].say

    def slow(n):
        if n == 1:  # the hold ends while the first page is being read
            Job.unscoped.filter(status="running").update(locked_until=timezone.now() - timedelta(seconds=1))
            jobs.run_all(1)
        return ok(n)

    engines[0].say = slow
    document = desk.see(desk.add(desk.batch(), photo(1), photo(2)))
    assert document["record"]["fields"][0]["value"] and engines[0].calls == 3
    assert Job.unscoped.get(kind="document.read").status == "done"


def test_a_control_character_does_not_break_the_files(desk):
    batch = desk.batch()
    assert approve(desk, desk.see(desk.add(batch)), name="طالب\x02 واحد")["status"] == "applied"
    sheet = openpyxl.load_workbook(io.BytesIO(desk.ask("get", f"batches/{batch}/export?as_file=xlsx"))).active
    assert sheet["B2"].value == "طالب واحد"


def test_a_label_is_never_a_formula(desk):
    fields = [{"key": "a", "label": "=1+1", "words": ["الاسم"], "type": "text", "rules": {}}]
    template = desk.ask("post", "templates", {"name": "x", "fields": fields}, 201)["id"]
    batch = desk.ask("post", "batches", {"name": "x", "template_id": template}, 201)["id"]
    approve(desk, desk.see(desk.add(batch)))
    sheet = openpyxl.load_workbook(io.BytesIO(desk.ask("get", f"batches/{batch}/export?as_file=xlsx"))).active
    assert (sheet["B1"].data_type, sheet["B1"].value) == ("s", "'=1+1")


def test_a_broken_invariant_stops_approving(desk):
    document = desk.see(desk.add(desk.batch()))
    record({"I9": 1})
    assert approve(desk, document)["code"] == "halted"
    record({"I9": 0})
    assert approve(desk, document)["status"] == "applied"


def test_work_survives_a_new_sign_in_and_a_lost_phone_holds_nothing(desk, sign_in):
    batch, phone = desk.batch(), uuid.uuid7()
    one, two = desk.add(batch), desk.add(batch, photo(9))
    omar = sign_in("a", "omar", Role.ENTRY, client_id=phone)
    omar.ask("post", f"batches/{batch}/lease", {"count": 2})
    first, second = desk.see(one), desk.see(two)
    desk.ask("post", f"devices/{omar.device_id}/revoke")
    desk.ask("post", f"documents/{two}/open")  # free at once for someone else
    again = sign_in("a", "omar", Role.ENTRY, client_id=phone)
    assert approve(again, first, name="تصحيح ميداني")["status"] == "applied"
    assert approve(again, second)["status"] == "applied"  # late, and nothing changed meanwhile


def test_the_same_key_for_another_template_is_refused(desk):
    first, second = desk.template("invoice")["id"], desk.template("certificate")["id"]
    system = Client()
    system.credentials(HTTP_AUTHORIZATION="Bearer " + desk.ask("post", "keys", {"name": "k"}, 201)["key"])

    def send(template):
        key, kind = {"Idempotency-Key": "same-key-1"}, "application/octet-stream"
        path = f"/api/v1/documents?template_id={template}"
        return system.post(path, photo(), headers=key, content_type=kind).status_code

    assert [send(first), send(first), send(second)] == [201, 201, 409]


def test_a_slow_document_gives_way_between_its_pages(desk, engines, monkeypatch):
    monkeypatch.setattr(processing, "TURN", -1)  # as if each page took long
    document = desk.see(desk.add(desk.batch(), photo(1), photo(2), photo(3)))
    assert document["status"] == "needs_review" and len(document["pages"]) == 3
    assert engines[0].calls == 3  # one job for each page, and no page twice


def test_who_is_waiting_goes_first(monkeypatch, settings, work):
    from core import jobs, tasks

    settings.CELERY_BROKER_URL, sent = "redis://nowhere", {}
    monkeypatch.setattr(tasks.run_job, "apply_async", lambda args, **how: sent.update({args[0]: how["priority"]}))
    for kind in ("document.read", "receipt.read"):
        jobs.announce(jobs.Job(id=kind, kind=kind))
    assert sent["receipt.read"] < sent["document.read"]


@pytest.mark.parametrize(
    ("pixels", "size", "expected"),
    [
        (2_400_000, (1080, 1500), (1315, 1826)),  # the card's rule: a page is made this size
        (2_400_000, (1080, 5000), (1080, 5000)),  # and a long picture is left alone
        (1_000_000, (1080, 1500), (849, 1179)),
        (1_000_000, (600, 800), (600, 800)),  # never enlarged
        (1_000_000, (1080, 5000), (640, 2963)),  # small letters stay readable
    ],
)
def test_the_size_a_page_is_read_at(pixels, size, expected):
    from reading.engine import sized

    assert sized(Image.new("RGB", size), pixels).size == expected


def test_the_engine_has_room_for_the_largest_page():
    """deploy/compose.yml reserves no more than the pages need, so what the app sends may not outgrow it."""
    import math
    import re

    from reading.engine import MAX_TOKENS, sized
    from reading.images import LONGEST

    deploy = Path(__file__).resolve().parents[2] / "deploy"
    command = (deploy / "compose.yml").read_text()
    picture, whole = (int(re.search(rf'{flag}, "(\d+)"', command)[1]) for flag in ("--image-max-tokens", " -c"))
    pixels = int(re.search(r"ARCHIVAH_OCR_PIXELS=(\d+)", (deploy / "release.sh").read_text())[1])
    shapes = [(side, LONGEST) for side in range(100, LONGEST + 1, 20)]
    sent = [sized(Image.new("L", shape), pixels).size for shape in shapes]
    largest = max(math.ceil(w / 32) * math.ceil(h / 32) for w, h in sent)  # one token is 32 pixels each way
    assert largest <= picture and picture + 150 + MAX_TOKENS <= whole  # 150: the instruction, and to spare
