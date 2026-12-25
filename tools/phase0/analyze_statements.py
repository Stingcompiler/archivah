"""T0.2: analyse the statement PDFs in samples/private/statements.

Prints an anonymous summary (no names, numbers, amounts or file names).
Full details, with real data, go to samples/private/out/, which git ignores.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict
from pathlib import Path

from statements import Row, Statement, find_statements, read_statement

SAMPLES = Path(__file__).resolve().parents[2] / "samples" / "private"
ROLE_NAMES = {
    "date": "التاريخ", "value_date": "تاريخ القيمة", "description": "البيان",
    "reference": "رقم العملية", "debit": "مدين", "credit": "دائن", "amount": "المبلغ",
    "drcr": "نوع الحركة", "balance": "الرصيد", "other": "عمود آخر",
}
FIELDS = ("reference", "description", "other")
MIN_DIGITS = 6


def possible_references(row: Row, name: str) -> list[str]:
    """Runs of letters and digits long enough to be an operation number."""
    return [t for t in re.findall(r"[A-Za-z0-9]+", getattr(row, name))
            if sum(c.isdigit() for c in t) >= MIN_DIGITS]


def reference_stats(st: Statement) -> dict[str, dict[str, int]]:
    """Per field: rows with a possible reference, and rows where it is unique."""
    out = {}
    for name in FIELDS:
        per_row = [set(possible_references(r, name)) for r in st.rows]
        counts: dict[str, int] = {}
        for tokens in per_row:
            for t in tokens:
                counts[t] = counts.get(t, 0) + 1
        out[name] = {
            "rows": sum(bool(t) for t in per_row),
            "unique": sum(any(counts[x] == 1 for x in t) for t in per_row),
        }
    return out


def summary(statements: list[Statement]) -> str:
    lines = ["# T0.2 تحليل الكشوف", ""]
    good = sum(s.ok for s in statements)
    lines += [f"كشوف مقروءة كاملة وتسلسل أرصدتها صحيح: {good} من {len(statements)}", ""]
    for n, st in enumerate(statements, 1):
        lines.append(f"## كشف {n}: {'سليم' if st.ok else 'مرفوض'}")
        if st.pages:
            with_text = st.pages - len(st.pages_without_text)
            lines.append(f"- الطبقة النصية: {with_text} من {st.pages} صفحة")
        if st.columns:
            lines.append("- الأعمدة: " + "، ".join(ROLE_NAMES[c] for c in st.columns))
            lines.append(f"- الصفوف: {len(st.rows)}")
            lines.append("- الترتيب: " + ("الأحدث أولاً" if st.newest_first else "الأقدم أولاً"))
            lines.append(f"- تسلسل الأرصدة: فُحص {st.links_checked}، ومكسور {len(st.breaks)}")
        if st.rows:
            stats = reference_stats(st)
            for name in FIELDS:
                if stats[name]["rows"]:
                    lines.append(
                        f"- رقم محتمل للعملية في «{ROLE_NAMES[name]}»: {stats[name]['rows']} صف،"
                        f" ومنها {stats[name]['unique']} برقم لا يتكرر")
            if not any(s["rows"] for s in stats.values()):
                lines.append("- لا رقم عملية محتمل في أي صف")
        lines += [f"- مشكلة: {p}" for p in st.problems]
        lines += [f"- ملاحظة: {w}" for w in st.warnings]
        lines.append("")
    return "\n".join(lines)


def details(statements: list[Statement]) -> list[dict]:
    return [asdict(s) | {"ok": s.ok, "reference_stats": reference_stats(s)} for s in statements]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--samples", type=Path, default=SAMPLES)
    args = ap.parse_args(argv)

    files = find_statements(args.samples / "statements")
    if not files:
        print("لا توجد ملفات PDF في samples/private/statements", file=sys.stderr)
        return 2
    statements = [read_statement(p) for p in files]

    out = args.samples / "out"
    out.mkdir(parents=True, exist_ok=True)
    text = summary(statements)
    (out / "T0.2-summary.md").write_text(text, encoding="utf-8")
    (out / "T0.2-details.json").write_text(
        json.dumps(details(statements), ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
