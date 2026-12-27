"""A document from its files to a record that waits for a person (ARCHITECTURE 8.3)."""

from __future__ import annotations

import html
import io
import json
import re
import time

import pypdfium2
from django.db import transaction
from PIL import Image

from core import files, jobs
from core.errors import ApiError
from core.models import FileObject, tenant_settings
from reading import labels
from reading.engine import Unreadable, engines
from reading.images import prepare

from . import fields as rules
from . import invoices, letters
from .models import Batch, Document, ExtractionRecord, FieldValue, Page, TemplateField
from .ready import ENDS, KNOWN_LABELS, SENTENCE, with_new_words

MAX_PAGES = 200
PDF_TEXT = "pdf-text"  # the page's own text, exact
TURN = 20  # seconds of reading before the others in the queue get theirs
T = TemplateField.Type
# Another label: the value before it ends. A label of one common word needs its colon to be taken for one.
STOP = rf"(?<!\w)(?:(?:{labels.pattern(KNOWN_LABELS)})(?=\s*[:：])|(?:{labels.pattern(ENDS)})(?!\w))"


def pdf_pages(content: bytes) -> int:
    try:
        with pypdfium2.PdfDocument(content) as pdf:
            count = len(pdf)
    except pypdfium2.PdfiumError as why:
        raise ApiError("unreadable_file", "ملف PDF تالف أو محمي بكلمة مرور.", 422) from why
    if not 0 < count <= MAX_PAGES:
        raise ApiError("too_many_pages", f"الحد الأقصى {MAX_PAGES} صفحة في الملف الواحد. قسّم الملف.")
    return count


def pages_of(file: FileObject) -> list[int | None]:
    return list(range(pdf_pages(files.read(file)))) if file.content_type == "application/pdf" else [None]


def picture(page: Page) -> bytes:
    """The page as a JPEG, as it arrived."""
    content = files.read(page.source)
    out = io.BytesIO()
    if page.source_page is None:
        Image.open(io.BytesIO(content)).convert("RGB").save(out, "JPEG", quality=92)
        return out.getvalue()
    with pypdfium2.PdfDocument(content) as pdf:
        sheet = pdf[page.source_page]
        scale = min(200 / 72, 2200 / max(sheet.get_size()))
        sheet.render(scale=scale).to_pil().convert("RGB").save(out, "JPEG", quality=92)
    return out.getvalue()


def printed_text(page: Page) -> str:
    """A PDF made by a program holds its own text, exact. Reading its picture would only add mistakes."""
    if page.source_page is None:
        return ""
    with pypdfium2.PdfDocument(files.read(page.source)) as pdf:
        text = pdf[page.source_page].get_textpage().get_text_bounded().replace("\r\n", "\n").strip()
    letters = sum(c.isalnum() for c in text)
    return text if letters >= 40 and "\ufffd" not in text else ""


_NUMBER = r"[\d٠-٩][\d٠-٩.,٫٬]*"
_FLAT_HEAD = re.compile(
    r"(?:الصنف|البيان|الوصف)\s+(?:الكمي[ةه]|العدد)\s+(?:السعر|سعر الوحد[ةه])\s+"
    r"(?:الإجمالي|الاجمالي|المبلغ|القيم[ةه])\s+"
)
_FLAT_ROW = re.compile(rf"(\S.*?)\s+({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})(?:\s+|$)")
_FLAT_END = re.compile(r"$|(?:الإجمالي|الاجمالي|المجموع|المبلغ|الضريب[ةه]|الخصم)")


def flat_items(text: str) -> str:
    """A table that came as one run of words. Each row proves itself: quantity times price is its total.
    If one does not, or something is left that is not a row, a person types them all."""
    text = re.sub(r"\s+", " ", text)
    if not (head := _FLAT_HEAD.search(text)):
        return ""
    at, found = head.end(), []
    while not _FLAT_END.match(text, at):
        if not (row := _FLAT_ROW.match(text, at)):
            return ""
        name, *amounts = row.groups()
        qty, price, total = (rules.number(a) for a in amounts)
        if None in (qty, price, total) or qty * price != total:
            return ""
        found.append({"name": name, "qty": amounts[0], "price": amounts[1], "total": amounts[2]})
        at = row.end()
    return rules.normal(T.ITEMS, json.dumps(found, ensure_ascii=False)) if found else ""


