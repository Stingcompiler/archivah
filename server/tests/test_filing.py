"""Papers sent unsorted: each gets its type, and those of one person come together. Doubt waits for a person."""

from urllib.parse import quote

import pytest

from core.invariants import run
from core.models import AuditEntry, Role, SyncConflict
from core.tenancy import tenant_context
from documents import filing
from documents.models import ExtractionTemplate, FieldValue, Identifier, Subject

from .conftest import Client, op
from .test_documents import approve, desk, engines, photo, seen  # noqa: F401  (fixtures)
from .test_payments import CREDITS  # noqa: F401

FORM = "استمارة تسجيل\nالاسم: {name}\nالرقم الوطني: {national}\nرقم الهاتف: {phone}\nالبرنامج: المحاسبة"
CERTIFICATE = "شهادة\nالاسم: {name}\nالبرنامج: المحاسبة\nسنة التخرج: ٢٠٢٥\nرقم الشهادة: C-1"
GRADES = "كشف درجات\nاسم الطالب: {name}\nالرقم الجامعي: {student}\nالمعدل: 81\nالبرنامج: المحاسبة"
AMAL = {"name": "أمل حسن الطيب", "national": "11900423311", "phone": "0912345678"}


@pytest.fixture
def send(desk, engines):  # noqa: F811
    """Sends one paper to the inbox, with what is written on it. Returns the document."""

    def make(text, ok=True, **changes):
        engines[0].say = lambda n: text
        document = desk.see(desk.add(desk.ask("post", "inbox")["id"]))
        if ok:
            note = changes.pop("note", "")
            checked = seen(document, **changes)
            done = op("document.review", document["id"], fields_seen=checked, decision="approved", note=note)
            answer = desk.push(done)[0]
            assert answer["status"] == "applied", answer
            document = desk.see(document["id"])
        return document

    return make


def file_of(desk, document):  # noqa: F811
    return desk.ask("get", f"documents/{document['id']}")["filing"]


def values(document):
    return {f["key"]: f["value"] for f in document["record"]["fields"]}


# --------------------------------------------------------------------- types


def test_a_paper_gets_its_type_and_the_organisation_its_copy(desk, send):  # noqa: F811
    assert desk.ask("get", "templates")["templates"] == []
    first = send(FORM.format(**AMAL), ok=False)
    assert first["template"]["name"] == "استمارة تسجيل" and values(first)["national_id"] == "11900423311"
    assert send(CERTIFICATE.format(name="أمل"), ok=False)["template"]["name"] == "شهادة"
    assert send(GRADES.format(name="أمل", student="7001"), ok=False)["template"]["name"] == "كشف درجات"
    receipt = send("تم التحويل بنجاح\nرقم العملية: 90010012345\nالمبلغ: 77,000.50 SDG\nالتاريخ: 20/12/2026", ok=False)
    assert receipt["template"]["name"] == "إشعار تحويل" and values(receipt)["amount"] == "77000.5"
    send(FORM.format(**AMAL), ok=False)  # the copy is made once
    answer = desk.ask("get", "templates")
    assert len(answer["templates"]) == 4
    assert {r["key"] for r in answer["ready"] if r["used"]} == {"registration", "certificate", "grades", "receipt"}


def test_a_letter_has_no_type_and_a_person_gives_one(desk, send):  # noqa: F811
    letter = send("السيد العميد\nأرجو التكرم بالموافقة على سفري غداً", ok=False)
    assert letter["template"] is None and values(letter) == {
        "page-1": "السيد العميد\nأرجو التكرم بالموافقة على سفري غداً"
    }
    path = f"documents/{letter['id']}/type"
    form = desk.ask("post", path, {"type": "ready:registration"})["document"]
    assert form["template"]["name"] == "استمارة تسجيل" and values(form)["name"] == ""
    # What a person typed stays where the next type has the same field, and nothing read is lost.
    change = {"name": seen(form, name="هبة علي عمر")["name"]}
    desk.push(op("document.review", form["id"], fields_seen=change))
    grades = desk.ask("post", path, {"type": "ready:grades"})["document"]
    assert values(grades)["name"] == "هبة علي عمر" and "national_id" not in values(grades)
    with tenant_context(desk.tenant.id):
        kept = AuditEntry.objects.filter(action="record.retyped").order_by("at").first().data["before"]
    assert kept["page-1"][0].startswith("السيد العميد")
    desk.ask("post", path, {"type": "ready:nothing"}, 404)
    desk.ask("post", path, {"type": "text"})
    assert not any(run().values())


def test_a_closed_type_is_not_brought_back(desk, send):  # noqa: F811
    first = send(FORM.format(**AMAL), ok=False)
    desk.ask("post", f"templates/{first['template']['id']}/close")
    assert send(FORM.format(**AMAL), ok=False)["template"] is None


def test_the_type_changes_only_while_it_may(desk, send, sign_in):  # noqa: F811
    paper = send(FORM.format(**AMAL), ok=False)
    path = f"documents/{paper['id']}/type"
    other = sign_in("a", "omar", Role.ENTRY)
    other.ask("post", f"documents/{paper['id']}/open")
    assert desk.ask("post", path, {"type": "text"}, 409)["code"] == "leased"
    other.ask("post", f"batches/{paper['batch_id']}/release")
    assert approve(desk, paper)["status"] == "applied"
    assert desk.ask("post", path, {"type": "text"}, 409)["code"] == "record_closed"
    plain = desk.add(desk.batch())
    assert desk.ask("post", f"documents/{plain}/type", {"type": "text"}, 409)["code"] == "type_fixed"
    sign_in("a", "huda", Role.REVIEWER).ask("post", path, {"type": "text"}, 403)


