"""Random stand-in data for T0.2, T0.3 and T0.4, by the owner's decision of 25 Dec 2026.

Everything is invented. No bank's name, logo or layout is used (R12, B8).
The mix of good and bad cases is chosen here, so a match rate measured on this
data checks the scripts. It says nothing about real statements.

Writes samples/synthetic/{statements,receipts}, receipts/truth.csv, and
expected.json with the outcome each receipt was built to have.
"""

from __future__ import annotations

import csv
import json
import random
import shutil
from datetime import timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import synth
from sample_public import degrade

SEED = 20261225
ROOT = Path(__file__).resolve().parents[2] / "samples" / "synthetic"
MONTHS = "يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر".split()
TO_ARABIC = str.maketrans("0123456789,.", "٠١٢٣٤٥٦٧٨٩٬٫")


def font(size: int):
    path = next(p for p in synth.FONTS if Path(p).exists())
    return ImageFont.truetype(path, size)


def draw_receipt(path: Path, r: dict, style: str, payer: int) -> None:
    """A plain phone screen: labels and values, marked as synthetic."""
    image = Image.new("RGB", (1080, 1500), "white")
    d = ImageDraw.Draw(image)
    amount = synth.money(r["amount"])
    if style == "english":
        rows = [("Transaction ID", r["ref"]), ("Amount", amount), ("Date", r["date"].strftime("%d-%b-%Y")),
                ("From", f"Payer {payer:02d}"), ("Status", "Completed")]
        title, note = "Transfer receipt", "SYNTHETIC TEST DATA"
    else:
        day = f"{r['date'].day} {MONTHS[r['date'].month - 1]} {r['date'].year}"
        values = [r["ref"], amount, r["date"].strftime("%d/%m/%Y")]
        if style == "arabic-digits":
            values = [v.translate(TO_ARABIC) for v in values]
        elif style == "arabic-month":
            values[2] = synth.ar(day)
        rows = list(zip(map(synth.ar, ("رقم العملية", "المبلغ", "التاريخ")), values))
        rows += [(synth.ar("من"), synth.ar(f"دافع {payer:02d}")), (synth.ar("الحالة"), synth.ar("ناجحة"))]
        title, note = synth.ar("إشعار تحويل"), synth.ar("بيانات مصطنعة للاختبار")
    d.text((540, 150), title, font=font(60), fill="#222222", anchor="mm")
    d.text((540, 1400), note, font=font(34), fill="#777777", anchor="mm")
    for i, (label, value) in enumerate(rows):
        y = 360 + i * 180
        d.line((80, y + 90, 1000, y + 90), fill="#DDDDDD", width=2)
        left, right = (label, value) if style == "english" else (value, label)
        d.text((80, y), left, font=font(42), fill="#222222", anchor="lm")
        d.text((1000, y), right, font=font(42), fill="#222222", anchor="rm")
    image.save(path, "JPEG", quality=88)


def build_receipts(rows: list[dict], rng: random.Random) -> list[dict]:
    """40 receipts. `rows` are the transactions of the readable statements."""
    def of(row, **changes):
        return {"ref": row["ref"], "amount": row["debit"] or row["credit"], "date": row["date"]} | changes

    picked = rng.sample(rows, 34)
    out = [of(r) | {"expect": "reference"} for r in picked[:28]]
    out += [of(r, amount=(r["debit"] or r["credit"]) + rng.choice((-500_00, 250_00))) |
            {"expect": "reference_amount_differs"} for r in picked[28:31]]
    out += [dict(rng.choice(out[:28])) for _ in range(3)]  # the same receipt sent twice
    days = [r["date"] for r in rows]
    for _ in range(4):  # never reached the account
        out.append({"ref": str(rng.randrange(10**10, 10**11)), "amount": rng.randrange(1, 900) * 100_00 + 37,
                    "date": rng.choice(days), "expect": "not_found"})
    for _ in range(2):  # newer than the last statement
        out.append({"ref": str(rng.randrange(10**10, 10**11)), "amount": 77_000_37,
                    "date": max(days) + timedelta(days=rng.randrange(10, 20)), "expect": "not_covered"})
    rng.shuffle(out)
    return out


def main() -> None:
    if ROOT.exists():
        shutil.rmtree(ROOT)  # holds only this script's own output
    statements, receipts = ROOT / "statements", ROOT / "receipts"
    statements.mkdir(parents=True)
    receipts.mkdir()

    first = synth.transactions(90, seed=101)
    second = synth.transactions(60, seed=202, opening=80_000_00)
    broken = synth.transactions(40, seed=303)
    broken[17]["balance"] += 1_00
    synth.ruled_arabic(statements / "a1.pdf", first[:55], arabic_digits=True)
    synth.ruled_arabic(statements / "a2.pdf", first[45:], arabic_digits=True)  # overlaps a1
    synth.plain_english(statements / "b.pdf", second, opening=80_000_00, closing=second[-1]["balance"],
                        newest_first=True, wrap_text=True)
    synth.ruled_arabic(statements / "c-broken.pdf", broken)
    synth.scanned(statements / "d-scanned.pdf")

    rng = random.Random(SEED)
    built = build_receipts(first + second, rng)
    styles = ("arabic", "english", "arabic-digits", "arabic-month")
    expected = {}
    with (receipts / "truth.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["file", "reference", "amount", "date"])
        for i, r in enumerate(built, 1):
            path = receipts / f"r{i:02d}.jpg"
            style, photo = styles[i % 4], i % 5 == 0
            draw_receipt(path, r, style, i)
            if photo:  # a photo of a screen rather than a screenshot
                # degrade() records the path relative to samples/
                degrade(path, path, random.Random(f"{SEED}-{i}"))
            writer.writerow([path.name, r["ref"], synth.money(r["amount"]), r["date"].isoformat()])
            expected[path.name] = {"outcome": r["expect"], "style": style, "photo": photo}
    (ROOT / "expected.json").write_text(json.dumps(expected, indent=1), encoding="utf-8")
    print(f"5 statements, {len(built)} receipts in {ROOT}")


if __name__ == "__main__":
    main()
