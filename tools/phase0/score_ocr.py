"""T0.6: score what run_ocr.py produced.

Where a full reference text exists (misraj, muharaf, long): character and word
errors, order-free word score, and digits. Where none exists (kaggle): how far
two engines agree, which is not accuracy.

Prints Markdown tables and writes samples/public/out/scores.json.
"""

from __future__ import annotations

import html
import json
import re
import statistics as stats
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from itertools import combinations
from pathlib import Path

from statements import ascii_digits

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
OUT = SAMPLES / "public" / "out"
ENGINES = ("nuqta-0.8b", "nuqta-4b", "paddle-1.8", "unlimited-2")
REFERENCED = ("misraj", "misraj-degraded", "muharaf", "long")
KINDS = ("invoice", "receipt", "official", "form")


def plain(text: str) -> str:
    """Bare text for comparison. Applied the same way to every engine and reference.

    Removed: markup, diacritics, tatweel, punctuation. Kept as real differences:
    hamza forms, ya / alef maqsura, ta marbuta / ha.
    """
    text = re.sub(r"<BLOCK>.*?<FORK>|</?PAGE>", " ", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    text = ascii_digits(unicodedata.normalize("NFKC", text))
    text = re.sub(r"[\u064b-\u065f\u0670\u0640\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]", "", text)
    text = re.sub(r"(?<=\d)[.,](?=\d)", "", text)  # 1,234.50 stays one number
    text = re.sub(r"[^\w\s]|_", " ", text)
    return re.sub(r"\s+", " ", text).strip().casefold()


def distance(a, b) -> int:
    if len(a) < len(b):
        a, b = b, a
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        previous, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (x != y))
    return row[-1]


def overlap(reference: list[str], found: list[str]) -> float | None:
    """F1 of two bags of items: reading order does not matter."""
    if not reference and not found:
        return None
    common = sum((Counter(reference) & Counter(found)).values())
    return 2 * common / (len(reference) + len(found))


def numbers(text: str) -> list[str]:
    return re.findall(r"\d+", text)


def compare(reference: str, found: str) -> dict:
    r, f = plain(reference), plain(found)
    rn, fn = numbers(r), numbers(f)
    return {
        "cer": min(1.0, distance(r, f) / max(1, len(r))),
        "wer": min(1.0, distance(r.split(), f.split()) / max(1, len(r.split()))),
        "words": overlap(r.split(), f.split()) or 0.0,
        "digits_found": sum((Counter(rn) & Counter(fn)).values()), "digits_total": len(rn),
    }


def reference_text(path: Path) -> str:
    if path.suffix != ".xml":
        return path.read_text(encoding="utf-8")
    lines = []
    for line in ET.parse(path).iter():
        if line.tag.endswith("}TextLine"):
            texts = [u.text or "" for u in line.iter() if u.tag.endswith("}Unicode")]
            lines.append(texts[-1] if texts else "")
    return "\n".join(lines)


def reading(engine: str, name: str, stem: str) -> dict | None:
    path = OUT / engine / name / f"{stem}.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    data["text"] = data.get("raw") or data["text"]
    return data


def looped(text: str) -> bool:
    """The same run of words many times over: the model got stuck."""
    words = plain(text).split()
    grams = Counter(tuple(words[i:i + 6]) for i in range(len(words) - 5))
    return bool(grams) and max(grams.values()) >= 8


def mean(values) -> float | None:
    values = [v for v in values if v is not None]
    return stats.mean(values) if values else None


def show(value, pattern="{:.1f}%", factor=100) -> str:
    return "—" if value is None else pattern.format(value * factor)


def main() -> None:
    manifest = json.loads((SAMPLES / "MANIFEST.json").read_text(encoding="utf-8"))["files"]
    result: dict = {"referenced": {}, "agreement": {}, "cost": {}}

    print("| Set | Engine | Pages | CER mean | CER median | WER | Words (order-free) | Digits |")
    print("|---|---|---|---|---|---|---|---|")
    for name in REFERENCED:
        source = name.removesuffix("-degraded")
        pages = [(Path(e["file"]).stem, SAMPLES / e["reference"]) for e in manifest
                 if e["source"] == source and e["reference"]]
        for engine in ENGINES:
            per_page = {}
            for stem, reference in pages:
                if read := reading(engine, name, stem):
                    per_page[stem] = compare(reference_text(reference), read["text"])
            if not per_page:
                continue
            rows = list(per_page.values())
            total = sum(r["digits_total"] for r in rows)
            line = {"pages": len(rows), "cer": mean(r["cer"] for r in rows),
                    "cer_median": stats.median(r["cer"] for r in rows),
                    "wer": mean(r["wer"] for r in rows), "words": mean(r["words"] for r in rows),
                    "digits": sum(r["digits_found"] for r in rows) / total if total else None,
                    "digits_total": total, "per_page": per_page}
            result["referenced"].setdefault(name, {})[engine] = line
            print(f"| {name} | {engine} | {len(rows)} | {show(line['cer'])} | {show(line['cer_median'])} |"
                  f" {show(line['wer'])} | {show(line['words'])} | {show(line['digits'])} of {total} |")

    print("\n| Kaggle class | Engines | Pages | Words agree | Digits agree |\n|---|---|---|---|---|")
    for kind in KINDS:
        stems = [Path(e["file"]).stem for e in manifest if e["kind"] == kind]
        for a, b in combinations(ENGINES, 2):
            pairs = []
            for stem in stems:
                ra, rb = reading(a, "kaggle", stem), reading(b, "kaggle", stem)
                if ra and rb:
                    ta, tb = plain(ra["text"]), plain(rb["text"])
                    pairs.append((stem, overlap(ta.split(), tb.split()), overlap(numbers(ta), numbers(tb))))
            if pairs:
                words, digits = mean(p[1] for p in pairs), mean(p[2] for p in pairs)
                result["agreement"].setdefault(kind, {})[f"{a} / {b}"] = {
                    "pages": len(pairs), "words": words, "digits": digits, "per_page": pairs}
                print(f"| {kind} | {a} / {b} | {len(pairs)} | {show(words)} | {show(digits)} |")

    print("\n| Engine | Pages | Median s | Max s | Peak MB | Empty | Cut or looped | Errors |")
    print("|---|---|---|---|---|---|---|---|")
    for engine in ENGINES:
        reads = [json.loads(p.read_text(encoding="utf-8")) for p in OUT.glob(f"{engine}/*/*.json")]
        if not reads:
            continue
        cost = {"pages": len(reads), "median_s": stats.median(r["seconds"] for r in reads),
                "max_s": max(r["seconds"] for r in reads), "peak_mb": max(r["memory_mb"] for r in reads),
                "empty": sum(not r["text"] and "error" not in r for r in reads),
                "stuck": sum(r["cut"] or looped(r["text"]) for r in reads),
                "errors": sum("error" in r for r in reads)}
        result["cost"][engine] = cost
        print(f"| {engine} | " + " | ".join(
            f"{v:.0f}" if isinstance(v, float) else str(v) for v in cost.values()) + " |")

    (OUT / "scores.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
