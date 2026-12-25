import csv
from datetime import timedelta

import pytest

import match_receipts
import synth
from match_receipts import Receipt, load_truth, match
from statements import merge_rows, read_statement


@pytest.fixture
def sample(tmp_path):
    rows = synth.transactions()
    synth.ruled_arabic(tmp_path / "a.pdf", rows)
    st = read_statement(tmp_path / "a.pdf")
    assert st.ok
    return rows, [st], merge_rows([st])


def receipt(row, **changes):
    base = {"file": "x.jpg", "reference": row["ref"], "amount": row["debit"] or row["credit"],
            "date": row["date"]}
    return Receipt(**(base | changes))


def test_every_true_receipt_matches_its_own_row(sample):
    rows, sts, pool = sample
    for n, row in enumerate(rows, 1):
        result = match(receipt(row), pool, sts, 2)
        assert result.outcome == "reference"
        assert result.found_in == "reference"
        assert result.rows[0][1].number == n


def test_outcomes_without_a_clean_match(sample):
    rows, sts, pool = sample
    row = rows[5]
    amount = row["debit"] or row["credit"]
    assert match(receipt(row, amount=amount + 1), pool, sts, 2).outcome == "reference_amount_differs"
    assert match(receipt(row, reference="00000000001"), pool, sts, 2).outcome == "suggestion"
    assert match(receipt(row, reference="00000000001", amount=7), pool, sts, 2).outcome == "not_found"
    late = rows[-1]["date"] + timedelta(days=30)
    assert match(receipt(row, reference="00000000001", date=late), pool, sts, 2).outcome == "not_covered"


def test_one_wrong_digit_is_never_a_reference_match(sample):
    rows, sts, pool = sample
    for row in rows:
        wrong = row["ref"][:-1] + str((int(row["ref"][-1]) + 1) % 10)
        assert not match(receipt(row, reference=wrong), pool, sts, 2).outcome.startswith("reference")


def test_part_of_a_longer_number_is_near_not_equal(sample):
    rows, sts, pool = sample
    result = match(receipt(rows[3], reference=rows[3]["ref"][2:]), pool, sts, 2)
    assert result.outcome.startswith("suggestion") and result.near


@pytest.mark.parametrize("options", [{"wrap_ref": True}, {"ref_in_text": True},
                                     {"ref_in_text": True, "wrap_ref": True}])
def test_reference_wrapped_or_inside_text(tmp_path, options):
    rows = synth.transactions()
    synth.ruled_arabic(tmp_path / "a.pdf", rows, **options)
    st = read_statement(tmp_path / "a.pdf")
    pool = merge_rows([st])
    assert all(match(receipt(r), pool, [st], 2).outcome == "reference" for r in rows)


def test_fee_line_sharing_the_reference(tmp_path):
    rows = synth.transactions()
    fee = dict(rows[-1], debit=5_00, credit=0, balance=rows[-1]["balance"] - 5_00)
    synth.ruled_arabic(tmp_path / "a.pdf", [*rows, fee])
    st = read_statement(tmp_path / "a.pdf")
    result = match(receipt(rows[-1]), merge_rows([st]), [st], 2)
    assert result.outcome == "reference"
    assert result.rows[0][1].number == len(rows)


def test_overlapping_statements_count_a_row_once(tmp_path):
    rows = synth.transactions()
    synth.ruled_arabic(tmp_path / "a.pdf", rows[:25])
    synth.ruled_arabic(tmp_path / "b.pdf", rows[15:])
    sts = [read_statement(tmp_path / n) for n in ("a.pdf", "b.pdf")]
    pool = merge_rows(sts)
    assert len(pool) == len(rows)
    assert match(receipt(rows[20]), pool, sts, 2).outcome == "reference"


def test_truth_file_reports_bad_lines(tmp_path):
    path = tmp_path / "truth.csv"
    path.write_text("file,reference,amount,date\n"
                    "a.jpg,1234 5678 901,\"1,500.00\",2026-12-20\n"
                    "b.jpg,1.23457E+15,100,2026-12-20\n"
                    "c.jpg,,,\n", encoding="utf-8-sig")
    receipts, problems = load_truth(path)
    assert [(r.reference, r.amount) for r in receipts] == [("12345678901", 150000)]
    assert len(problems) == 2


def test_command_end_to_end(tmp_path, capsys):
    (tmp_path / "statements").mkdir()
    (tmp_path / "receipts").mkdir()
    rows = synth.transactions()
    broken = [dict(r) for r in rows]
    broken[9]["balance"] += 100
    synth.ruled_arabic(tmp_path / "statements" / "good.pdf", rows)
    synth.ruled_arabic(tmp_path / "statements" / "broken.pdf", broken)
    for n in range(4):
        (tmp_path / "receipts" / f"r{n}.jpg").touch()
    args = ["--samples", str(tmp_path)]
    assert match_receipts.main([*args, "--init"]) == 0
    assert match_receipts.main([*args, "--init"]) == 2  # never overwrites

    truth = tmp_path / "receipts" / "truth.csv"
    with truth.open(encoding="utf-8-sig", newline="") as fh:
        assert [r["file"] for r in csv.DictReader(fh)] == [f"r{n}.jpg" for n in range(4)]
    with truth.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(match_receipts.COLUMNS)
        for n in range(3):
            w.writerow([f"r{n}.jpg", rows[n]["ref"],
                        synth.money(rows[n]["debit"] or rows[n]["credit"]), rows[n]["date"]])
        w.writerow(["r3.jpg", "99999999999", "0.07", rows[3]["date"]])
    capsys.readouterr()
    assert match_receipts.main(args) == 0
    printed = capsys.readouterr().out
    assert "3 من 4 (75%)" in printed
    assert "الكشوف المستخدمة: 1 من 2" in printed
    assert rows[0]["ref"] not in printed and "good.pdf" not in printed
