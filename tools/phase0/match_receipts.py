"""T0.3: can each receipt be matched to a statement row?

Receipt values come from samples/private/receipts/truth.csv, typed once by the owner
(columns: file, reference, amount, date). `--init` creates it from the images.

Prints an anonymous summary. Details with real data go to samples/private/out/.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

from analyze_statements import ROLE_NAMES, SAMPLES
from statements import (
    Row, Statement, clean, find_statements, merge_rows, parse_date, parse_money, read_statement,
)

COLUMNS = ["file", "reference", "amount", "date"]
IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".pdf"}
MIN_IN_TEXT = 6  # a shorter number inside free text can match by accident

OUTCOMES = {
    "reference": "رقم العملية والمبلغ متطابقان مع صف واحد",
    "reference_amount_differs": "رقم العملية مطابق والمبلغ مختلف",
    "reference_ambiguous": "رقم العملية يطابق أكثر من صف بالمبلغ نفسه",
    "suggestion": "بلا رقم مطابق، وصف وحيد بالمبلغ والتاريخ (اقتراح فقط)",
    "suggestion_ambiguous": "بلا رقم مطابق، وأكثر من صف بالمبلغ والتاريخ",
    "not_found": "غير موجود، والكشف يغطي تاريخه",
    "not_covered": "غير موجود، والكشوف لا تغطي تاريخه",
}


@dataclass
class Receipt:
    file: str
    reference: str
    amount: int
    date: date


@dataclass
class Result:
    receipt: Receipt
    outcome: str
    rows: list[tuple[int, Row]] = field(default_factory=list)
    found_in: str = ""
    near: bool = False


# -------------------------------------------------------------------- input


def init_truth(folder: Path) -> tuple[Path, int]:
    path = folder / "truth.csv"
    if path.exists():
        raise FileExistsError(path)
    images = sorted(p.name for p in folder.iterdir() if p.suffix.lower() in IMAGES)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(COLUMNS)
        writer.writerows([name, "", "", ""] for name in images)
    return path, len(images)


def load_truth(path: Path) -> tuple[list[Receipt], list[str]]:
    receipts, problems = [], []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        missing = set(COLUMNS) - set(reader.fieldnames or [])
        if missing:
            return [], [f"أعمدة ناقصة في truth.csv: {', '.join(sorted(missing))}"]
        for line, record in enumerate(reader, 2):
            reference = re.sub(r"\s", "", clean(record["reference"]))  # Q5: spaces only
            day = parse_date(record["date"] or "")
            try:
                amount = parse_money(record["amount"] or "")[0]
            except ValueError:
                amount = None
            if re.fullmatch(r"\d(\.\d+)?E\+?\d+", reference, re.I):
                problems.append(f"سطر {line}: رقم العملية حوّله Excel إلى صيغة علمية، ويُعاد إدخاله كنص")
            elif not reference or not amount or amount < 0 or day is None:
                problems.append(f"سطر {line}: رقم العملية أو المبلغ أو التاريخ ناقص أو غير مفهوم")
            else:
                receipts.append(Receipt(record["file"] or "", reference, amount, day))
    return receipts, problems


# ----------------------------------------------------------------- matching


def _variants(text: str) -> set[str]:
    """The text, with line wraps closed, and with spaces inside numbers closed."""
    return {text, text.replace("\n", ""), re.sub(r"(?<=\d)\s+(?=\d)", "", text)}


def field_with_reference(row: Row, reference: str) -> str:
    """The field that holds exactly this reference, or ""."""
    if re.sub(r"\s", "", row.reference) == reference:
        return "reference"
    if sum(c.isdigit() for c in reference) < MIN_IN_TEXT:
        return ""
    pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(reference)}(?![A-Za-z0-9])")
    for name in ("reference", "description", "other"):
        if any(pattern.search(v) for v in _variants(getattr(row, name))):
            return name
    return ""


def nearly_has_reference(row: Row, reference: str) -> bool:
    """Evidence for Q5: zeros, letter case, punctuation or a longer number differ."""
    def norm(s: str) -> str:
        return re.sub(r"[^a-z0-9]", "", s.casefold()).lstrip("0")
    wanted = norm(reference)
    if len(wanted) < MIN_IN_TEXT:
        return False
    for name in ("reference", "description", "other"):
        for variant in _variants(getattr(row, name)):
            for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9/_-]*", variant):
                have = norm(token)
                if len(have) >= MIN_IN_TEXT and (wanted in have or have in wanted):
                    return True
    return False


def match(receipt: Receipt, rows: list[tuple[int, Row]], statements: list[Statement],
          window: int) -> Result:
    def same_amount(row: Row) -> bool:
        return receipt.amount in (row.debit, row.credit)

    hits = [(i, r, f) for i, r in rows if (f := field_with_reference(r, receipt.reference))]
    if hits:
        # A fee line can share the reference, so the amount picks among the hits.
        exact = [h for h in hits if same_amount(h[1])]
        chosen = exact or hits
        outcome = ("reference_amount_differs" if not exact
                   else "reference" if len(exact) == 1 else "reference_ambiguous")
        return Result(receipt, outcome, [(i, r) for i, r, _ in chosen], chosen[0][2])

    near = any(same_amount(r) and nearly_has_reference(r, receipt.reference) for _, r in rows)
    close = [(i, r) for i, r in rows
             if same_amount(r) and abs((r.date - receipt.date).days) <= window]
    if close:
        return Result(receipt, "suggestion" if len(close) == 1 else "suggestion_ambiguous",
                      close, near=near)
    covered = any(s.period and s.period[0] <= receipt.date <= s.period[1] for s in statements)
    return Result(receipt, "not_found" if covered else "not_covered", near=near)


# ------------------------------------------------------------------- report


def summary(results: list[Result], statements: list[Statement], problems: list[str],
            window: int) -> str:
    counts = Counter(r.outcome for r in results)
    covered = len(results) - counts["not_covered"]
    good = [s for s in statements if s.ok]
    lines = ["# T0.3 قابلية المطابقة", ""]
    lines.append(f"الكشوف المستخدمة: {len(good)} من {len(statements)} (المرفوض لا يدخل المطابقة)")
    lines.append(f"الإشعارات المقروءة: {len(results)}، ومنها {covered} في فترة الكشوف")
    if covered:
        lines.append(f"**المطابقة برقم العملية: {counts['reference']} من {covered}"
                     f" ({100 * counts['reference'] / covered:.0f}%)**")
    lines += ["", f"نافذة التاريخ للاقتراح: {window} يوم", "", "| النتيجة | العدد |", "|---|---|"]
    lines += [f"| {label} | {counts[key]} |" for key, label in OUTCOMES.items()]

    places = Counter(r.found_in for r in results if r.found_in)
    if places:
        lines += ["", "أين ظهر رقم العملية: "
                  + "، ".join(f"«{ROLE_NAMES[k]}» {v}" for k, v in places.most_common())]
    matched = [r for r in results if r.outcome == "reference"]
    if matched:
        gaps = Counter(abs((r.rows[0][1].date - r.receipt.date).days) for r in matched)
        lines.append("الفرق بين تاريخ الإشعار وتاريخ الصف: "
                     + "، ".join(f"{d} يوم: {n}" for d, n in sorted(gaps.items())))
    near = sum(r.near for r in results)
    if near:
        lines.append(f"رقم قريب لا مطابق (أصفار أو حروف أو رقم أطول)، يخص Q5: {near}")
    repeated = sum(n - 1 for n in Counter(r.receipt.reference for r in results).values() if n > 1)
    if repeated:
        lines.append(f"إشعارات تكرر رقماً ورد في إشعار آخر: {repeated}")
    shared = sum(n - 1 for n in Counter(id(r.rows[0][1]) for r in matched).values() if n > 1)
    if shared:
        lines.append(f"إشعارات تشير إلى صف طابقه إشعار آخر: {shared}")
    if problems:
        lines += ["", f"أسطر لم تدخل الحساب في truth.csv: {len(problems)}"]
        lines += [f"- {p}" for p in problems]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--samples", type=Path, default=SAMPLES)
    ap.add_argument("--window", type=int, default=2, help="days either side, for suggestions")
    ap.add_argument("--init", action="store_true", help="create receipts/truth.csv to fill in")
    args = ap.parse_args(argv)
    receipts_dir = args.samples / "receipts"
    truth = receipts_dir / "truth.csv"

    if args.init:
        try:
            _, count = init_truth(receipts_dir)
        except FileExistsError:
            print("truth.csv موجود ولم يُغيَّر", file=sys.stderr)
            return 2
        print(f"أُنشئ samples/private/receipts/truth.csv وفيه {count} إشعار")
        return 0
    if not truth.exists():
        print("لا يوجد samples/private/receipts/truth.csv. أنشئه بالخيار --init ثم املأه", file=sys.stderr)
        return 2
    files = find_statements(args.samples / "statements")
    if not files:
        print("لا توجد ملفات PDF في samples/private/statements", file=sys.stderr)
        return 2

    receipts, problems = load_truth(truth)
    statements = [read_statement(p) for p in files]
    good = [s for s in statements if s.ok]
    rows = merge_rows(good)
    results = [match(r, rows, good, args.window) for r in receipts]

    out = args.samples / "out"
    out.mkdir(parents=True, exist_ok=True)
    text = summary(results, statements, problems, args.window)
    (out / "T0.3-summary.md").write_text(text, encoding="utf-8")
    payload = [{
        "receipt": asdict(r.receipt), "outcome": r.outcome, "found_in": r.found_in, "near": r.near,
        "rows": [{"statement": good[i].path.name, **asdict(row)} for i, row in r.rows],
    } for r in results]
    (out / "T0.3-details.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
