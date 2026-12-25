"""What a transfer receipt says (D5, D18). It fills the form and decides nothing (R15).

Field finding is by label, for any bank. A reader for one bank joins `BANKS`
when real receipts of that bank are here to build and measure it on.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from reading import labels

from .parsers.pdf import clean, looks_like_date, parse_date, parse_money

LABELS = {
    "reference": r"رقم العملي[ةه]|رقم المرجع|المرجع|رقم المعامل[ةه]|رقم الإشعار"
    r"|transaction id|reference(?: no)?|\bref\b",
    "amount": r"المبلغ|القيم[ةه]|amount",
    "date": r"التاريخ|تاريخ العملي[ةه]|date",
}


def fit(kind: str, value: str) -> str | int | date | None:
    if kind == "reference":
        compact = re.sub(r"\s", "", value)
        whole = re.fullmatch(r"[A-Za-z0-9/-]{6,}", compact) and re.search(r"\d{6}", compact)
        return compact if whole and not looks_like_date(value) else None
    if kind == "date":
        return parse_date(value)
    # Drop words around the number (currency), never a character inside it.
    number = re.sub(r"(?<=\d)،(?=\d)", ",", value)
    number = re.sub(r"^[^\d-]+|[^\d]+$", "", number)
    try:
        return parse_money(number)[0] if not looks_like_date(value) else None
    except ValueError:
        return None


def fields(text: str) -> dict[str, str | int | date | None]:
    found = labels.read(text, LABELS, lambda kind, value: fit(kind, value) is not None)
    return {kind: fit(kind, f.raw) if f and f.fits else None for kind, f in found.items()}


@dataclass(frozen=True)
class BankReader:
    name: str
    recognises: Callable[[str], bool]
    fields: Callable[[str], dict]


BANKS: list[BankReader] = []


def read(text: str) -> tuple[str, dict]:
    """(bank's name or "", fields). A receipt no reader knows must be checked by a person."""
    text = clean(text)
    for bank in BANKS:
        if bank.recognises(text):
            return bank.name, bank.fields(text)
    return "", fields(text)
