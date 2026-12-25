"""WORK_ORDER 6.10, the acceptance of unit 1, on statements invented here."""

import io
import random
import threading
import uuid
from datetime import date, timedelta

import openpyxl
import pytest
import synth
from django.db import DatabaseError, connection, connections, transaction

from core import jobs
from core.invariants import record, run
from core.models import AuditEntry, Role, TenantSettings
from core.tenancy import tenant_context
from payments import matching, reports
from payments.models import Allocation, BankTransaction, PaymentClaim, StatementImport

from .conftest import op

ROWS = synth.transactions(60, seed=11)
CREDITS = [r for r in ROWS if r["credit"]]


def pdf(tmp_path, rows, **options):
    path = tmp_path / "s.pdf"
    synth.ruled_arabic(path, rows, **options)
    return path.read_bytes()


def xlsx(rows, heads=("التاريخ", "البيان", "رقم العملية", "مدين", "دائن", "الرصيد"), before=()):
    book = openpyxl.Workbook()
    for line in before:
        book.active.append(line)
    book.active.append(heads)
    for r in rows:
        book.active.append(
            [
                r["date"],
                r["text"],
                int(r["ref"]),
                r["debit"] / 100 or None,
                r["credit"] / 100 or None,
                r["balance"] / 100,
            ]
        )
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


@pytest.fixture
def desk(sign_in, work):
    """A finance clerk with one account, and short ways to do the usual things."""
    client = sign_in("a", "sara", Role.ADMIN)
    client.account = client.ask("post", "accounts", {"bank": "بنك الاختبار", "number": "١٢٣٤"}, 201)["id"]

    def bring(content, account=None):
        file, _ = client.upload(content, "table")
        sent = client.ask("post", "statements", {"account_id": account or client.account, "file_id": file}, 201)
        work()
        return client.ask("get", f"statements/{sent['id']}")

    def claim(row=None, **changes):
        row = row or CREDITS[0]
        payload = {
            "payer_name": "دافع", "reference": row["ref"], "amount": row["credit"], "account_id": client.account,
            "paid_on": row["date"].isoformat(),
        } | changes  # fmt: skip
        result = client.push(op("claim.create", **payload))[0]
        assert result["status"] == "applied", result
        return result["entity"]

    client.bring, client.claim = bring, claim
    client.see = lambda c: client.ask("get", f"claims/{c['id']}")
    client.decide = lambda c, action, status=200, **body: client.ask(
        "post", f"claims/{c['id']}/{action}", {"version": client.see(c)["claim"]["version"], **body}, status
    )
    return client


def test_1_a_whole_season(desk, tmp_path):
    """Every exact claim is found, and not one wrong claim is even offered as a match."""
    rng, day = random.Random(5), timedelta(days=1)
    picked = rng.sample(CREDITS, 24)
    right = [desk.claim(r) for r in picked[:14]]
    other_amount = [desk.claim(r, amount=r["credit"] + 500) for r in picked[14:17]]
    twice = [desk.claim(r) for r in picked[:3]]
    wrong_number = [desk.claim(r, reference="99887766554") for r in picked[17:18]]
    absent = [desk.claim(reference=f"7700000000{i}", amount=37_37, paid_on="2026-11-12") for i in range(3)]
    late = [desk.claim(reference="66000000001", amount=41_41, paid_on=(ROWS[-1]["date"] + 9 * day).isoformat())]
    assert {desk.see(c)["claim"]["status"] for c in right} == {"awaiting_statement"}

    done = desk.bring(pdf(tmp_path, ROWS))
    assert (done["status"], done["rows_new"], done["claims_matched"]) == ("imported", len(ROWS), 14)

    def states(claims):
        return {(c["status"], c["reason"]) for c in (desk.see(x)["claim"] for x in claims)}

    assert states(right) == {("matched", "")}
    assert states(other_amount) == {("needs_review", "amount_differs")}
    assert states(twice) == {("needs_review", "duplicate")}
    assert states(wrong_number) == {("needs_review", "suggestion")}  # 8: a wrong number is never a match
    assert states(absent) == {("needs_review", "not_found")}
    assert states(late) == {("awaiting_statement", "")}

    page = desk.ask("get", "claims?list=matched")
    assert page["counts"] == {"review": 10, "matched": 14, "awaiting": 1, "confirmed": 0, "ended": 0}
    everything = right + other_amount + twice + wrong_number + absent + late
    answer = desk.ask("post", "claims/confirm", {"ids": [c["id"] for c in everything]})
    assert sorted(answer["confirmed"]) == sorted(c["id"] for c in right)
    assert Allocation.unscoped.count() == 14
    assert not any(run().values())