def test_a_waiting_choice_about_a_field_that_is_gone(desk, send, sign_in):  # noqa: F811
    paper = send(FORM.format(**AMAL), ok=False)
    late = seen(paper, name="قيمتي")["name"]
    desk.push(op("document.review", paper["id"], fields_seen={"name": seen(paper, name="أولى")["name"]}))
    assert desk.push(op("document.review", paper["id"], fields_seen={"name": late}))[0]["status"] == "conflict"
    desk.ask("post", f"documents/{paper['id']}/type", {"type": "text"})
    with tenant_context(desk.tenant.id):
        assert SyncConflict.objects.get().status == SyncConflict.Status.SUPERSEDED


def test_an_empty_record_is_not_approved(desk, send, engines):  # noqa: F811
    engines.clear()
    paper = desk.see(desk.add(desk.ask("post", "inbox")["id"]))
    refused = approve(desk, paper)
    assert (refused["status"], refused["code"]) == ("rejected", "empty_record")
    form = desk.ask("post", f"documents/{paper['id']}/type", {"type": "ready:registration"})["document"]
    empty = op("document.review", form["id"], fields_seen=seen(form), decision="approved", note="لا شيء فيه")
    assert desk.push(empty)[0]["code"] == "empty_record"
    assert approve(desk, form, name="أمل حسن الطيب")["status"] == "applied"


# --------------------------------------------------------------------- files


def test_the_same_number_brings_papers_together(desk, send):  # noqa: F811
    first = file_of(desk, send(FORM.format(**AMAL)))
    assert first["state"] == "filed" and first["subject"]["name"] == "أمل حسن الطيب"
    # The fourth name was not written on the first paper, and the digits are Arabic on the second.
    again = send(FORM.format(name="أمل حسن الطّيب إبراهيم", national="١١٩٠٠٤٢٣٣١١", phone="0900000001"))
    assert file_of(desk, again)["subject"] == first["subject"]
    listed = desk.ask("get", "subjects")
    assert [(s["name"], s["documents"]) for s in listed["subjects"]] == [("أمل حسن الطيب", 2)]
    assert (listed["waiting"], listed["to_review"]) == (0, 0)
    one = desk.ask("get", f"subjects/{first['subject']['id']}")
    assert len(one["records"]) == 2 and one["numbers"][0] == {"label": "الرقم الوطني", "value": "11900423311"}
    for q in ("امل حسن", "١١٩٠٠٤٢٣٣١١", "+249912345678", "11900423311 الطيب"):
        assert len(desk.ask("get", f"subjects?q={q.replace('+', '%2B')}")["subjects"]) == 1, q
    assert desk.ask("get", "subjects?q=هبة")["subjects"] == []


def test_a_name_alone_is_only_a_suggestion(desk, send):  # noqa: F811
    form = file_of(desk, send(FORM.format(**AMAL)))
    paper = send(CERTIFICATE.format(name="امل حسن الطيب"))
    waits = file_of(desk, paper)
    assert waits["state"] == "waiting" and waits["found"] == [form["subject"] | {"by": "الاسم"}]
    row = desk.ask("get", "waiting")["records"][0]
    assert row["document_id"] == paper["id"] and row["found"] == waits["found"]
    done = desk.ask("post", f"documents/{paper['id']}/file", {"subject_id": form["subject"]["id"]})
    assert done["subject"] == form["subject"] and desk.ask("get", "waiting")["records"] == []
    # Another of the same name, and the person says it is someone else.
    second = send(CERTIFICATE.format(name="أمل حسن الطيب"))
    assert file_of(desk, second)["state"] == "waiting"
    made = desk.ask("post", f"documents/{second['id']}/file", {"name": "أمل حسن الطيب"})["subject"]
    assert made["id"] != form["subject"]["id"]
    assert len(file_of(desk, send(CERTIFICATE.format(name="أمل حسن الطيب")))["found"]) == 2


def test_someone_new_gets_a_file(desk, send):  # noqa: F811
    send(FORM.format(**AMAL))
    assert file_of(desk, send(CERTIFICATE.format(name="هبة علي عمر")))["subject"]["name"] == "هبة علي عمر"
    # The same name with another national number is another person.
    other = file_of(desk, send(FORM.format(name=AMAL["name"], national="22000000000", phone="0911111111")))
    assert other["state"] == "filed"
    assert [s["documents"] for s in desk.ask("get", "subjects")["subjects"]] == [1, 1, 1]


@pytest.mark.parametrize(
    "paper, by",
    [
        ({"name": "سارة حسن الطيب", "national": "22000000000"}, "رقم الهاتف"),  # a sister with the same phone
        ({"name": "كمال آدم إدريس", "phone": "0911111111"}, "الرقم الوطني"),  # one of the two is mistyped
        ({"name": ""}, None),  # the national number is enough by itself
    ],
)
def test_numbers_that_do_not_agree_wait(desk, send, paper, by):  # noqa: F811
    first = file_of(desk, send(FORM.format(**AMAL)))
    text = FORM.format(**AMAL | paper)
    document = send(text, ok=False)
    checked = seen(document, **({"name": ""} if by is None else {}))  # a person sees that no name is written
    done = op("document.review", document["id"], fields_seen=checked, decision="approved", note="كما هي")
    assert desk.push(done)[0]["status"] == "applied"
    second = file_of(desk, document)
    if by is None:
        assert second["subject"] == first["subject"]
    else:
        assert second["state"] == "waiting" and second["found"][0]["by"] == by


