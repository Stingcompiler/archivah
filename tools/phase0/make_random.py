"""A random statement and its receipts, and the reader tried on many layouts.

Everything is invented and no bank is imitated (R12, B8). One seed decides the language, the columns, the
dates, fees that carry the number of their transfer, wrapped text, page breaks and footers. It shows where
the reader breaks. It says nothing about real statements (docs/QUESTIONS.md, Q7 there).

    uv run python make_random.py               # one set in samples/random/, a new one each time
    uv run python make_random.py --seed 7      # the same set again
    uv run python make_random.py --check 300   # reads 300 layouts and counts what came out, from --seed on
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import shutil
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from pathlib import Path

from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

import synth
from statements import read_statement

ROOT = Path(__file__).resolve().parents[2] / "samples" / "random"
PEOPLE = "أحمد عثمان|سلمى إدريس|ياسر الطيب|هبة صالح|عمر الأمين|منى حسن|خالد بشير|رانيا آدم".split("|")
NAMES = "Ahmed Osman|Salma Idris|Yasir Tayeb|Hiba Salih|Omar Amin|Mona Hassan|Khalid Bashir|Rania Adam".split("|")
HEADS = {
    "ar": {"date": ("التاريخ", "تاريخ الحركة"), "value": ("تاريخ القيمة", "تاريخ الحق"), "text": ("البيان", "التفاصيل", "الوصف"),
           "ref": ("رقم العملية", "المرجع", "رقم الحركة"), "debit": ("مدين", "سحب", "المدين"), "credit": ("دائن", "إيداع", "الدائن"),
           "amount": ("المبلغ",), "side": ("مدين/دائن",), "balance": ("الرصيد",)},
    "en": {"date": ("Date", "Transaction Date"), "value": ("Value Date",), "text": ("Description", "Details", "Narration"),
           "ref": ("Reference", "Ref No", "Transaction ID"), "debit": ("Debit", "Withdrawal", "Paid Out"),
           "credit": ("Credit", "Deposit", "Paid In"), "amount": ("Amount",), "side": ("Dr/Cr",), "balance": ("Balance",)},
}
WORDS = {
    "ar": {"opening": "الرصيد الافتتاحي", "closing": "الرصيد الختامي", "carried": "رصيد مرحل", "page": "صفحة {} من {}",
           "period": "الفترة من {} إلى {}", "printed": "تاريخ الطباعة {}", "total": "الإجمالي", "account": "رقم الحساب {}"},
    "en": {"opening": "Opening Balance", "closing": "Closing Balance", "carried": "Balance brought forward",
           "page": "Page {} of {}", "period": "Period from {} to {}", "printed": "Printed on {} 14:33", "total": "Total",
           "account": "Account No {}"},
}
DATES = ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d %b %Y", "%d-%b-%y", "%d/%m/%y")


def movements(rng: random.Random, lang: str) -> tuple[int, list[dict]]:
    """Oldest first. A fee follows some transfers and carries the same number, as fees do."""
    day = date(2026, rng.randrange(1, 11), rng.randrange(1, 28))
    opening = balance = rng.randrange(0, 900_000_00, 25)
    size, out = rng.choice((10, 11, 12, 16)), []

    def add(ref, text, debit=0, credit=0):
        nonlocal balance
        balance += credit - debit
        out.append({"date": day, "ref": ref, "text": text, "debit": debit, "credit": credit, "balance": balance})

    for _ in range(rng.randrange(8, 90)):
        day += timedelta(days=rng.choice((0, 0, 0, 1, 2)))
        ref = str(rng.randrange(10 ** (size - 1), 10**size))
        who = rng.randrange(len(PEOPLE))
        amount = rng.choice((rng.randrange(500_00, 900_000_00, 100), rng.randrange(1_00, 90_000_00), 50_000_00))
        phone = f"09{rng.randrange(10**7, 10**8)}" if rng.random() < 0.3 else ""
        if rng.random() < 0.65 or balance < amount + 100_00:
            add(ref, (f"تحويل وارد من {PEOPLE[who]}" if lang == "ar" else f"Transfer from {NAMES[who]}") + f" {phone}", credit=amount)
        else:
            add(ref, (f"تحويل صادر إلى {PEOPLE[who]}" if lang == "ar" else f"Transfer to {NAMES[who]}") + f" {phone}", debit=amount)
            if rng.random() < 0.5:
                add(ref, "رسوم تحويل" if lang == "ar" else "Transfer fee", debit=rng.choice((50_00, 100_00, 12_50)))
    return opening, out


def layout(rng: random.Random) -> dict:
    lang, amounts = rng.choice(("ar", "en")), rng.choice(("two", "two", "two", "side"))
    ref = rng.choice(("column", "column", "text"))
    order = ["date"] + ["value"] * (rng.random() < 0.25) + rng.choice((["ref", "text"], ["text", "ref"]))
    order = [c for c in order if c != "ref" or ref == "column"]
    order += (["debit", "credit"] if rng.random() < 0.7 else ["credit", "debit"]) if amounts == "two" else ["amount", "side"]
    return {
        "lang": lang, "columns": order + ["balance"], "ref": ref, "lines": rng.choice(("grid", "grid", "none", "rows")),
        "dates": rng.choice(DATES), "zero": rng.choice(("", "-", "0.00")), "comma": rng.random() < 0.85,
        "digits": lang == "ar" and rng.random() < 0.3, "newest_first": rng.random() < 0.3, "wide": rng.random() < 0.3,
        "head_each_page": rng.random() < 0.75, "carried": rng.random() < 0.35, "opening": rng.random() < 0.8,
        "closing": rng.random() < 0.7, "total": rng.random() < 0.4, "cr": lang == "en" and rng.random() < 0.15,
    }  # fmt: skip


def draw(path: Path, opening: int, rows: list[dict], how: dict, rng: random.Random) -> None:
    font, size, lang = synth._font(), 7.5, how["lang"]
    words, rtl = WORDS[lang], lang == "ar"
    width, height = landscape(A4) if how["wide"] else A4
    c = canvas.Canvas(str(path), pagesize=(width, height))
    digits = str.maketrans("0123456789,.", "٠١٢٣٤٥٦٧٨٩٬٫") if how["digits"] else {}
    heads = {k: rng.choice(v) for k, v in HEADS[lang].items()}
    share = {"date": 1.1, "value": 1.1, "ref": 1.7, "text": 2.6, "debit": 1.3, "credit": 1.3, "amount": 1.4, "side": 0.8, "balance": 1.5}
    columns = how["columns"][::-1] if rtl else how["columns"]
    unit = (width - 60) / sum(share[k] for k in columns)
    left, x = {}, 30.0
    for k in columns:
        left[k], x = x, x + share[k] * unit
    cash = lambda v: synth.money(v) if how["comma"] else synth.money(v).replace(",", "")  # noqa: E731
    shape = lambda t: synth.ar(t) if rtl else t  # noqa: E731

    def wrap(text: str, room: float) -> list[str]:
        lines = [""]
        for word in text.split():
            longer = f"{lines[-1]} {word}".strip()
            if lines[-1] and stringWidth(longer, "Test", size) > room:
                lines.append(word)
            else:
                lines[-1] = longer
        return lines

    def cells(r: dict) -> dict[str, str]:
        day, side = r["date"].strftime(how["dates"]), ("مدين" if rtl else "DR") if r["debit"] else ("دائن" if rtl else "CR")
        text = f"{r['text']} {r['ref']}" if how["ref"] == "text" else r["text"]
        return {
            "date": day, "value": day, "ref": r["ref"], "text": text, "amount": cash(r["debit"] or r["credit"]), "side": side,
            "debit": cash(r["debit"]) if r["debit"] else how["zero"], "credit": cash(r["credit"]) if r["credit"] else how["zero"],
            "balance": cash(r["balance"]) + (" CR" if how["cr"] else ""),
        }  # fmt: skip

    def put(y: float, values: dict[str, str], ruled: bool = True) -> float:
        lines = {k: wrap(v, share[k] * unit - 8) if k == "text" else [v] for k, v in values.items()}
        tall = 9 * max(len(v) for v in lines.values()) + 6
        for k in columns:
            room = share[k] * unit
            if how["lines"] == "grid" and ruled:
                c.rect(left[k], y - tall, room, tall)
            for i, line in enumerate(lines.get(k, [])):
                shown, at = shape(line).translate(digits), y - 9 - 9 * i
                if rtl or k in ("debit", "credit", "amount", "balance"):
                    c.drawRightString(left[k] + room - 4, at, shown)
                else:
                    c.drawString(left[k] + 4, at, shown)
        if how["lines"] == "rows" and ruled:
            c.line(30, y - tall, width - 30, y - tall)
        return y - tall - (0 if how["lines"] == "grid" else 4)

    shown = rows[::-1] if how["newest_first"] else rows
    first, last = min(r["date"] for r in rows), max(r["date"] for r in rows)
    pages, page, y, i = [], 0, 0.0, 0
    # Twice: the first round only counts the pages for the footer.
    for final in (False, True):
        page, i = 0, 0
        while i < len(shown):
            page, y = page + 1, height - 30
            c.setFont(font, size)
            line = lambda t, at: (c.drawRightString(width - 30, at, shape(t).translate(digits)) if rtl else c.drawString(30, at, t))  # noqa: E731
            c.drawString(30, height - 16, "SYNTHETIC TEST DATA - NOT A BANK DOCUMENT")
            if page == 1:
                line(words["account"].format("0011223344"), y - 6)
                line(words["period"].format(first.strftime(how["dates"]), last.strftime(how["dates"])), y - 18)
                if how["opening"]:
                    line(f"{words['opening']} {cash(opening)}", y - 30)
                y -= 44
            if page == 1 or how["head_each_page"]:
                y = put(y, {k: heads[k] for k in columns})
            if page > 1 and how["carried"] and not how["newest_first"]:
                y = put(y, {"text": words["carried"], "balance": cash(shown[i - 1]["balance"]) + (" CR" if how["cr"] else "")})
            while i < len(shown) and y > 100:
                y = put(y, cells(shown[i]))
                i += 1
            if i == len(shown):
                if how["total"] and "debit" in columns:
                    y = put(y, {"text": words["total"], "debit": cash(sum(r["debit"] for r in rows)), "credit": cash(sum(r["credit"] for r in rows))})
                if how["closing"]:
                    line(f"{words['closing']} {cash(rows[-1]['balance'])}", y - 14)
            line(words["page"].format(page, len(pages) or 1), 24)
            c.drawString(30, 24, shape(words["printed"].format((last + timedelta(days=1)).strftime(how["dates"]))).translate(digits))
            c.showPage()
        if not final:
            pages = [None] * page
            c = canvas.Canvas(str(path), pagesize=(width, height))
    c.save()


def one(seed: int, path: Path) -> tuple[dict, list[dict]]:
    rng = random.Random(seed)
    how = layout(rng)
    opening, rows = movements(rng, how["lang"])
    draw(path, opening, rows, how, rng)
    return how, rows


def outcome(seed: int, folder: str) -> tuple[int, str, dict, str]:
    path = Path(folder) / f"{seed}.pdf"
    how, rows = one(seed, path)
    st = read_statement(path)
    path.unlink()
    if not st.ok:
        return seed, "refused", how, "; ".join(st.problems[:2])
    got = [(r.date, r.debit, r.credit, r.balance) for r in (st.rows[::-1] if st.newest_first else st.rows)]
    if got != [(r["date"], r["debit"], r["credit"], r["balance"]) for r in rows]:
        return seed, "WRONG", how, f"{len(got)} rows of {len(rows)}"
    read = st.rows[::-1] if st.newest_first else st.rows
    seen = lambda t: re.sub(r"\s+", " ", t).strip()  # noqa: E731
    wants = [f"{r['text']} {r['ref']}" if how["ref"] == "text" else r["text"] for r in rows]
    if odd := [seen(g.description) for g, w in zip(read, wants, strict=True) if seen(g.description) != seen(w)]:
        return seed, "text differs", how, f"{len(odd)} of {len(rows)}: {odd[0]}"
    if (how["opening"], how["closing"]) != (st.opening_seen, st.closing_seen):
        return seed, "balance not seen", how, "; ".join(st.warnings)
    lost = sum(r["ref"] not in re.sub(r"\s", "", g.reference + " " + g.description) for g, r in zip(read, rows, strict=True))
    return (seed, "reference lost", how, f"{lost} of {len(rows)}") if lost else (seed, "right", how, "")


def check(count: int, first: int = 0) -> None:
    with tempfile.TemporaryDirectory() as folder, ProcessPoolExecutor(8) as pool:
        found = list(pool.map(outcome, range(first, first + count), [folder] * count))
    print(dict(Counter(kind for _, kind, _, _ in found)))
    for seed, kind, how, why in [f for f in found if f[1] != "right"][:25]:
        print(seed, kind, "|", why, "|", " ".join(f"{k}={v}" for k, v in how.items() if k != "columns"), ",".join(how["columns"]))


def make(seed: int) -> None:
    from make_synthetic import draw_receipt  # needs Pillow and the sample tools
    from sample_public import degrade

    if ROOT.exists():
        shutil.rmtree(ROOT)  # holds only this script's own output
    (ROOT / "receipts").mkdir(parents=True)
    how, rows = one(seed, ROOT / "statement.pdf")
    rng = random.Random(f"receipts {seed}")
    paid = rng.sample([r for r in rows if r["credit"]], min(9, sum(r["credit"] > 0 for r in rows)))
    of = lambda r, expect, **more: {"ref": r["ref"], "amount": r["credit"], "date": r["date"], "expect": expect} | more  # noqa: E731
    built = [of(r, "matched") for r in paid[1:]]
    built.append(of(paid[0], "amount_differs", amount=paid[0]["credit"] + 250_00))
    built.append(of(paid[1], "duplicate"))
    built.append(of(paid[1], "not_found", ref=str(int(paid[1]["ref"]) + 7), amount=paid[1]["credit"] + 1))
    built.append(of(paid[1], "awaiting_statement", ref=str(int(paid[1]["ref"]) + 9), date=max(r["date"] for r in rows) + timedelta(days=12)))
    styles = ("arabic", "english", "arabic-digits", "arabic-month")
    with (ROOT / "receipts" / "truth.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        out = csv.writer(fh)
        out.writerow(["file", "reference", "amount", "date", "expect"])
        for i, r in enumerate(built, 1):
            path = ROOT / "receipts" / f"r{i:02d}.jpg"
            draw_receipt(path, r, styles[i % 4], i)
            if i % 3 == 0:
                degrade(path, path, random.Random(f"{seed}-{i}"))
            out.writerow([path.name, r["ref"], synth.money(r["amount"]), r["date"].isoformat(), r["expect"]])
    (ROOT / "expected.json").write_text(json.dumps({"seed": seed, "layout": how, "rows": len(rows)}, indent=1), encoding="utf-8")
    print(f"seed {seed}: {len(rows)} rows, {len(built)} receipts in {ROOT}")


if __name__ == "__main__":
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--seed", type=int)
    ask.add_argument("--check", type=int, metavar="N")
    given = ask.parse_args()
    if given.check:
        check(given.check, given.seed or 0)
    else:
        make(given.seed if given.seed is not None else random.SystemRandom().randrange(10**6))
