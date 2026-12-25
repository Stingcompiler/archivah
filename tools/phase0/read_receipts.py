"""T0.4: read receipt images with an engine and compare with truth.csv.

`read` runs the engine locally (see run_ocr.py for how to start each one):

    uv run python read_receipts.py read nuqta-0.8b --samples ../../samples/synthetic
    uv run python read_receipts.py score --samples ../../samples/synthetic

`score` prints counts only. Field finding here is generic, by label. A reader
per bank (D18) comes later and should do better.
"""

from __future__ import annotations

import argparse
import json
import statistics as stats
import sys
from pathlib import Path

SAMPLES = Path(__file__).resolve().parents[2] / "samples" / "private"
IMAGES = {".jpg", ".jpeg", ".png", ".webp"}
from statements import clean  # noqa: E402, F401  (puts the server on the path)
from payments.receipts import LABELS, fields  # noqa: E402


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