def test_arabic_from_a_pdf_is_kept_as_it_is_read(desk, tmp_path):
    desk.bring(pdf(tmp_path, ROWS))
    assert {t["description"] for t in desk.ask("get", "transactions")["transactions"]} == {"تحويل"}


def test_2_the_same_reference_again_goes_to_review(desk, tmp_path):
    desk.bring(pdf(tmp_path, ROWS))
    first, second = desk.claim(), desk.claim(payer_name="آخر")
    assert (first["status"], second["status"], second["reason"]) == ("matched", "needs_review", "duplicate")
    desk.decide(first, "reject", note="أُدخلت خطأ")
    assert desk.see(second)["claim"]["status"] == "matched"  # the first no longer stands in its way


def test_3_the_same_rows_never_enter_twice(desk, tmp_path):
    assert desk.bring(pdf(tmp_path, ROWS[:40]))["rows_new"] == 40
    assert desk.bring(pdf(tmp_path, ROWS[:40]))["rows_new"] == 0
    assert desk.bring(pdf(tmp_path, ROWS[25:]))["rows_new"] == 20  # periods overlap
    assert desk.bring(xlsx(ROWS))["rows_new"] == 0  # and in another format
    assert BankTransaction.unscoped.count() == len(ROWS)
    assert run()["I5"] == 0


def test_known_rows_with_other_references_are_told(desk):
    first = desk.bring(xlsx(ROWS))
    row = desk.bring(xlsx([{**ROWS[0], "ref": "90019999999", "desc": "وارد"}, *ROWS[1:]]))
    assert row["rows_new"] == 0
    assert [w for w in row["warnings"] if w not in first["warnings"]] == [
        "حركات تساوي حركات سابقة في التاريخ والمبلغ والرصيد وتخالفها في رقم العملية، فلم تُضف: 1. تأكد من الملف والحساب"
    ]
    assert not BankTransaction.unscoped.filter(tokens__contains=["90019999999"]).exists()


def test_two_equal_rows_in_one_statement_are_both_real(desk):
    base = {"text": "رسوم", "ref": "1", "date": date(2026, 11, 3)}
    rows = [base | {"debit": d, "credit": c, "balance": b} for d, c, b in
            ((0, 500, 1500), (500, 0, 1000), (0, 500, 1500), (500, 0, 1000))]  # fmt: skip
    assert desk.bring(xlsx(rows))["rows_new"] == 4
    assert desk.bring(xlsx(rows))["rows_new"] == 0


@pytest.fixture
def paid(desk, tmp_path):
    desk.bring(pdf(tmp_path, ROWS))
    desk.row = BankTransaction.unscoped.get(tokens__contains=[CREDITS[0]["ref"]])
    return desk


def refused(sql, *params):
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(sql, params)
        cursor.execute("set constraints all immediate")


def test_4_the_database_refuses_more_than_the_row_holds(paid):
    a, b = paid.claim(), paid.claim(reference="55443322110", amount=100, paid_on="2025-01-01")
    paid.decide(a, "confirm")
    part = [{"transaction_id": str(paid.row.id), "amount": 1}]
    assert paid.decide(b, "confirm", 409, allocations=part, note="x", accept_difference=True)["code"] == "not_enough"
    with tenant_context(paid.tenant.id), pytest.raises(DatabaseError), transaction.atomic():
        Allocation(transaction=paid.row, claim_id=b["id"], amount=1).save()
    refused("update payments_allocation set amount = 1")
    refused("delete from payments_allocation")