def test_the_same_phone_and_name(desk, send):  # noqa: F811
    first = file_of(desk, send(FORM.format(**AMAL)))
    text = FORM.format(name="أمل حسن الطيب", national="", phone="+249912345678")
    second = send(text, national_id="", phone="+249912345678", note="الرقم بمفتاح الدولة")
    assert file_of(desk, second)["subject"] == first["subject"]


def test_moving_a_paper_moves_what_it_proves(desk, send):  # noqa: F811
    paper = send(FORM.format(**AMAL))
    wrong = file_of(desk, paper)["subject"]
    right = desk.ask("post", f"documents/{paper['id']}/file", {"name": "أمل حسن الطيب"})["subject"]
    assert [s["id"] for s in desk.ask("get", "subjects")["subjects"]] == [right["id"]]  # an empty file is not shown
    assert file_of(desk, send(FORM.format(**AMAL)))["subject"] == right
    assert desk.ask("post", f"subjects/{right['id']}", {"name": "أمل الطيب"})["name"] == "أمل الطيب"
    desk.ask("post", f"subjects/{right['id']}", {"name": " . "}, 400)
    desk.ask("post", f"documents/{paper['id']}/file", {}, 400)
    assert desk.ask("post", f"documents/{paper['id']}/file", {"none": True})["state"] == "none"
    with tenant_context(desk.tenant.id):
        moves = AuditEntry.objects.filter(action="document.filed", entity_id=paper["id"]).order_by("at")
        assert [m.data["subject"] for m in moves] == [wrong["id"], right["id"], ""]
    assert not any(run().values())


def test_only_approved_papers_are_filed(desk, send, sign_in):  # noqa: F811
    paper = send(FORM.format(**AMAL), ok=False)
    assert file_of(desk, paper) is None and desk.ask("get", "subjects")["to_review"] == 1
    desk.ask("post", f"documents/{paper['id']}/file", {"name": "أمل"}, 404)
    approve(desk, paper)
    looker = sign_in("a", "huda", Role.REVIEWER)
    looker.ask("post", f"documents/{paper['id']}/file", {"none": True}, 403)
    assert len(looker.ask("get", "subjects")["subjects"]) == 1


def test_a_type_the_organisation_made_itself(desk, send, engines):  # noqa: F811
    fields = [{"key": "field_1", "label": "اسم الطالب", "type": "text", "words": ["اسم الطالب"]},
              {"key": "field_2", "label": "رقم القيد", "type": "text", "words": ["رقم القيد"]}]  # fmt: skip
    made = desk.ask("post", "templates", {"name": "بطاقة طالب", "fields": fields}, 201)
    first = file_of(desk, send(GRADES.format(name="أمل حسن الطيب", student="7001")))
    card = send("بطاقة طالب\nاسم الطالب: أمل حسن الطيب\nرقم القيد: 7001")
    assert card["template"]["id"] == made["id"] and file_of(desk, card)["subject"] == first["subject"]


def test_an_invoice_is_about_no_person(desk, send):  # noqa: F811
    table = "|الصنف|الكمية|السعر|الإجمالي|\n|دفاتر|2|5|10|"
    text = f"فاتورة\nالمورد: مكتبة النيل\nالتاريخ: 01/12/2026\n{table}\nالمجموع: 10"
    paper = send(text)
    assert paper["template"]["name"] == "فاتورة" and file_of(desk, paper)["state"] == "none"
    assert desk.ask("get", "waiting")["records"] == []


def test_one_organisation_never_meets_the_other(desk, send, sign_in):  # noqa: F811
    first = file_of(desk, send(FORM.format(**AMAL)))
    b = sign_in("b", "omar")
    batch = b.ask("post", "inbox")["id"]
    b.push(op("document.create", batch_id=batch, captures=[b.upload(photo(), "document")[1]]))
    from core import jobs

    jobs.run_all()
    paper = b.ask("get", f"batches/{batch}")["documents"][0]
    assert approve(b, paper)["status"] == "applied"
    theirs = b.ask("get", f"documents/{paper['id']}")["filing"]
    assert theirs["state"] == "filed" and theirs["subject"]["id"] != first["subject"]["id"]
    b.ask("post", f"documents/{paper['id']}/file", {"subject_id": first["subject"]["id"]}, 404)
    with tenant_context(desk.tenant.id):
        assert Subject.objects.count() == 1 and Identifier.objects.count() == 2


# ------------------------------------------------------------------ payments


