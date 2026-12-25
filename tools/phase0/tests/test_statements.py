from datetime import date

import pytest
from bidi.algorithm import get_display

import analyze_statements
import make_random
import synth
from statements import RawRow, header_role, parse_date, parse_money, read_statement, reading_order
from payments.parsers.pdf import _build


def as_tuples(st):
    rows = st.rows[::-1] if st.newest_first else st.rows
    return [(r.date, r.debit, r.credit, r.balance) for r in rows]


def expected(rows):
    return [(r["date"], r["debit"], r["credit"], r["balance"]) for r in rows]


# ---- values


@pytest.mark.parametrize("text, value", [
    ("1,234.50", 123450), ("500", 50000), ("0.05", 5), ("(1,000.00)", -100000),
    ("1,000.00-", -100000), ("٤٥٠٬٠٠٠٫٢٥", 45000025), ("1,000.00 CR", 100000),
    ("12.500", 1250), ("", None), ("-", None),
])
def test_money(text, value):
    assert parse_money(text)[0] == value


@pytest.mark.parametrize("text", ["1.234,56", "12,34.00", "1.005", "abc", "1,000.00 2"])
def test_money_refuses_to_guess(text):
    with pytest.raises(ValueError):
        parse_money(text)


@pytest.mark.parametrize("text", [
    "20/12/2026", "2026-12-20", "20-Dec-2026", "20 ديسمبر 2026", "٢٠/١٢/٢٠٢٦", "20/12/26 14:05"])
def test_date(text):
    assert parse_date(text) == date(2026, 12, 20)


def test_header_words():
    assert header_role("رقم العملية") == "reference"
    assert header_role(synth.ar("رقم العملية")) == "reference"
    assert header_role(synth.ar("الرصيد")) == "balance"
    assert header_role("Value Date") == "value_date"
    assert header_role("Transaction Date") == "date"
    assert header_role("Transaction Details") == "description"


# ---- good files


@pytest.mark.parametrize("options", [{}, {"ref_in_text": True}, {"arabic_digits": True}, {"wrap_ref": True}])
def test_ruled_arabic(tmp_path, options):
    rows = synth.transactions()
    synth.ruled_arabic(tmp_path / "a.pdf", rows, **options)
    st = read_statement(tmp_path / "a.pdf")
    assert st.ok, st.problems
    assert as_tuples(st) == expected(rows)
    field = "description" if options.get("ref_in_text") else "reference"
    found = ["".join(c for c in getattr(r, field) if c.isdigit()) for r in st.rows]
    assert found == [r["ref"] for r in rows]


@pytest.mark.parametrize("newest_first", [False, True])
@pytest.mark.parametrize("wrap_text", [False, True])
def test_plain_english(tmp_path, newest_first, wrap_text):
    rows = synth.transactions(70)
    synth.plain_english(tmp_path / "e.pdf", rows, opening=500_000_00, closing=rows[-1]["balance"],
                        newest_first=newest_first, wrap_text=wrap_text)
    st = read_statement(tmp_path / "e.pdf")
    assert st.ok, st.problems
    assert st.newest_first is newest_first
    assert st.links_checked == len(rows)
    assert as_tuples(st) == expected(rows)
    assert {r.reference for r in st.rows} == {r["ref"] for r in rows}


# ---- files that must be refused


def test_one_wrong_balance(tmp_path):
    rows = synth.transactions()
    rows[20]["balance"] += 1
    synth.ruled_arabic(tmp_path / "a.pdf", rows)
    st = read_statement(tmp_path / "a.pdf")
    assert not st.ok
    assert st.breaks == [21, 22]


def test_missing_row_in_the_middle(tmp_path):
    rows = synth.transactions()
    del rows[10]
    synth.plain_english(tmp_path / "e.pdf", rows)
    assert read_statement(tmp_path / "e.pdf").breaks == [11]


def test_missing_last_row_is_caught_by_closing_balance(tmp_path):
    rows = synth.transactions()
    synth.plain_english(tmp_path / "e.pdf", rows[:-1], closing=rows[-1]["balance"])
    st = read_statement(tmp_path / "e.pdf")
    assert not st.breaks and not st.ok


def test_wrong_first_amount_is_caught_by_opening_balance(tmp_path):
    rows = synth.transactions()
    synth.plain_english(tmp_path / "e.pdf", rows, opening=499_999_00)
    assert read_statement(tmp_path / "e.pdf").breaks == [1]


def test_swapped_columns_are_reported_not_fixed(tmp_path):
    rows = synth.transactions()
    for r in rows:
        r["debit"], r["credit"] = r["credit"], r["debit"]
    synth.ruled_arabic(tmp_path / "a.pdf", rows)
    st = read_statement(tmp_path / "a.pdf")
    assert not st.ok
    assert any("عُكس" in w for w in st.warnings)


def test_scanned_locked_and_damaged(tmp_path):
    synth.scanned(tmp_path / "s.pdf")
    synth.locked(tmp_path / "l.pdf")
    (tmp_path / "d.pdf").write_bytes(b"not a pdf")
    assert "لا طبقة نصية" in read_statement(tmp_path / "s.pdf").problems[0]
    assert "كلمة سر" in read_statement(tmp_path / "l.pdf").problems[0]
    assert not read_statement(tmp_path / "d.pdf").ok


# ---- the command


def test_summary_has_no_real_values(tmp_path, capsys):
    folder = tmp_path / "statements"
    folder.mkdir()
    rows = synth.transactions()
    synth.ruled_arabic(folder / "account-998877.pdf", rows)
    assert analyze_statements.main(["--samples", str(tmp_path)]) == 0
    printed = capsys.readouterr().out
    assert "1 من 1" in printed
    assert "998877" not in printed
    for r in rows:
        assert r["ref"] not in printed and synth.money(r["balance"]) not in printed
    assert rows[0]["ref"] in (tmp_path / "out" / "T0.2-details.json").read_text(encoding="utf-8")


@pytest.mark.parametrize("logical", [
    "تحويل وارد من هبة صالح 0968772277", "رسوم الإجمالي 12/03/2026", "تحويل Ahmed Osman فرع الخرطوم", "دفعة (قسط 2) 1,250.50",
    "Transfer from أحمد عثمان ref 123456",
])  # fmt: skip
def test_text_is_kept_as_a_person_reads_it(logical):
    seen = get_display(logical, base_dir="L" if logical[0].isascii() else "R")  # as the page shows it, left to right
    assert reading_order(seen) == logical


def test_a_footer_is_passed_over_and_an_amount_never_is():
    foot = {"date": "01/11/2026", "description": synth.ar("تاريخ الطباعة"), "reference": synth.ar("صفحة 1 من 2")}
    assert _build([RawRow(1, foot)], False) == ([], None, [])
    assert _build([RawRow(1, foot | {"credit": "5.00"})], False)[2]


@pytest.mark.parametrize("seed", range(12))
def test_random_layouts(tmp_path, seed):
    assert make_random.outcome(seed, str(tmp_path))[1] == "right"