def test_i2_i3_in_the_database(paid):
    claim = paid.claim()
    refused("update payments_paymentclaim set status = 'confirmed' where id = %s", claim["id"])
    paid.decide(claim, "confirm")
    refused("update payments_allocation set reversed_at = now()")
    for table in ("payments_banktransaction", "payments_statementline"):
        refused(f"update {table} set id = id")
        refused(f"delete from {table}")


def test_6_one_wrong_balance_rejects_the_whole_statement(desk, tmp_path):
    rows = [dict(r) for r in ROWS]
    rows[30]["balance"] += 1
    for content in (pdf(tmp_path, rows), xlsx(rows)):
        done = desk.bring(content)
        assert done["status"] == "rejected" and "الرصيد في الصف 31" in done["problem"]
    assert BankTransaction.unscoped.count() == 0


def test_a_scanned_or_foreign_file_says_what_to_do(desk, tmp_path):
    synth.scanned(tmp_path / "x.pdf")
    done = desk.bring((tmp_path / "x.pdf").read_bytes())
    assert done["status"] == "rejected" and "ممسوحة" in done["problem"]
    assert desk.bring(b"a,b\n1,2\n")["status"] == "rejected"
    start = desk.ask("post", "uploads", {"size": 4, "sha256": "0" * 64, "purpose": "table"}, 201)
    assert start["parts"] == 1


def test_unknown_columns_are_chosen_once(desk):
    heads = ("Dt", "Txt", "No", "Out", "In", "Left")
    first = desk.bring(xlsx(ROWS[:20], heads, before=[["Account 1234"], []]))
    assert first["status"] == "needs_columns" and first["columns"]["header"] == list(heads)
    bad = desk.ask("post", f"statements/{first['id']}/columns", {"roles": ["date"] * 6}, 400)
    assert bad["code"] == "bad_columns"
    roles = ["date", "description", "reference", "debit", "credit", "balance"]
    desk.ask("post", f"statements/{first['id']}/columns", {"roles": roles})
    jobs.run_all()
    done = desk.ask("get", f"statements/{first['id']}")
    assert (done["status"], done["rows_new"], done["columns"]) == ("imported", 20, None)
    assert desk.bring(xlsx(ROWS, heads))["status"] == "imported"  # the next file asks nothing


def test_7_a_claim_sent_twice_exists_once(paid):
    sent = op("claim.create", payer_name="x", reference=CREDITS[1]["ref"], amount=CREDITS[1]["credit"],
              paid_on=CREDITS[1]["date"].isoformat())  # fmt: skip
    assert [paid.push(sent)[0]["status"] for _ in range(3)] == ["applied", "duplicate", "duplicate"]
    assert PaymentClaim.unscoped.count() == 1


def test_a_bad_claim_is_refused_with_its_fields(paid):
    result = paid.push(op("claim.create", payer_name="x", reference="abc", amount=0, paid_on="2026-11-01"))[0]
    assert result["status"] == "rejected" and "رقم العملية، المبلغ" in result["message_ar"]


def test_arabic_digits_and_spaces_match(paid):
    typed = " ".join(CREDITS[0]["ref"]).translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))
    claim = paid.claim(reference=typed)
    assert claim["status"] == "matched" and claim["reference"] == typed  # R8: as typed is kept


def test_split_one_transfer_for_two_payers(paid):
    whole = CREDITS[0]["credit"]
    a, b = paid.claim(amount=whole - 1000), paid.claim(amount=1000, payer_name="أخ")
    assert (a["reason"], b["reason"]) == ("amount_differs", "duplicate")
    give = lambda n: [{"transaction_id": str(paid.row.id), "amount": n}]  # noqa: E731
    assert paid.decide(a, "confirm", 400, allocations=give(whole - 1000))["code"] == "reason_required"
    paid.decide(a, "confirm", allocations=give(whole - 1000), note="أخوان بتحويل واحد")
    assert paid.see(b)["candidates"][0]["free"] == 1000
    paid.decide(b, "confirm", allocations=give(1000), note="أخوان بتحويل واحد")
    assert not any(run().values())


