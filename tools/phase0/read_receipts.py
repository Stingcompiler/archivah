"""T0.4: read receipt images with an engine and compare with truth.csv.

`read` runs the engine locally (see run_ocr.py for how to start each one):

    uv run python read_receipts.py read nuqta-0.8b --samples ../../samples/synthetic
    uv run python read_receipts.py score --samples ../../samples/synthetic

`score` prints counts only. Field finding here is generic, by label. A reader
per bank (D18) comes later and should do better.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import statistics as stats
import sys
from pathlib import Path

SAMPLES = Path(__file__).resolve().parents[2] / "samples" / "private"
IMAGES = {".jpg", ".jpeg", ".png", ".webp"}
LABELS = {
    "reference": r"رقم العملي[ةه]|رقم المرجع|المرجع|رقم المعامل[ةه]|رقم الإشعار|transaction id|reference(?: no)?|ref",
    "amount": r"المبلغ|القيم[ةه]|amount",
    "date": r"التاريخ|تاريخ العملي[ةه]|date",
}
_LABEL = re.compile("|".join(f"(?P<{k}>{v})" for k, v in LABELS.items()), re.I)


def fields(text: str) -> dict:
    """Generic reading: the value next to each label.

    An engine may print a right-to-left row as "value label", even for some rows
    of one receipt. A value on the label's own line is the only candidate. A
    label alone on its line takes the next line, or the previous one if that
    order explains more of the receipt or the next line is another label.
    A candidate that cannot be read leaves the field empty: it is never replaced
    by another field's value, and nothing is guessed from an unlabelled number.
    """
    from statements import clean, looks_like_date, parse_date, parse_money
    text = html.unescape(re.sub(r"<[^>]+>|\||\*|#", "\n", text))
    lines: list[list[tuple[str, str]]] = []  # each line as (label or "", text) items
    for line in clean(text).split("\n"):
        items, cursor = [], 0
        for m in _LABEL.finditer(line):
            items += [("", line[cursor:m.start()].strip(" :：")), (m.lastgroup, m.group())]
            cursor = m.end()
        items.append(("", line[cursor:].strip(" :：")))
        if items := [item for item in items if item[1]]:
            lines.append(items)

    def fit(kind: str, value: str):
        if kind == "reference":
            compact = re.sub(r"\s", "", value)
            return compact if re.fullmatch(r"[A-Za-z0-9/-]{6,}", compact) and re.search(r"\d{6}", compact) \
                and not looks_like_date(value) else None
        if kind == "date":
            return parse_date(value)
        # Drop words around the number (currency), never a character inside it.
        number = re.sub(r"(?<=\d)،(?=\d)", ",", value)
        number = re.sub(r"^[^\d-]+|[^\d]+$", "", number)
        try:
            return parse_money(number)[0] if not looks_like_date(value) else None
        except ValueError:
            return None

    out = dict.fromkeys(LABELS)
    alone: list[tuple[int, str]] = []
    for n, items in enumerate(lines):
        if len(items) == 1:
            if items[0][0]:
                alone.append((n, items[0][0]))
            continue
        step = -1 if items[-1][0] else 1  # "value label" lines end with a label
        for i, (label, _) in enumerate(items):
            if label and out[label] is None and 0 <= i + step < len(items) and not items[i + step][0]:
                out[label] = fit(label, items[i + step][1])

    def neighbour(n: int) -> str | None:
        return lines[n][0][1] if 0 <= n < len(lines) and len(lines[n]) == 1 and not lines[n][0][0] else None

    def explained(step: int) -> int:
        return sum(fit(k, v) is not None for n, k in alone if (v := neighbour(n + step)))

    step = 1 if explained(1) >= explained(-1) else -1
    for n, label in alone:
        if out[label] is None and (value := neighbour(n + step) or neighbour(n - step)):
            out[label] = fit(label, value)
    return out


def read(engine_name: str, samples: Path) -> None:
    from run_ocr import ENGINES
    out = samples / "out" / "receipts" / engine_name
    out.mkdir(parents=True, exist_ok=True)
    todo = [p for p in sorted((samples / "receipts").iterdir())
            if p.suffix.lower() in IMAGES and not (out / f"{p.name}.json").exists()]
    if not todo:
        return
    engine = ENGINES[engine_name]()
    try:
        import time
        for page in todo:
            t = time.time()
            result = engine.read(page) | {"seconds": round(time.time() - t, 2)}
            (out / f"{page.name}.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    finally:
        engine.close()
    print(f"{engine_name}: {len(todo)} receipts read")


def score(samples: Path) -> str:
    from match_receipts import Receipt, load_truth, match
    from statements import find_statements, merge_rows, read_statement
    truth, problems = load_truth(samples / "receipts" / "truth.csv")
    good = [s for s in map(read_statement, find_statements(samples / "statements")) if s.ok]
    pool = merge_rows(good)
    lines = ["# T0.4 قراءة الإشعارات", "",
             "| المحرك | إشعارات | رقم العملية | المبلغ | التاريخ | الثلاثة معاً | رقم خاطئ | رقم لم يُقرأ | مطابقة خاطئة | ثانية للإشعار |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    details = {}
    for folder in sorted((samples / "out" / "receipts").glob("*/")):
        rows, seconds, false_matches = [], [], 0
        for r in truth:
            path = folder / f"{r.file}.json"
            if not path.exists():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            got = fields(data["text"])
            right = {"reference": got["reference"] == r.reference, "amount": got["amount"] == r.amount,
                     "date": got["date"] == r.date}
            # What the platform would do with the reading, against what is true.
            if all(v is not None for v in got.values()):
                def rows_of(result):
                    return {(i, x.number) for i, x in result.rows} if result.outcome == "reference" else set()
                seen = match(Receipt(r.file, **got), pool, good, 2)
                if rows_of(seen) - rows_of(match(r, pool, good, 2)):
                    false_matches += 1
            seconds.append(data["seconds"])
            rows.append({"file": r.file, "right": right, "read": {k: str(v) for k, v in got.items()},
                         "missing": got["reference"] is None})
        if not rows:
            continue
        n = len(rows)
        def share(count): return f"{count} ({100 * count / n:.0f}%)"
        hits = {k: sum(x["right"][k] for x in rows) for k in LABELS}
        missing = sum(x["missing"] for x in rows)
        lines.append(f"| {folder.name} | {n} | " + " | ".join(share(hits[k]) for k in LABELS)
                     + f" | {share(sum(all(x['right'].values()) for x in rows))} | {n - hits['reference'] - missing}"
                     f" | {missing} | {false_matches} | {stats.median(seconds):.1f} |")
        details[folder.name] = rows
    if problems:
        lines += ["", f"أسطر لم تدخل الحساب في truth.csv: {len(problems)}"]
    (samples / "out" / "T0.4-details.json").write_text(
        json.dumps(details, ensure_ascii=False, indent=1), encoding="utf-8")
    text = "\n".join(lines) + "\n"
    (samples / "out" / "T0.4-summary.md").write_text(text, encoding="utf-8")
    return text


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=("read", "score"))
    ap.add_argument("engine", nargs="?", choices=("nuqta-0.8b", "nuqta-4b", "paddle-1.8"))
    ap.add_argument("--samples", type=Path, default=SAMPLES)
    args = ap.parse_args()
    if args.action == "read":
        if not args.engine:
            ap.error("read needs an engine")
        read(args.engine, args.samples)
    else:
        print(score(args.samples))
    return 0


if __name__ == "__main__":
    sys.exit(main())