def table_items(text: str) -> str:
    """Invoice lines, when the engine wrote the table as a table. Otherwise a person types them."""
    if "<tr" in text:
        cells = [re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.S) for r in re.findall(r"<tr.*?</tr>", text, re.S)]
        rows = [[html.unescape(re.sub(r"<[^>]+>", " ", c)).strip() for c in row] for row in cells]
    else:
        rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in text.split("\n") if "|" in line]
    names = {
        "name": ("الصنف", "البيان", "الوصف", "item", "description"),
        "qty": ("الكمية", "العدد", "qty", "quantity"),
        "price": ("السعر", "سعر الوحدة", "price", "unit price"),
        "total": ("الإجمالي", "الاجمالي", "المبلغ", "القيمة", "total", "amount"),
    }
    for start, row in enumerate(rows):  # noqa: B007
        at = {k: i for k, words in names.items() for i, c in enumerate(row) if c.lower() in words}
        if "name" in at and "total" in at:
            break
    else:
        return flat_items(text)
    found = []
    for row in rows[start + 1 :]:
        if len(row) != len(rows[start]) or set("".join(row)) <= set("-: "):
            continue
        line = {k: row[at[k]] if k in at else "" for k in names}
        if line["name"] and rules.number(line["total"]) is not None and line["name"] not in ("الإجمالي", "المجموع"):
            found.append(line)
    return rules.normal(T.ITEMS, json.dumps(found, ensure_ascii=False))


# Only when a word comes next: "119-004" or "20 9,500" is not one number, and part of it would be a wrong one.
_THEN_A_WORD = r"(?=\s+[^\s\d٠-٩])"
CONTINUES = re.compile(rf"(?<!\w)({labels.pattern([w for w in KNOWN_LABELS if w.startswith(SENTENCE)])})\s*\n\s*")
LEADING = {
    T.NUMBER: re.compile(rf"(?:0\d*(?: \d+)+|\d{{1,3}}(?: \d{{3}})+|{_NUMBER}){_THEN_A_WORD}"),
    T.DATE: re.compile(rf"[\d٠-٩][\d٠-٩/.\-]*{_THEN_A_WORD}"),
}


def leading(f: TemplateField, value: str) -> str:
    """The number or date a value begins with, when words follow it on the line and only then does it fit."""
    if f.type not in LEADING or not rules.broken(f.type, f.rules, rules.normal(f.type, value)):
        return value
    head = LEADING[f.type].match(value)
    short = head[0].strip(" .,/-") if head else ""
    return short if short and not rules.broken(f.type, f.rules, rules.normal(f.type, short)) else value


def extract(text: str, wanted: list[TemplateField]) -> dict[str, tuple[str, bool]]:
    """Each field's value as the engine wrote it, and whether it fits its type."""
    text = CONTINUES.sub(r"\1 ", text)  # the name is often alone on the next line
    plain = [f for f in wanted if f.type != T.ITEMS]
    out = {f.key: ("", False) for f in wanted}
    if plain:
        by_key = {f.key: f for f in plain}
        marks = {f.key: rf"(?<!\w)(?:{labels.pattern(f.words or [f.label])})(?!\w)" for f in plain}

        def fits(key: str, value: str) -> bool:
            f = by_key.get(key)
            return (
                f is not None
                and bool(value)
                and not rules.broken(f.type, f.rules, rules.normal(f.type, leading(f, value)))
            )

        for key, found in labels.read(text, marks | {"another label": STOP}, fits).items():
            if found and key in by_key:
                out[key] = (leading(by_key[key], found.raw)[: rules.MAX_VALUE], found.fits)
    for f in wanted:
        if f.type == T.ITEMS and (lines := table_items(text)):
            out[f.key] = (lines, True)
    return out


def read_fields(text: str, wanted: list[TemplateField], ready: str) -> dict[str, tuple[str, bool, bool]]:
    """Each field's value, whether it fits its type, and whether it is only a guess."""
    out = {key: (raw, fit, False) for key, (raw, fit) in extract(text, wanted).items()}
    if ready == "letter":
        for key, part in letters.read(text).items():
            f = next((f for f in wanted if f.key == key), None)
            if f:
                fit = not rules.broken(f.type, f.rules, rules.normal(f.type, part.text))
                out[key] = (part.text[: rules.MAX_VALUE], fit, not part.sure)
    if ready == "invoice" and "supplier" in out and not out["supplier"][0] and (name := invoices.supplier(text)):
        out["supplier"] = (name, True, True)
    return out


def _keep(page: Page, *names: str) -> None:
    """Each step is kept as it is done, so another try goes on from there. Nothing is written once the document
    is finished, or when another worker has taken it."""
    with transaction.atomic():
        document = Document.objects.select_for_update().filter(id=page.document_id).first()
        jobs.still_mine()
        if document is None or document.status != Document.Status.UPLOADED:
            raise jobs.Lost
        page.save(update_fields=names)


def _ready_picture(page: Page) -> bytes:
    if page.image_id:
        return files.read(page.image)
    raw = picture(page)
    try:
        clean = prepare(raw)
    except Exception:  # OpenCV raises many types; the picture as it came is still readable
        clean = raw
    # Before the engine is asked: if it is down, a person still types from this picture.
    page.image = files.store(clean, "image/jpeg", purpose=files.DOCUMENT)
    _keep(page, "image")
    return clean