def test_one_claim_from_two_transfers(paid):
    one, two = BankTransaction.unscoped.filter(credit__gt=0).order_by("date", "id")[1:3]
    claim = paid.claim(reference="11223344556", amount=one.credit + two.credit)
    parts = [{"transaction_id": str(t.id), "amount": t.credit} for t in (one, two)]
    assert paid.decide(claim, "confirm", 409, allocations=parts[:1], note="x")["code"] == "sum_differs"
    paid.decide(claim, "confirm", allocations=parts, note="دفعتان")
    assert [a["amount"] for a in paid.see(claim)["allocations"]] == [one.credit, two.credit]


def test_reverse_frees_the_row_and_keeps_the_history(paid):
    claim = paid.claim()
    paid.decide(claim, "confirm")
    assert paid.decide(claim, "reverse", 400)["code"] == "reason_required"
    paid.decide(claim, "reverse", note="تحويل مرتجع")
    seen = paid.see(claim)
    assert seen["claim"]["status"] == "reversed" and seen["allocations"][0]["reversed"]
    assert [h["action"] for h in seen["history"]] == [
        "claim.submitted", "claim.matched", "claim.confirmed", "claim.reversed"]  # fmt: skip
    again = paid.claim()
    assert again["status"] == "matched"
    paid.decide(again, "confirm")
    assert not any(run().values())


def test_a_decision_on_something_that_changed_is_refused(paid):
    claim = paid.claim()
    paid.decide(claim, "confirm")
    stale = paid.ask("post", f"claims/{claim['id']}/reject", {"version": claim["version"], "note": "x"}, 409)
    assert stale["code"] == "claim_changed"


def test_automatic_confirmation_only_when_chosen(paid):
    assert paid.claim()["status"] == "matched"
    paid.ask("post", "settings", {"auto_confirm": True})
    assert paid.claim(CREDITS[1])["status"] == "confirmed"
    assert paid.claim(CREDITS[2], amount=5)["status"] == "needs_review"
    made = AuditEntry.unscoped.filter(action="claim.confirmed").get()
    assert made.actor is None


def test_a_broken_invariant_stops_confirming(paid):
    claim = paid.claim()
    record({"I1": 2})
    assert paid.decide(claim, "confirm", 503)["code"] == "halted"
    assert paid.ask("get", "session")["halted"] is True
    record({"I1": 0})
    paid.decide(claim, "confirm")


def test_unclaimed_transfers_wait_for_the_chosen_days(paid):
    paid.ask("post", "settings", {"unclaimed_after_days": 0})
    before = len(paid.ask("get", "transactions?unclaimed=true")["transactions"])
    paid.claim()
    assert len(paid.ask("get", "transactions?unclaimed=true")["transactions"]) == before - 1


def test_roles(paid, sign_in):
    claim = paid.claim()
    people = {"clerk": Role.ENTRY, "fin": Role.FINANCE, "rev": Role.REVIEWER}
    clerk, finance, reviewer = (sign_in("a", name, role) for name, role in people.items())
    body = {"version": claim["version"]}
    for who in (clerk, reviewer):
        who.ask("post", f"claims/{claim['id']}/confirm", body, 403)
        who.ask("post", "statements", {}, 403)
    assert clerk.ask("get", "claims")["claims"] == []  # a clerk sees what the clerk entered
    clerk.ask("get", f"claims/{claim['id']}", status=404)
    clerk.ask("get", "transactions", status=403)
    clerk.ask("get", "reports/claims?start=2026-11-01&end=2026-12-31", status=403)
    refusal = reviewer.push(op("claim.create", payer_name="x", reference="12345678", amount=1, paid_on="2026-11-01"))
    assert refusal[0]["code"] == "permission_denied"
    finance.ask("post", "accounts", {"bank": "x", "number": "1"}, 403)
    file = StatementImport.unscoped.first().file_id
    for who in (clerk, reviewer):  # the statement itself is for finance
        who.ask("get", f"files/{file}/link", status=404)
    finance.ask("get", f"files/{file}/link")
    finance.ask("post", f"claims/{claim['id']}/confirm", body)


