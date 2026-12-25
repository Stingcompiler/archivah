"""Statements as Excel or CSV files, with any headers (D20).

The columns are recognised by their names. When they are not, a person says which
is which once, and the account remembers. The rows then pass the same checks as a PDF.
"""

from __future__ import annotations

import codecs
import csv
import io
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from . import pdf

ROLES = ("date", "description", "reference", "debit", "credit", "amount", "drcr", "balance")
MAX_ROWS = 50_000
LOOK_FOR_HEADER = 40


@dataclass(frozen=True)
class NeedsColumns(Exception):
    """No row of the file is a header this code can read."""

    header: list[str]
    sample: list[list[str]]
    row: int


class BadTable(Exception):
    pass


def _cell(value) -> str:
    """A cell as text that loses nothing. Numbers in Excel are binary, so 12.3 may be 12.299999999."""
    if value is None:
        return ""
    if isinstance(value, datetime | date):
        return f"{value:%Y-%m-%d}"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        exact = Decimal(repr(value))
        near = round(exact, 2)
        if abs(exact - near) < Decimal("0.000001"):
            exact = near
        text = f"{exact:f}"
        return text.rstrip("0").rstrip(".") if "." in text else text
    return pdf.clean(str(value))


def rows_of(content: bytes) -> list[list[str]]:
    if content[:4] == b"PK\x03\x04":
        from openpyxl import load_workbook

        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        sheet = max(book.worksheets, key=lambda s: (s.max_row or 0) * (s.max_column or 0))
        sheet.reset_dimensions()  # some banks write a wrong size
        found = []
        for values in sheet.iter_rows(values_only=True):
            found.append([_cell(v) for v in values])
            if len(found) > MAX_ROWS:
                raise BadTable("الملف أكبر من 50,000 صف. قسّمه إلى فترات أقصر.")
    else:
        # Without its mark, any text of an even length passes for UTF-16.
        marked = content[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)
        for encoding in ("utf-16",) if marked else ("utf-8-sig", "cp1256"):
            try:
                text = content.decode(encoding)
                break
            except UnicodeError:
                continue
        else:
            raise BadTable("ترميز الملف غير معروف. احفظه من Excel بصيغة XLSX.")
        try:
            dialect = csv.Sniffer().sniff(text[:20_000], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        found = [[_cell(c) for c in row] for row in csv.reader(io.StringIO(text), dialect)]
        if len(found) > MAX_ROWS:
            raise BadTable("الملف أكبر من 50,000 صف. قسّمه إلى فترات أقصر.")
    width = max((len(r) for r in found), default=0)
    return [r + [""] * (width - len(r)) for r in found]


def signature(header: list[str]) -> str:
    return "|".join(h.strip().casefold() for h in header)


def find_header(rows: list[list[str]], known: dict[str, list[str]]) -> tuple[int, list[str]]:
    """(row index, role of each column)."""
    for i, row in enumerate(rows[:LOOK_FOR_HEADER]):
        if (roles := known.get(signature(row))) and len(roles) == len(row):
            return i, roles
    for i, row in enumerate(rows[:LOOK_FOR_HEADER]):
        roles = [pdf.header_role(c) if c else "other" for c in row]
        needed = [r for r in roles if r in ("balance", "debit", "credit", "amount")]
        if pdf.is_header(roles) and len(needed) == len(set(needed)):
            return i, roles
    # Offer the row that looks most like a header: the most filled one among the first.
    if not (some := [i for i, r in enumerate(rows[:LOOK_FOR_HEADER]) if sum(map(bool, r)) >= 3]):
        raise BadTable("لا يوجد جدول في الملف.")
    first = max(some, key=lambda i: (sum(bool(c) and not c[:1].isdigit() for c in rows[i]), -i))
    raise NeedsColumns(rows[first], rows[first + 1 : first + 6], first)


def valid_columns(roles) -> bool:
    if not isinstance(roles, list) or not all(r in (*ROLES, "other") for r in roles):
        return False
    used = [r for r in roles if r != "other"]
    return len(used) == len(set(used)) and pdf.is_header(roles)


def read(content: bytes, known: dict[str, list[str]], order: str = "") -> pdf.Statement:
    rows = rows_of(content)
    start, roles = find_header(rows, known)
    header = rows[start]
    raw = [
        pdf.RawRow(1, pdf._collapse(roles, row))
        for row in rows[start + 1 :]
        if any(row) and signature(row) != signature(header)
    ]
    # Lines around the table can hold the opening and closing balance.
    lines = [" ".join(filter(None, row)) for row in rows]
    return pdf._attempt(pdf.Statement(path=None, pages=1), "table", (roles, header, raw), lines, order)
