"""What leaves the platform: approved records only (I8)."""

from __future__ import annotations

import io
import json
import re

from core import files
from core.files import XLSX
from payments.reports import safe

from . import fields as rules
from . import work
from .models import Batch, Document, ExtractionRecord

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def approved(**where):
    rows = ExtractionRecord.objects.filter(status=ExtractionRecord.Status.APPROVED, **where)
    return rows.select_related("document__template").prefetch_related("fields").order_by("document__number")


def batch_json(batch: Batch) -> bytes:
    records = [work.describe_approved(r) for r in approved(document__batch=batch)]
    return json.dumps({"batch": batch.name, "records": records}, ensure_ascii=False, indent=1).encode()


def batch_xlsx(batch: Batch) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    records = list(approved(document__batch=batch))
    heads, lines = {}, []
    for r in records:
        for v in r.fields.all():
            heads.setdefault(v.key, v)
    plain = [v for v in heads.values() if v.type != "items"]
    book = Workbook()
    sheet = book.active
    sheet.title = "السجلات"
    mixed = batch.mode == Batch.Mode.MIXED
    sheet.append(["رقم المستند", *(["النوع"] if mixed else []), *[safe(v.label) for v in plain], "مرجع نظامكم"])
    for r in records:
        values = {v.key: v for v in r.fields.all()}
        row = [r.document.number, *([safe(r.document.template.name if r.document.template else "نص")] if mixed else [])]
        for head in plain:
            v = values.get(head.key)
            row.append(_cell(v.type, v.value) if v else "")
        sheet.append([*row, safe(r.document.external_ref)])
        for v in values.values():
            if v.type == "items":
                lines += [[r.document.number, *_line(i)] for i in rules.items(v.value) or []]
    sheets = [sheet]
    if lines:
        extra = book.create_sheet("الأصناف")
        extra.append(["رقم المستند", "الصنف", "الكمية", "السعر", "الإجمالي"])
        for line in lines:
            extra.append(line)
        sheets.append(extra)
    for each in sheets:
        each.sheet_view.rightToLeft = True
        each.freeze_panes = "A2"
        for cell in each[1]:
            cell.font = Font(bold=True)
            each.column_dimensions[cell.column_letter].width = 22
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _cell(kind: str, value: str):
    # A long number is an identity, and Excel would round it. A leading zero would be lost.
    if kind == "number" and re.fullmatch(r"-?(0|[1-9]\d{0,10})(\.\d+)?", value):
        return float(value) if "." in value else int(value)
    return safe(value)


def _line(item: dict) -> list:
    return [safe(item["name"]), *(_cell("number", item[k]) for k in ("qty", "price", "total"))]


# ------------------------------------------------------------- whole documents


def texts(document: Document) -> list[str]:
    record = approved(document=document).first()
    if record is None:
        raise work.missing()
    return [v.value for v in record.fields.all()]


def markdown(document: Document) -> bytes:
    return "\n\n---\n\n".join(texts(document)).encode()


def docx(document: Document) -> bytes:
    from docx import Document as Word
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    word = Word()
    for i, text in enumerate(texts(document)):
        if i:
            word.add_page_break()
        for line in text.split("\n"):
            # A control character would make a file that Word refuses to open.
            paragraph = word.add_paragraph(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", line))
            if re.search(r"[؀-ۿ]", line):
                paragraph._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
                for run in paragraph.runs:
                    rtl = OxmlElement("w:rtl")
                    rtl.set(qn("w:val"), "1")
                    run._r.get_or_add_rPr().append(rtl)
    out = io.BytesIO()
    word.save(out)
    return out.getvalue()


def _fonts() -> None:
    from pathlib import Path

    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    if "plex-arabic" not in pdfmetrics.getRegisteredFontNames():
        for name in ("plex-arabic", "plex-latin"):
            pdfmetrics.registerFont(TTFont(name, Path(__file__).parent / "fonts" / f"{name}.ttf"))


def searchable_pdf(document: Document) -> bytes:
    """The page pictures with the reviewed text behind them, unseen.

    The engine gives no positions, so lines are spread evenly down the page: a search finds the page, and its
    highlight is near the words, not on them.
    """
    from PIL import Image
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    _fonts()
    out = io.BytesIO()
    canvas = Canvas(out)
    canvas.setTitle(f"{document.batch.name} {document.number}")
    for page, text in zip(document.pages.select_related("image"), texts(document), strict=True):
        image = Image.open(io.BytesIO(files.read(page.image)))
        width, height = 595.0, 595.0 * image.height / image.width
        canvas.setPageSize((width, height))
        canvas.drawImage(ImageReader(image), 0, 0, width, height)
        lines = [line for line in text.split("\n") if line.strip()]
        size = max(2.0, min(12.0, (height - 40) / (len(lines) or 1) / 1.4))
        for i, line in enumerate(lines):
            _hidden_line(canvas, line, width - 20, height - 20 - (i + 1) * size * 1.4, size)
        canvas.showPage()
    canvas.save()
    return out.getvalue()


def _hidden_line(canvas, line: str, right: float, y: float, size: float) -> None:
    """Words from right to left. Arabic letters go in the order they are seen, which is how PDF readers expect them."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    x = right
    for word in line.split():
        arabic = bool(re.search(r"[؀-ۿ]", word))
        font = "plex-arabic" if arabic else "plex-latin"
        shown = word[::-1] if arabic else word
        x -= stringWidth(shown, font, size)
        piece = canvas.beginText(x, y)
        piece.setTextRenderMode(3)  # invisible
        piece.setFont(font, size)
        piece.textOut(shown)
        canvas.drawText(piece)
        x -= size * 0.3


BATCH = {"xlsx": (batch_xlsx, XLSX), "json": (batch_json, "application/json")}
DOCUMENT = {
    "docx": (docx, DOCX),
    "md": (markdown, "text/markdown; charset=utf-8"),
    "pdf": (searchable_pdf, "application/pdf"),
}