def test_r13_a_device_never_gets_bank_rows(paid):
    paid.claim()
    pulled = str(paid.pull("claims:mine")) + str(paid.ask("get", "claims"))
    assert BankTransaction.unscoped.filter(credit__gt=0).count()
    assert "candidate" not in pulled and "description" not in pulled and "balance" not in pulled


def test_payers_from_a_file(desk):
    book = openpyxl.Workbook()
    for line in (["كشف الطلاب"], ["الرقم الجامعي", "الاسم", "الهاتف"], [20261001, "طالب أول", "0912345678"],
                 [20261002, "طالبة", None], [None, "بلا رقم", None]):  # fmt: skip
        book.active.append(line)
    out = io.BytesIO()
    book.save(out)
    file, _ = desk.upload(out.getvalue(), "table")
    done = desk.ask("post", "payers/import", {"file_id": file}, 201)
    assert done == {"added": 2, "updated": 0, "skipped_lines": [5]}
    assert desk.ask("post", "payers/import", {"file_id": file}, 201)["updated"] == 2
    assert [p["name"] for p in desk.ask("get", "payers?q=٢٠٢٦١٠٠١")["payers"]] == ["طالب أول"]
    assert desk.claim(payer_id="20261001", payer_name="")["payer_name"] == "طالب أول"


def test_report_says_what_it_is(paid):
    paid.decide(paid.claim(), "confirm")
    paid.claim(CREDITS[1], payer_name="=1+1")
    ask = "reports/claims?start=2026-11-01&end=2027-01-31"
    words = "سجل مُعدّ من إشعارات رفعها المستخدم، وليس كشف حساب بنكي."
    for template in ("timeline", "daily", "payer"):
        assert paid.ask("get", f"{ask}&template={template}")["statement"] == words
        text = paid.ask("get", f"{ask}&template={template}&as_file=csv").decode("utf-8-sig")
        assert words in text
    assert "\n=1" not in text and "'=1+1" in text  # not a formula in Excel
    book = openpyxl.load_workbook(io.BytesIO(paid.ask("get", f"{ask}&as_file=xlsx")))
    assert book.active["A2"].value == words
    assert book.active["F5"].value == CREDITS[0]["credit"] / 100


def test_lists_go_on_by_cursor(desk, settings):
    settings.ARCHIVAH = {**settings.ARCHIVAH, "LIST_PAGE": 2}
    made = [desk.claim(reference=f"1234567{i}")["number"] for i in range(5)]
    got, cursor = [], ""
    while cursor is not None:
        page = desk.ask("get", f"claims?cursor={cursor}")
        got += [c["number"] for c in page["claims"]]
        cursor = page["next"]
    assert got == made[::-1]
    assert desk.ask("get", "claims?cursor=x", status=400)["code"] == "bad_cursor"


@pytest.mark.django_db(transaction=True)
def test_two_people_confirming_the_same_row_at_once(sign_in, tmp_path):
    """The database makes them take turns: exactly one gets it."""
    client = sign_in()
    with tenant_context(client.tenant.id):
        client.account = client.ask("post", "accounts", {"bank": "b", "number": "1"}, 201)["id"]
        file, _ = client.upload(pdf(tmp_path, ROWS), "table")
        client.ask("post", "statements", {"account_id": client.account, "file_id": file}, 201)
    jobs.run_all()
    row = BankTransaction.unscoped.filter(credit__gt=0).first()
    ids = []
    for i in range(6):
        claim = op("claim.create", payer_name="x", reference=f"4455667788{i}", amount=row.credit, paid_on="2025-01-01")
        ids.append(client.push(claim)[0]["entity"]["id"])
    results, barrier = [], threading.Barrier(6)

    def give(claim_id):
        barrier.wait()
        try:
            with tenant_context(client.tenant.id), transaction.atomic():
                Allocation(transaction_id=row.id, claim_id=claim_id, amount=row.credit).save()
            results.append("given")
        except DatabaseError:
            results.append("refused")
        finally:
            connections.close_all()

    threads = [threading.Thread(target=give, args=(i,)) for i in ids]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["given"] + ["refused"] * 5


# ------------------------------------------------------------ found in the review