def test_a_receipt_finds_its_payment_and_a_person_theirs(desk, send, sign_in):  # noqa: F811
    desk.ask("post", "accounts", {"bank": "بنك", "number": "777001"}, 201)
    desk.ask("post", "payers", {"payers": [{"external_id": "7001", "name": "أمل حسن الطيب"}]}, 201)
    sent = op("claim.create", payer_id="7001", payer_name="أمل حسن الطيب", reference="90010012345",
              amount=7700050, paid_on="2026-12-20")  # fmt: skip
    assert desk.push(sent)[0]["status"] == "applied"
    receipt = "إشعار تحويل\nرقم العملية: {}\nالمبلغ: 77,000.50\nالتاريخ: 20/12/2026"
    found = file_of(desk, send(receipt.format("90010012345")))
    assert found["state"] == "none" and found["payment"]["reference"] == "90010012345"
    assert file_of(desk, send(receipt.format("90010099999")))["payment"] == {}
    subject = file_of(desk, send(GRADES.format(name="أمل حسن الطيب", student="7001")))["subject"]
    assert len(desk.ask("get", f"subjects/{subject['id']}")["payments"]) == 1
    # Who may not see everyone's payments does not meet them here.
    entry = sign_in("a", "omar", Role.ENTRY)
    assert "payments" not in entry.ask("get", f"subjects/{subject['id']}")


# --------------------------------------------------------------------- rules


@pytest.mark.parametrize(
    "a, b, same",
    [
        ("أحمد عبد الله عمر", "احمد عبدالله عمر", True),
        ("فاطمة على حسن", "فاطمه علي حسن", True),
        ("أحمد عثمان", "أحمد عثمان علي", True),
        ("أحمد", "أحمد عثمان", False),  # one name says too little
        ("أحمد عثمان علي", "أحمد عثمان عمر", False),
        ("", "", False),
    ],
)
def test_names(a, b, same):
    assert filing.same_name(filing.name_key(a), filing.name_key(b)) is same


def test_a_mixed_batch_in_one_sheet(desk, send):  # noqa: F811
    import io

    import openpyxl

    paper = send(FORM.format(**AMAL))
    send(CERTIFICATE.format(name="هبة علي عمر"))
    content = desk.ask("get", f"batches/{paper['batch_id']}/export")
    rows = list(openpyxl.load_workbook(io.BytesIO(content)).active.values)
    assert rows[0][:3] == ("رقم المستند", "النوع", "الاسم")
    assert [r[1:3] for r in rows[1:]] == [("استمارة تسجيل", "أمل حسن الطيب"), ("شهادة", "هبة علي عمر")]


def test_every_document_has_the_type_of_its_batch(desk):  # noqa: F811
    batch = desk.batch()
    paper = desk.see(desk.add(batch))
    with tenant_context(desk.tenant.id):
        assert paper["template"]["id"] == str(ExtractionTemplate.objects.get().id)
        assert FieldValue.objects.count() == 5


@pytest.mark.parametrize("text, value", [("77,000.50 SDG", "77000.5"), ("١٢٠٠ ج.س", "1200"), ("500 جنيه سوداني", "500"),
                                         ("5 صناديق", "5 صناديق"), ("0912345678", "0912345678")])  # fmt: skip
def test_an_amount_without_its_currency(text, value):
    from documents import fields

    assert fields.normal("number", text) == value


def test_a_page_written_as_one_line(desk, send):  # noqa: F811
    """As the real engine wrote made-up pictures on a server."""
    form = send(
        "استمارة تسجيل معهد النيل للتدريب الاسم: ليلى عمر الأمين الطيب الرقم الوطني: 11900423311 "
        "تاريخ الميلاد: 04/03/2004 الهاتف: 0912345678 العنوان: الخرطوم بحري، شارع النيل البرنامج: المحاسبة "
        "تاريخ التسجيل: 20/12/2026",
        ok=False,
    )
    assert form["template"]["name"] == "استمارة تسجيل"
    assert values(form) == {
        "name": "ليلى عمر الأمين الطيب", "national_id": "11900423311", "birth_date": "2004-03-04",
        "phone": "0912345678", "program": "المحاسبة", "address": "الخرطوم بحري، شارع النيل",
    }  # fmt: skip
    for text in (
        "Transfer receipt Transaction ID 3219792760 Amount 689,137.00 Date 16-Feb-2026 From Payer 01 Status Completed",
        "إشعار تحويل رقم العملية ٣٢١٩٧٩٢٧٦٠ المبلغ ٦٨٩٬١٣٧٫٠٠ التاريخ ١٦/٠٢/٢٠٢٦ من دافع 10 الحالة ناجحة",
        "إشعار تحويل رقم العملية 3219792760 المبلغ 689,137.00 التاريخ 16 فبراير 2026 من دافع 11 الحالة ناجحة",
    ):
        receipt = send(text, ok=False)
        assert receipt["template"] and receipt["template"]["name"] == "إشعار تحويل", text
        found = values(receipt)
        assert (found["reference"], found["amount"], found["date"]) == ("3219792760", "689137", "2026-02-16"), text


def test_a_type_named_far_down_the_page_is_not_its_title(desk, send):  # noqa: F811
    letter = "السيد عميد شؤون الطلاب، تحية طيبة وبعد، " * 4 + "أرجو منحي شهادة. الاسم: هبة علي عمر"
    assert send(letter, ok=False)["template"] is None


