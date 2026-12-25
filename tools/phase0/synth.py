"""Synthetic statements, for the tests and make_synthetic.py. Invented data, and no bank is imitated (R12, B8)."""

from __future__ import annotations

import io
import random
from datetime import date, timedelta
from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

FONTS = (
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
)
W, H = A4


def _font() -> str:
    for path in FONTS:
        if Path(path).exists():
            pdfmetrics.registerFont(TTFont("Test", path))
            return "Test"
    raise RuntimeError("no font with Arabic letters on this machine")


def ar(text: str) -> str:
    return get_display(arabic_reshaper.reshape(text))


def money(minor: int) -> str:
    return f"{minor // 100:,}.{minor % 100:02d}"


def transactions(n: int = 40, seed: int = 7, opening: int = 500_000_00) -> list[dict]:
    """Consistent rows, oldest first. Amounts are minor units."""
    rng = random.Random(seed)
    day, balance, out = date(2026, 11, 1), opening, []
    for i in range(n):
        day += timedelta(days=rng.choice((0, 0, 1)))
        amount = rng.randrange(1_000_00, 90_000_00, 25)
        credit = rng.random() < 0.6 or balance < amount
        balance += amount if credit else -amount
        out.append({"date": day, "ref": str(rng.randrange(10**10, 10**11)),
                    "text": f"Transfer item {i + 1}", "debit": 0 if credit else amount,
                    "credit": amount if credit else 0, "balance": balance})
    return out


def _title(c, font) -> None:
    c.setFont(font, 9)
    c.drawString(40, H - 30, "SYNTHETIC TEST DATA - NOT A BANK DOCUMENT")


def ruled_arabic(path: Path, rows: list[dict], *, per_page: int = 18, ref_in_text: bool = False,
                 arabic_digits: bool = False, wrap_ref: bool = False) -> None:
    """Right-to-left table with ruled lines. Header repeated on every page."""
    font = _font()
    c = canvas.Canvas(str(path), pagesize=A4)
    heads = ["الرصيد", "دائن", "مدين", "البيان"] + ([] if ref_in_text else ["رقم العملية"]) + ["التاريخ"]
    widths = [85, 75, 75, 200, 70] if ref_in_text else [85, 75, 75, 120, 85, 70]
    digits = str.maketrans("0123456789,.", "٠١٢٣٤٥٦٧٨٩٬٫") if arabic_digits else {}

    def draw_row(y, cells, height=24):
        x = 40
        for w, cell in zip(widths, cells):
            c.rect(x, y, w, height)
            for k, part in enumerate(cell.split("\n")):
                c.drawRightString(x + w - 4, y + height - 10 - 10 * k, part)
            x += w

    for start in range(0, len(rows), per_page):
        _title(c, font)
        c.setFont(font, 8)
        y = H - 80
        draw_row(y, [ar(h) for h in heads])
        for r in rows[start:start + per_page]:
            y -= 24
            ref = r["ref"][:6] + "\n" + r["ref"][6:] if wrap_ref else r["ref"]
            text = ar("تحويل") + " " + (ref if ref_in_text else "")
            cells = [money(r["balance"]), money(r["credit"]) if r["credit"] else "",
                     money(r["debit"]) if r["debit"] else "", text]
            cells += ([] if ref_in_text else [ref]) + [r["date"].strftime("%d/%m/%Y")]
            draw_row(y, [x.translate(digits) for x in cells])
        c.showPage()
    c.save()


def plain_english(path: Path, rows: list[dict], *, opening: int | None = None,
                  closing: int | None = None, per_page: int = 30, newest_first: bool = False,
                  wrap_text: bool = False) -> None:
    """No ruled lines: columns exist only as positions on the page."""
    font = _font()
    c = canvas.Canvas(str(path), pagesize=A4)
    ordered = rows[::-1] if newest_first else rows
    for start in range(0, len(ordered), per_page):
        _title(c, font)
        c.setFont(font, 8)
        if start == 0 and opening is not None:
            c.drawString(40, H - 50, f"Opening Balance {money(opening)}")
        y = H - 80
        c.drawString(40, y, "Date")
        c.drawString(110, y, "Description")
        c.drawString(260, y, "Reference")
        for x, head in ((400, "Debit"), (475, "Credit"), (555, "Balance")):
            c.drawRightString(x, y, head)
        for r in ordered[start:start + per_page]:
            y -= 20
            c.drawString(40, y, r["date"].strftime("%d %b %Y"))
            c.drawString(110, y, r["text"])
            if wrap_text:
                c.drawString(110, y - 9, "continued on a second line")
            c.drawString(260, y, r["ref"])
            c.drawRightString(400, y, money(r["debit"]) if r["debit"] else "-")
            c.drawRightString(475, y, money(r["credit"]) if r["credit"] else "-")
            c.drawRightString(555, y, money(r["balance"]))
        if start + per_page >= len(ordered) and closing is not None:
            c.drawString(40, y - 40, f"Closing Balance {money(closing)}")
        c.showPage()
    c.save()


def scanned(path: Path, pages: int = 2) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    buf = io.BytesIO()
    Image.new("L", (400, 560), 230).save(buf, "PNG")
    for _ in range(pages):
        buf.seek(0)
        c.drawImage(ImageReader(buf), 0, 0, W, H)
        c.showPage()
    c.save()


def locked(path: Path) -> None:
    c = canvas.Canvas(str(path), pagesize=A4, encrypt="secret-for-test")
    c.drawString(40, 700, "locked")
    c.save()