def test_a_reversed_or_refused_claim_never_confirms_the_next(paid):
    paid.ask("post", "settings", {"auto_confirm": True})
    first, second = paid.claim(), paid.claim(payer_name="آخر")
    assert (first["status"], second["reason"]) == ("confirmed", "duplicate")
    paid.decide(first, "reverse", note="أعاد البنك المبلغ")
    assert paid.see(second)["claim"]["status"] == "matched"  # a person decides now
    assert paid.claim(payer_name="ثالث")["status"] == "needs_review"
    paid.ask("post", "settings", {"auto_confirm": False})
    refused = paid.claim(CREDITS[1])
    paid.ask("post", "settings", {"auto_confirm": True})
    other = paid.claim(CREDITS[1], payer_name="آخر")
    paid.decide(refused, "reject", note="صورة مزورة")
    assert paid.see(other)["claim"]["status"] == "matched"


def test_one_transfer_under_two_accounts_is_given_once(desk):
    other = desk.ask("post", "accounts", {"bank": "بنك آخر", "number": "999"}, 201)["id"]
    first = desk.bring(xlsx(ROWS), account=other)  # the wrong account
    second = desk.bring(xlsx(ROWS))
    assert any(f"في حساب آخر: {len(ROWS)}" in w for w in second["warnings"]) and first["warnings"] != second["warnings"]
    a, b = desk.claim(), desk.claim(account_id=other, payer_name="آخر")
    assert (a["status"], b["status"], b["reason"]) == ("matched", "needs_review", "duplicate")
    answer = desk.ask("post", "claims/confirm", {"ids": [a["id"], b["id"]]})
    assert answer["confirmed"] == [a["id"]]
    # Given by hand under one account, to a claim with another number: the twin row is not offered again.
    rows = desk.ask("get", f"transactions?q={CREDITS[1]['ref']}")["transactions"]
    odd = desk.claim(CREDITS[1], reference="4455667788")
    row = next(r for r in rows if r["account_id"] == other)
    give = [{"transaction_id": row["id"], "amount": CREDITS[1]["credit"]}]
    desk.decide(odd, "confirm", note="تحققت من البنك", allocations=give)
    assert desk.claim(CREDITS[1])["reason"] == "already_used"


def csv_file(rows, form):
    lines = ["التاريخ,البيان,رقم العملية,مدين,دائن,الرصيد"] + [
        f"{r['date'].strftime(form)},{r['text']},{r['ref']},,{r['credit'] / 100},{r['balance'] / 100}" for r in rows
    ]
    return "\n".join(lines)


def daily(first, last):
    return [
        {"date": date(2026, 1, d), "text": "تحويل", "ref": f"77001100{d:03}", "credit": 100, "balance": 100 * d}
        for d in range(first, last + 1)
    ]


def test_dates_that_read_two_ways_are_asked_about(desk):
    short, whole = csv_file(daily(2, 10), "%m/%d/%Y").encode(), csv_file(daily(2, 24), "%m/%d/%Y").encode()
    asked = desk.bring(short)
    assert asked["status"] == "needs_columns" and BankTransaction.unscoped.count() == 0
    assert asked["columns"]["dates"][0] == ["01/02/2026", "2026-02-01", "2026-01-02"]
    desk.ask("post", f"statements/{asked['id']}/columns", {"date_order": "x"}, 400)
    desk.ask("post", f"statements/{asked['id']}/columns", {"date_order": "month"})
    jobs.run_all()
    assert desk.ask("get", f"statements/{asked['id']}")["period_to"] == "2026-01-10"
    assert desk.bring(whole)["rows_new"] == 14  # the periods overlap: nothing twice
    assert desk.bring(short)["rows_new"] == 0  # and it is not asked again


def test_a_longer_file_teaches_the_order_of_the_dates(desk):
    assert desk.bring(csv_file(daily(2, 24), "%d/%m/%Y").encode())["rows_new"] == 23
    assert desk.bring(csv_file(daily(2, 10), "%d/%m/%Y").encode())["rows_new"] == 0