# As the real engine wrote eight ordinary made-up papers, photographed on a desk. Each on one line, the harder case.
PAPERS = {
    "كشف درجات": (
        "كلية الواحة للعلوم كشف درجات اسم الطالب سلمى عثمان إدريس البشير الرقم الجامعي 2025-0412 الرقم الوطني "
        "12004518873 التخصص تقنية المعلومات العام الدراسي 2025/2026 المقرر الدرجة التقدير برمجة 1 88 ممتاز رياضيات 74 "
        "جيد جداً المعدل: 80.5 التقدير العام: جيد جداً التوقيع: السجل ختم",
        {"name": "سلمى عثمان إدريس البشير", "student_id": "2025-0412", "program": "تقنية المعلومات",
         "year": "2025/2026", "average": "80.5", "result": "جيد جداً"},
    ),
    "شهادة": (
        "معهد الأفق للتدريب المهني شهادة إتمام يشهد المعهد بأن المتدرب سلمى عثمان إدريس البشير قد أكملت بنجاح برنامج "
        "إدارة قواعد البيانات بتقدير: ممتاز سنة التخرج: 2025 رقم الشهادة: 117 التوقيع: معهد الأفق ختم",
        {"name": "سلمى عثمان إدريس البشير", "program": "إدارة قواعد البيانات", "year": "2025", "grade": "ممتاز",
         "serial": "117"},
    ),
    "ملف موظف": (
        "شركة المدار للخدمات بيانات موظف الاسم طارق محجوب عبد الله الرقم الوظيفي 1187 المسمى الوظيفي محاسب أول الإدارة "
        "المالية تاريخ التعيين 01/03/2019 الهاتف 0912207764 المؤهل بكالوريوس محاسبة الراتب الأساسي 185,000",
        {"name": "طارق محجوب عبد الله", "employee_id": "1187", "job": "محاسب أول", "department": "المالية",
         "start_date": "2019-03-01", "phone": "0912207764"},
    ),
    "إشعار تحويل": (
        "تمت العملية بنجاح 125,000.00 جنيه رقم العملية 20260713358 التاريخ والوقت 13/01/2026 10:42 ص من حساب سلمى "
        "عثمان إدريس إلى حساب كلية الواحة للعلوم رقم الحساب 0045-7781-02 المبلغ 125,000.00 جنيه التعليق رسوم الفصل",
        {"reference": "20260713358", "amount": "125000", "date": "2026-01-13", "payer": "سلمى عثمان إدريس"},
    ),
}  # fmt: skip


@pytest.mark.parametrize("kind", PAPERS)
def test_ordinary_papers(desk, send, kind):  # noqa: F811
    text, expected = PAPERS[kind]
    document = send(text, ok=False)
    assert document["template"] and document["template"]["name"] == kind
    assert values(document) == expected
    assert not [f["flag"] for f in document["record"]["fields"] if f["flag"]]


def test_a_certificate_with_the_name_on_its_own_line(desk, send):  # noqa: F811
    text = "شهادة إتمام\nيشهد المعهد بأن المتدرب\nسلمى عثمان إدريس\nقد أكملت بنجاح برنامج المحاسبة\nسنة التخرج: 2025"
    found = values(send(text, ok=False))
    assert (found["name"], found["program"]) == ("سلمى عثمان إدريس", "المحاسبة")


def test_a_number_that_continues_is_not_cut_short(desk, send):  # noqa: F811
    form = send("استمارة تسجيل\nالاسم: هبة علي\nالرقم الوطني: 119-004 (غير واضح)\nالهاتف: 0912 345 678 منزل", ok=False)
    flags = {f["key"]: (f["value"], bool(f["flag"])) for f in form["record"]["fields"]}
    assert flags["national_id"] == ("119-004 (غير واضح)", True)  # a person decides; "119" would be a wrong number
    assert flags["phone"][1] is False and flags["phone"][0].replace(" ", "") == "0912345678"


def test_the_engine_s_markdown_becomes_plain_lines(desk, send):  # noqa: F811
    from reading.engine import tidy

    raw = (
        "**مؤسسة الركن**\n\n# فاتورة مبيعات\nفاتورة رقم: 3308 **التاريخ:** 22/11/2025\n<table>\n<thead>\n"
        "<tr><th>الصنف</th><th>الكمية</th><th>السعر</th><th>الإجمالي</th></tr>\n</thead>\n"
        "<tr><td>ورق A4</td><td>20</td><td>9,500</td><td>190,000</td></tr>\n"
        "<tr><td>حبر</td><td>4</td><td>42,000</td><td>168,000</td></tr>\n"
        '<tr><td colspan="3">الإجمالي</td><td>358,000</td></tr></table>\n![ختم](x.png)\nأ &lt; ب'
    )
    text = tidy(raw)
    assert text.split("\n") == [
        "مؤسسة الركن", "فاتورة مبيعات", "فاتورة رقم: 3308 التاريخ: 22/11/2025", "الصنف | الكمية | السعر | الإجمالي",
        "ورق A4 | 20 | 9,500 | 190,000", "حبر | 4 | 42,000 | 168,000", "الإجمالي | 358,000", "أ < ب",
    ]  # fmt: skip
    assert tidy("التوقيع:\n<img>image here</img>\nختم") == "التوقيع:\nختم"
    assert tidy("| أ | ب |\n|---|---|\n| 1 | 2 |") == "أ | ب\n1 | 2"
    invoice = values(send(text, ok=False))
    assert invoice["total"] == "358000" and invoice["date"] == "2025-11-22" and invoice["items"].count("name") == 2


def test_an_unedited_copy_learns_new_words_and_an_edited_one_does_not():
    from documents.models import ExtractionTemplate, TemplateField
    from documents.ready import with_new_words

    def words(version):
        copy = ExtractionTemplate(ready="certificate", version=version)
        return with_new_words(copy, [TemplateField(key="grade", label="التقدير", words=["التقدير"])])[0].words

    assert "بتقدير" in words(1)
    assert words(2) == ["التقدير"]