def read_page(page: Page, allowed: list) -> None:
    """Prepares the picture, reads it, and keeps the text of the first and of the second engine."""
    clean = _ready_picture(page)
    if text := printed_text(page):
        page.engine, page.text = PDF_TEXT, text
    else:
        texts = []
        for engine in allowed[:2]:
            try:
                texts.append(engine.read(clean).text)
            except Unreadable:
                texts.append("")
        page.engine = allowed[0].name if allowed else ""
        page.text, page.second_text = [*texts, "", ""][:2]
        page.problem = "" if page.text else ("unreadable" if allowed else "no_engine")
    _keep(page, "engine", "text", "second_text", "problem")


def _build(document: Document, pages: list[Page]) -> None:
    version, values = values_of(document.template, pages)
    record = ExtractionRecord(document=document, template_version=version)
    record.save()
    for value in values:
        value.record = record
        value.save()


def values_of(template, pages: list[Page]) -> tuple[int | None, list[FieldValue]]:
    """What the pages say: the fields of the type, or the text of each page when there is none."""
    texts = [(p.text, p.second_text) for p in pages]
    pictures = {n for n, p in enumerate(pages, 1) if p.engine != PDF_TEXT}
    if template is None:
        version, values = None, [
            FieldValue(position=i, key=f"page-{i}", label=f"صفحة {i}", type=T.TEXT, page=i, read_value=text,
                       second_value=second if second != text else "", value=text, flag="" if text else "not_read")
            for i, (text, second) in enumerate(texts, 1)
        ]  # fmt: skip
    else:
        version = template.version
        wanted = with_new_words(
            template, list(TemplateField.objects.filter(template=template, template_version=version))
        )
        first: dict[str, tuple[str, bool, bool, int | None]] = {f.key: ("", False, False, None) for f in wanted}
        other = {f.key: "" for f in wanted}
        for number, (text, second) in enumerate(texts, 1):  # the first page that has a fitting value gives it
            for key, (raw, fit, guess) in read_fields(text, wanted, template.ready).items():
                had, fitted, guessed, _ = first[key]
                if raw and (not had or fit and (not fitted or guessed and not guess)):
                    first[key] = (raw, fit, guess, number)
            for key, (raw, fit, _) in read_fields(second, wanted, template.ready).items() if second else ():
                if fit and not other[key]:
                    other[key] = raw
        now = {f.key: rules.normal(f.type, first[f.key][0]) for f in wanted}
        broken = rules.flags(wanted, now)
        values = []
        for f in wanted:
            raw, _, guess, number = first[f.key]
            differs = bool(other[f.key]) and rules.normal(f.type, other[f.key]) != now[f.key]
            mixed = number in pictures and rules.mixed_number(f.type, now[f.key])
            doubt = "engines_differ" if differs else "mixed" if mixed else "guess" if guess else ""
            flag = "not_read" if not raw else broken.get(f.key) or doubt
            values.append(
                FieldValue(position=f.position, key=f.key, label=f.label, type=f.type, page=number, read_value=raw,
                           second_value=other[f.key] if differs else "", value=now[f.key], flag=flag)
            )  # fmt: skip
    return version, values


def _locked(document_id) -> Document:
    return Document.objects.select_for_update(of=("self",)).select_related("batch", "template").get(id=document_id)


def _failed(document_id, code: str) -> None:
    """Nothing is lost when reading fails: the record opens empty and a person types it."""
    with transaction.atomic():
        document = _locked(document_id)
        if document.status == Document.Status.UPLOADED:
            Page.objects.filter(document=document, engine="", problem="").update(problem="failed")
            _finish(document)


def _finish(document: Document) -> None:
    from . import types, work

    pages = list(document.pages.all())
    if document.batch.mode == Batch.Mode.MIXED:
        document.template = types.suggest([p.text for p in pages])
    _build(document, pages)
    document.status = Document.Status.READ
    document.save(update_fields=["status", "template"])
    work.log(document, "document.read")
    work.log(document.record, "record.opened")
    unread = document.pages.exclude(problem="").count()
    if unread and work.personal():
        work.credit().add("returned", unread, document.id)


@jobs.job("document.read", queue="reading", delays=(10, 60, 600), failed=_failed, patient=True)
def read(document_id) -> None:
    document = Document.objects.select_related("batch").get(id=document_id)
    if document.status != Document.Status.UPLOADED:
        return
    allowed = engines(tenant_settings().external_processing)  # asked now: the setting may have changed (R6)
    started = time.monotonic()
    pages = document.pages.select_related("source", "image")
    left = [p for p in pages if not (p.engine or p.problem)]  # an earlier turn, or a try, may have read some
    for n, page in enumerate(left):
        if n and time.monotonic() - started > TURN:  # the rest after whoever is waiting: a receipt, a short document
            jobs.enqueue("document.read", document.id)
            return
        read_page(page, allowed)
    with transaction.atomic():
        document = _locked(document_id)
        if document.status == Document.Status.UPLOADED:
            _finish(document)