def test_a_statement_from_the_future_is_refused(desk):
    row = daily(2, 4)
    row[-1]["date"] = date.today() + timedelta(days=40)
    assert "المستقبل" in desk.bring(csv_file(row, "%Y-%m-%d").encode())["problem"]


@pytest.mark.parametrize("coding, more", [("cp1256", ""), ("cp1256", "\n"), ("utf-16", ""), ("utf-8-sig", "")])
def test_the_ways_windows_saves_arabic(desk, coding, more):
    done = desk.bring((csv_file(daily(2, 24), "%Y-%m-%d") + more).encode(coding))
    assert (done["status"], done["rows_new"]) == ("imported", 23), done["problem"]


def test_a_cut_report_is_not_given_as_a_file(paid, monkeypatch):
    monkeypatch.setattr(reports, "MAX_ROWS", 1)
    paid.claim(), paid.claim(CREDITS[1])
    path = "reports/claims?start=2026-01-01&end=2027-12-31"
    assert paid.ask("get", path)["cut"] is True
    assert paid.ask("get", f"{path}&as_file=csv", status=422)["code"] == "too_many"


def test_a_clerk_learns_nothing_from_a_taken_id(paid, sign_in):
    claim, clerk = paid.claim(), sign_in("a", "clerk", Role.ENTRY)
    same = op("claim.create", claim["id"], payer_name="x", reference="12345678", amount=1, paid_on="2026-11-01")
    for _ in range(2):
        answer = clerk.push(same)[0]
        assert answer["entity"] is None and "rejected" in (answer["status"], answer.get("original"))


def test_an_unregistered_number_is_kept(paid):
    claim = paid.claim(payer_id="٢٠٢٣٠١", payer_name="أحمد")
    assert (claim["payer_id"], claim["payer_name"]) == ("202301", "أحمد")
    assert paid.ask("get", "claims?q=202301")["claims"][0]["id"] == claim["id"]


# ------------------------------------------------------------ the payer's page


@pytest.fixture
def page(paid):
    paid.ask("post", "payers", {"payers": [{"external_id": "2026-7", "name": "طالب"}]}, 201)
    paid.ask("post", "settings", {"page_slug": "test-college", "page_open": True})
    from .conftest import Client

    paid.guest = Client()
    return paid


def test_payer_page(page):
    guest, row = page.guest, CREDITS[2]
    shown = guest.ask("get", "public/test-college")
    assert shown["accounts"][0]["number"] == "1234" and "payers" not in shown
    assert guest.ask("post", "public/test-college/payer", {"payer_id": "1"}, 404)["code"] == "unknown_payer"
    known = guest.ask("post", "public/test-college/payer", {"payer_id": "٢٠٢٦-٧"})
    assert set(known) == {"ticket"}  # the name is not given away
    body = {"account_id": page.account, "reference": row["ref"], "amount": row["credit"], "paid_on": str(row["date"])}
    guest.ask("post", "public/test-college/claims", body, 401)
    headers = {"Payer_Ticket": known["ticket"], "Idempotency_Key": "same-key-1"}
    first = guest.ask("post", "public/test-college/claims", body, 201, **headers)
    assert guest.ask("post", "public/test-college/claims", body, 201, **headers) == first
    claim = PaymentClaim.unscoped.get()
    assert (claim.number, claim.source, claim.status, claim.payer.name) == (first["number"], "page", "matched", "طالب")


def test_payer_page_closed_or_picture_without_ticket(page):
    picture = {"data": b"x", "content_type": "application/octet-stream"}
    assert page.guest.post("/api/v1/public/test-college/pictures", **picture).status_code == 401
    page.ask("post", "settings", {"page_open": False})
    assert page.guest.ask("get", "public/test-college", status=404)["code"] == "page_closed"
    assert TenantSettings.unscoped.get().page_slug == "test-college"
    assert page.ask("post", "settings", {"page_slug": "verify"}, 400)["code"] == "invalid"
    assert uuid.UUID(page.account)