def test_a_photographed_number_of_letters_and_digits_is_marked(desk, send):  # noqa: F811
    from documents import processing
    from documents.models import ExtractionTemplate, Page

    text = "شهادة\nالاسم: هبة علي\nالبرنامج: المحاسبة\nسنة التخرج: 2025\nرقم الشهادة: 117-2025-AF"

    def flags(document):
        return {f["key"]: f["flag"] for f in document["record"]["fields"] if f["flag"] and f["flag"] != "not_read"}

    first = send(text, ok=False)
    assert flags(first) == {"serial": "mixed"}
    # Seen by a person: corrected, or approved as it is.
    desk.push(op("document.review", first["id"], fields_seen={"serial": seen(first, serial="AF-2025-117")["serial"]}))
    assert flags(desk.see(first["id"])) == {}
    assert flags(send(text)) == {}
    # The text a PDF holds is exact, so nothing there is doubted.
    with tenant_context(desk.tenant.id):
        kind = ExtractionTemplate.objects.get(id=first["template"]["id"])
        for engine, flag in (("pdf-text", ""), ("test", "mixed")):
            fields = processing.values_of(kind, [Page(text=text, engine=engine)])[1]
            assert [f.flag for f in fields if f.key == "serial"] == [flag]
    # It stays marked when the type is chosen again.
    third = send(text, ok=False)
    desk.ask("post", f"documents/{third['id']}/type", {"type": "text"})
    again = desk.ask("post", f"documents/{third['id']}/type", {"type": first["template"]["id"]})["document"]
    assert flags(again) == {"serial": "mixed"}


def test_what_counts_as_a_number_of_letters_and_digits():
    from documents.fields import mixed_number

    marked = ["AF-2025-117", "117-2025-AF", "C-77", "FT26013ABC", "AF 2025 117", "أ/117/2025", "٧٧-C"]
    plain = [
        "2025-0412",
        "0912345678",
        "2025/2026",
        "مربع 6",
        "برمجة 1",
        "سلمى عثمان",
        "أم درمان، مربع 6",
        "",
        "Block 6",
    ]
    assert [v for v in marked if not mixed_number("text", v)] == [] and [
        v for v in plain if mixed_number("text", v)
    ] == []
    assert not mixed_number("date", "5-Oct-2025") and not mixed_number("items", "A4")


# ------------------------------------------------------------------- letters

# As the real engine wrote made-up letters, photographed on a desk.
LETTERS = {
    "to whom it may concern": (
        "كلية الواحة للعلوم\nمكتب المسجل\nالرقم: ك و/م/214\nالتاريخ: 5 أكتوبر 2025\nإلى من يهمه الأمر\n"
        "تشهد كلية الواحة للعلوم بأن الطالب ياسر كمال النور أحمد مقيد بالكلية في العام الدراسي 2025/2026.\n"
        "وتفضلوا بقبول فائق الاحترام والتقدير،\nالمسجل\nالتوقيع:",
        ("كلية الواحة للعلوم، مكتب المسجل", "2025-10-05", "إلى من يهمه الأمر", "ياسر كمال النور أحمد"),
        {"sender", "subject"},
    ),
    "a memo": (
        "شركة المدار للخدمات\nإدارة الموارد البشرية\nالتاريخ: 12/11/2025\nإلى: السيد مدير الإدارة المالية\n"
        "من: إدارة الموارد البشرية\nالموضوع: إجازة سنوية\nالسلام عليكم ورحمة الله وبركاته،\n"
        "نفيدكم بأنه تمت الموافقة على منح الموظف/ طارق محجوب عبد الله إجازة سنوية اعتباراً من 01/12/2025.",
        ("إدارة الموارد البشرية", "2025-11-12", "إجازة سنوية", "طارق محجوب عبد الله"),
        set(),
    ),
    "a date with no label": (
        "بسم الله الرحمن الرحيم\nمستشفى الشفاء التخصصي\nالخرطوم في: 20/08/2025م\nإفادة عمل\nتفيد إدارة المستشفى بأن "
        "السيدة/ هدى سليمان الأمين تعمل لدينا منذ 01/02/2018 وحتى تاريخه.\nوتفضلوا بقبول فائق الاحترام،",
        ("مستشفى الشفاء التخصصي", "2025-08-20", "إفادة عمل", "هدى سليمان الأمين"),
        {"sender", "date", "subject"},
    ),
    "a Hijri date beside the other": (
        "جمهورية السودان\nوزارة التعليم العالي\nالتاريخ: 19/4/1447هـ\nالموافق: 11/10/2025م\nالسيد/ مسجل كلية الواحة\n"
        "تحية طيبة وبعد،\nالموضوع: قبول الطالبة سلمى عثمان إدريس\nنفيد بقبول الطالبة/ سلمى عثمان إدريس البشير بكليتكم.",
        ("وزارة التعليم العالي", "2025-10-11", "قبول الطالبة سلمى عثمان إدريس", "سلمى عثمان إدريس البشير"),
        {"sender"},
    ),
    "a request": (
        "السيد/ عميد كلية الواحة للعلوم\nالمحترم\nالسلام عليكم ورحمة الله،\nالموضوع: طلب تأجيل امتحان\nأنا الطالب مازن "
        "الفاتح حسن، الرقم الجامعي 2023-0177، أرجو الموافقة.\nمقدم الطلب: مازن الفاتح حسن\nالتاريخ: 03/01/2026",
        ("مازن الفاتح حسن", "2026-01-03", "طلب تأجيل امتحان", "مازن الفاتح حسن"),
        set(),
    ),
    "about nobody": (
        "معهد الأفق للتدريب المهني\nالتاريخ: 2025/12/01\nتعميم رقم (7)\nإلى: جميع منسوبي المعهد\n"
        "الموضوع: مواعيد العمل\nتحية طيبة وبعد،\nنفيدكم بأن الدوام يبدأ الساعة الثامنة صباحاً.",
        ("معهد الأفق للتدريب المهني", "2025-12-01", "مواعيد العمل", ""),
        {"sender"},
    ),
}  # fmt: skip