def test_a_visitor_cannot_break_the_page_for_the_staff(page):
    guest, row = page.guest, CREDITS[2]
    for body in ([], {"payer_id": "a\0"}):
        assert guest.post("/api/v1/public/test-college/payer", body, format="json").status_code == 404
    ticket = guest.ask("post", "public/test-college/payer", {"payer_id": "2026-7"})["ticket"]
    body = {"account_id": page.account, "reference": row["ref"], "amount": row["credit"], "paid_on": str(row["date"])}
    path = "public/test-college/claims"
    assert guest.ask("post", path, body | {"paid_on": "0001-01-01"}, 400, Payer_Ticket=ticket)["code"] == "invalid"
    guest.ask("post", path, body | {"purpose": "a\x01b"}, 201, Payer_Ticket=ticket)
    page.ask("get", "reports/claims?start=2026-01-01&end=2027-12-31&as_file=xlsx")


def test_a_statement_under_the_wrong_account_is_voided(desk):
    """Its rows stay, prove nothing, and are not in the way of the right account."""
    other = desk.ask("post", "accounts", {"bank": "بنك آخر", "number": "99"}, 201)["id"]
    loose = desk.claim(account_id=None)
    wrong = desk.bring(xlsx(ROWS), other)
    assert desk.see(loose)["claim"]["status"] == "matched"
    void = f"statements/{wrong['id']}/void"
    assert desk.ask("post", void, {"note": " "}, 400)["code"] == "reason_required"

    # A row that proved a payment holds the statement, and the refusal leaves everything as it was.
    desk.decide(loose, "confirm")
    refusal = desk.ask("post", void, {"note": "حساب خطأ"}, 409)
    assert refusal["code"] == "statement_used" and str(desk.see(loose)["claim"]["number"]) in refusal["message_ar"]
    assert desk.ask("get", f"statements/{wrong['id']}")["status"] == "imported"
    desk.decide(loose, "reverse", note="الكشف في حساب خطأ")

    second = desk.claim(CREDITS[1], account_id=None)
    assert second["status"] == "matched"
    done = desk.ask("post", void, {"note": "حساب خطأ"})
    assert (done["status"], done["voided"]["by"], done["voided"]["note"]) == ("voided", "sara", "حساب خطأ")
    assert desk.see(second)["claim"]["status"] == "awaiting_statement"  # nothing covers its day any more
    assert desk.see(loose)["allocations"][0]["reversed"]  # its history can still be read
    assert desk.ask("get", "transactions")["transactions"] == []
    assert BankTransaction.unscoped.count() == len(ROWS)
    desk.ask("post", void, {"note": "x"}, 409)

    right = desk.bring(xlsx(ROWS))
    assert right["rows_new"] == len(ROWS) and not [w for w in right["warnings"] if "حساب آخر" in w]
    assert desk.see(second)["claim"]["status"] == "matched"
    desk.decide(second, "confirm")
    assert not any(run().values())


def test_rows_that_another_statement_also_has_stay(desk):
    first, second = desk.bring(xlsx(ROWS[:40])), desk.bring(xlsx(ROWS[25:]))
    claim = desk.claim(next(r for r in ROWS[25:40] if r["credit"]))
    desk.decide(claim, "confirm")

    def standing():
        with tenant_context(desk.tenant.id):
            return matching.standing().count()

    assert standing() == len(ROWS)
    desk.ask("post", f"statements/{second['id']}/void", {"note": "x"})  # the first one still proves the claim
    assert standing() == 40
    desk.ask("post", f"statements/{first['id']}/void", {"note": "x"}, 409)
    assert desk.bring(xlsx(ROWS[25:]))["rows_new"] == 0  # they come back, and are not written twice
    assert standing() == len(ROWS)
    assert not any(run().values())


def test_only_finance_voids_and_the_check_sees_a_forced_one(paid, sign_in):
    paid.decide(paid.claim(), "confirm")
    path = f"statements/{StatementImport.unscoped.get().id}/void"
    for name, role in (("e", Role.ENTRY), ("r", Role.REVIEWER)):
        sign_in("a", name, role).ask("post", path, {"note": "x"}, 403)
    with tenant_context(paid.tenant.id):
        StatementImport.objects.update(status="voided")
    assert run()["I2"] == 1