@pytest.mark.parametrize("kind", LETTERS)
def test_official_letters(desk, send, kind):  # noqa: F811
    text, expected, guessed = LETTERS[kind]
    letter = send(text, ok=False)
    assert letter["template"] and letter["template"]["name"] == "خطاب رسمي"
    found = values(letter)
    assert tuple(found[k] for k in ("sender", "date", "subject", "name")) == expected
    flags = {f["key"]: f["flag"] for f in letter["record"]["fields"] if f["flag"]}
    assert flags == {k: "guess" for k in guessed} | ({} if expected[3] else {"name": "not_read"})


def test_a_letter_joins_the_file_of_whom_it_is_about(desk, send):  # noqa: F811
    form = send(FORM.format(**(AMAL | {"name": "ياسر كمال النور أحمد"})))
    letter = send(LETTERS["to whom it may concern"][0])
    # A name alone is a suggestion, as with any paper that has no number.
    filing = file_of(desk, letter)
    assert filing["state"] == "waiting" and str(file_of(desk, form)["subject"]["id"]) in str(filing)
    # Approving is a person's yes to what was suggested.
    assert not [f for f in letter["record"]["fields"] if f["flag"]]


def test_a_letter_is_found_by_its_whole_text(desk, send):  # noqa: F811
    letter = send(LETTERS["a memo"][0], note="-")
    send(FORM.format(**AMAL), note="-")

    def search(words, who=desk):
        return who.ask("get", f"records?q={quote(words)}")["records"]

    # In none of its four fields, over two words, and spelled as people type it.
    for words in ("اعتبارا", "منح", "الموافقه على", "اعتِباراً", "٠١/١٢/٢٠٢٥", "طارق منح"):
        assert [r["document_id"] for r in search(words)] == [letter["id"]], words
    found = search("الموافقه")[0]["found"]
    assert found["word"] == "الموافقة" and found["page"] == 1
    assert found["before"].endswith("نفيدكم بأنه تمت ") and found["after"].startswith(" على منح الموظف/ طارق")
    assert search("عتبار")[0]["found"]["word"] == "اعتباراً"  # shown as a whole word
    # A word in a field needs no explaining, and one that is nowhere finds nothing.
    assert search("اداره البشريه")[0]["found"] is None and search("اعتبارا منطاد") == []
    # Signs are only signs.
    assert search("الموظف/")[0]["found"] and search(".*") == [] == search("(") == search("[ا")

    # A client system is answered from what a person approved, and from nothing else (I8).
    system = Client()
    made = desk.ask("post", "keys", {"name": "x", "can_read_documents": True}, 201)
    system.credentials(HTTP_AUTHORIZATION=f"Bearer {made['key']}")
    assert search("اعتبارا", system) == []
    assert len(search("طارق", system)) == 1 and "found" not in search("طارق", system)[0]


def test_any_paper_is_found_by_its_text_and_not_by_what_all_have(desk, send):  # noqa: F811
    form = send(FORM.format(**AMAL) + "\nملاحظة: محولة من فرع الأبيض\nالتوقيع: سكرتارية القبول", note="-")
    send(FORM.format(**AMAL | {"name": "هند بكري", "national": "22900423311", "phone": "0923456789"}), note="-")
    plain = send("كتاب قديم عن الأبيض", ok=False)
    desk.push(op("document.review", plain["id"], fields_seen=seen(plain, **{"page-1": "كتاب عن الأبيض"}),
                 decision="approved"))  # fmt: skip

    def search(words):
        return desk.ask("get", f"records?q={quote(words)}")["records"]

    [found] = search("سكرتاريه")
    assert found["document_id"] == form["id"] and found["found"]["word"] == "سكرتارية"
    assert len(search("الابيض")) == 2 and len(search("محولة الابيض")) == 1
    # Printed on every such paper: the names of the fields, the title, and where to sign.
    for word in ("الاسم", "الوطنى", "استمارة", "التوقيع", "برنامج"):
        assert search(word) == [], word
    assert len(search("المحاسبة")) == 2 and not search("المحاسبة")[0]["found"]  # a value is a value
    assert search("قديم") == []  # a person took it out of the text


def test_the_names_of_an_organisation_s_own_fields_are_not_looked_for(desk, engines):  # noqa: F811
    fields = [{"key": "a", "label": "رقم الصهريج", "type": "text", "words": ["الصهريج", "حمولة"], "rules": {}},
              {"key": "b", "label": "السائق", "type": "text", "words": ["السائق"], "rules": {}}]  # fmt: skip
    made = desk.ask("post", "templates", {"name": "إذن خروج", "fields": fields}, 201)
    engines[0].say = lambda n: "إذن خروج\nالصهريج: 77\nالسائق: عوض\nالبوابة الشمالية حمولة كاملة"
    batch = desk.ask("post", "batches", {"name": "x", "template_id": made["id"]}, 201)["id"]
    approve(desk, desk.see(desk.add(batch)))

    def search(words):
        return len(desk.ask("get", f"records?q={quote(words)}")["records"])

    assert [search(w) for w in ("الشمالية", "عوض", "الصهريج", "حمولة", "إذن")] == [1, 1, 0, 0, 0]


def test_only_approved_letters_are_found(desk, send):  # noqa: F811
    send(LETTERS["a memo"][0], ok=False)
    assert desk.ask("get", f"records?q={quote('اعتبارا')}")["records"] == []


def test_whom_a_letter_is_about():
    from documents.letters import read

    def name(text):
        part = read(text).get("name")
        return part and (part.text, part.sure)

    assert name("السيد/ طارق محجوب عبد الله المحترم") == ("طارق محجوب عبد الله", True)
    assert name("السيد/ محمد أحمد مدير البنك") == ("محمد أحمد", True)
    assert name("السيد/ مدير بنك الواحة") is None and name("تقرر أن الموظف الذي يتأخر يُنذر") is None
    assert name("منح الموظف/ عمر صالح مبلغ ألف جنيه مكافأة") == ("عمر صالح مبلغ ألف", False)  # nothing ends the name


def test_a_letter_written_as_one_line():
    from documents.letters import read

    text = LETTERS["to whom it may concern"][0].replace("\n", " ")
    found = {k: (p.text, p.sure) for k, p in read(text).items()}
    assert found["date"] == ("5 أكتوبر 2025", True) and found["name"] == ("ياسر كمال النور أحمد", True)
    assert found["sender"] == ("كلية الواحة للعلوم مكتب المسجل", False)
    longer = read(LETTERS["a request"][0].replace("\n", " "))["subject"]
    assert longer.text.startswith("طلب تأجيل امتحان") and not longer.sure


def test_a_hijri_date_is_never_taken_for_the_year_1447():
    from documents.fields import as_date, broken, normal

    assert as_date("1447/4/19هـ الموافق 11/10/2025م").isoformat() == "2025-10-11"
    for text in ("19/4/1447", "19/4/1447هـ", "1447-04-19", "19 ربيع الآخر 1447هـ"):
        assert as_date(text) is None and broken("date", {}, normal("date", text))
    assert as_date("20/08/2025م").isoformat() == "2025-08-20" and as_date("04/03/1955").year == 1955


# ------------------------------------------------------------- who sent an invoice

ITEMS = "الصنف | الكمية | السعر | الإجمالي\nورق | 2 | 5 | 10\nالإجمالي | 10"


def test_the_name_at_the_top_of_an_invoice_is_suggested(desk, send):  # noqa: F811
    top = "مؤسسة الركن للأدوات المكتبية\nبحري، شارع المعونة\nفاتورة رقم: 3308\nالتاريخ: 22/11/2025\n"
    paper = send(f"{top}المطلوب من: كلية الواحة\n{ITEMS}", ok=False)
    [supplier] = [f for f in paper["record"]["fields"] if f["key"] == "supplier"]
    assert (supplier["value"], supplier["flag"]) == ("مؤسسة الركن للأدوات المكتبية", "guess")
    # Named by a label, it is read and not guessed.
    paper = send(f"مجمع الواحة\nفاتورة\nالمورد: مكتبة النيل\nالتاريخ: 01/12/2026\n{ITEMS}", ok=False)
    [supplier] = [f for f in paper["record"]["fields"] if f["key"] == "supplier"]
    assert (supplier["value"], supplier["flag"]) == ("مكتبة النيل", "")


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("BASHA HOME\nTEL: 0912\nفاتورة: سبع نقداً", "BASHA HOME"),
        ("هاتف: 0912345678\nمركز البيان للأجهزة" + "\nسطر" * 7 + "\nفاتورة 12", "مركز البيان للأجهزة"),
        ("بسم الله الرحمن الرحيم\n0912345678\nمحلات النور\nفاتورة مبيعات", "محلات النور"),
        ("فاتورة مبيعات\nشركة المدار\nالتاريخ: 1/2/2026", "شركة المدار"),
        ("INVOICE\nNile Trading Co\nDate: 1/2/2026", "Nile Trading Co"),
        ("فاتورة\nكلية الواحة\nالتاريخ: 1/2/2026", ""),  # may be the customer
        ("فاتورة\nالسادة/ شركة المدار\nالتاريخ: 1/2/2026", ""),  # is the customer
        ("المطلوب من شركة المدار\nفاتورة 7", ""),
        (f"{ITEMS}\nفاتورة رقم 7", ""),  # begins with the table
        ("ورق تصوير | 20 | 5 | 100\nحبر | 1 | 5 | 5", ""),  # a second page
        ("مركز البيان\nبحري\n№ 12001 فاتورة", "مركز البيان"),
        ("فاتورة\nبيان\nالمطلوب من السيد", ""),
        ("مؤسسة الركن " * 9 + "\nفاتورة", ""),  # a page written as one line
        ("", ""),
    ],
)
def test_which_name_is_the_supplier(text, name):
    from documents.invoices import supplier

    assert supplier(text) == name
