"""What a value of each type looks like, and the rules a template may put on it.

web/src/lib/fields.ts holds the same checks for work without a network. The server's answer is the one that counts.
"""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from rest_framework import serializers

from core.text import latin_digits
from payments.parsers.pdf import parse_date

from .models import TemplateField

T = TemplateField.Type
MAX_VALUE = 20_000


class RuleData(serializers.Serializer):
    """Bad or unknown rules are refused when the template is saved, not found out later."""

    required = serializers.BooleanField(required=False)
    min = serializers.DecimalField(max_digits=18, decimal_places=4, required=False)
    max = serializers.DecimalField(max_digits=18, decimal_places=4, required=False)
    digits = serializers.IntegerField(min_value=1, max_value=30, required=False)
    options = serializers.ListField(child=serializers.CharField(max_length=80), max_length=60, required=False)
    sum_of = serializers.CharField(max_length=40, required=False)  # a total: the key of its items field

    def to_internal_value(self, raw):
        data = super().to_internal_value(raw)
        if set(raw) - set(self.fields):
            raise serializers.ValidationError("unknown rule")
        return {k: format(v.normalize(), "f") if isinstance(v, Decimal) else v for k, v in data.items()}


def number(text: str) -> Decimal | None:
    plain = latin_digits(text).replace("٫", ".").replace("٬", "").replace(",", "").replace(" ", "")
    if not re.fullmatch(r"-?\d{1,14}(\.\d{1,6})?", plain):
        return None
    try:
        return Decimal(plain)
    except InvalidOperation:
        return None


def plain_number(value: Decimal) -> str:
    return format(value.normalize(), "f") if value % 1 else str(int(value))


# Written beside an amount on most receipts and invoices. The value is the number.
CURRENCY = re.compile(
    r"\s*(?:SDG|USD|SAR|AED|EGP|ج\s?\.?\s?س\.?|جنيه(?:اً|ا)?(?:\s+سوداني(?:اً|ا)?)?|دولار|ريال|درهم)\s*", re.I
)
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")  # a PDF marks a word cut at the line end with one


def normal(kind: str, text: str) -> str:
    """The stored form of a value a person typed or an engine read. What does not fit its type is kept as it is."""
    text = CONTROL.sub("", text).strip()[:MAX_VALUE]
    if kind == T.NUMBER and number(text) is None and number(bare := CURRENCY.sub("", text)) is not None:
        text = bare
    if kind == T.NUMBER and (found := number(text)) is not None:
        # A form number keeps its leading zeros.
        digits = latin_digits(text).replace(" ", "")
        return digits if re.fullmatch(r"0\d+", digits) else plain_number(found)
    if kind == T.DATE and (day := as_date(text)):
        return day.isoformat()
    if kind == T.ITEMS and (rows := items(text)) is not None:
        return json.dumps(rows, ensure_ascii=False) if rows else ""
    return text


def mixed_number(kind: str, value: str) -> bool:
    """A number such as AF-2025-117. On an Arabic page an engine may write its parts in the other order, and nothing
    in the value tells. A word and a number, as in "مربع 6", is not one."""
    if kind not in (T.TEXT, T.NUMBER) or len(value) > 40 or not re.fullmatch(r"[^\W_]+(?:[-/._\\ ]+[^\W_]+)*", value):
        return False
    letters = re.findall(r"[^\W\d_]+", value)
    if " " in value and not all(re.fullmatch(r"[A-Za-z]{1,4}", run) for run in letters):
        return False
    return bool(letters) and any(c.isdigit() for c in value)


HIJRI = re.compile(r"[\d/.\-]*\d\s*ه(?:ـ+)?(?!\w)")


def as_date(text: str) -> date | None:
    """A Hijri date is no date here: read as it stands, 1447 would be a year long gone."""
    text = HIJRI.sub(" ", latin_digits(text)).strip()
    try:
        found = date.fromisoformat(text)
    except ValueError:
        found = parse_date(text)
    return found if found and found.year >= 1800 else None


def items(text: str) -> list[dict] | None:
    """Invoice lines: [{name, qty, price, total}], numbers as plain strings. None when it is not that."""
    if not text:
        return []
    try:
        rows = json.loads(text)
    except ValueError:
        return None
    if not isinstance(rows, list) or len(rows) > 300:
        return None
    out = []
    for row in rows:
        if not isinstance(row, dict):
            return None
        values = {k: str(row.get(k) or "").strip()[:200] for k in ("name", "qty", "price", "total")}
        if not any(values.values()):
            continue
        for k in ("qty", "price", "total"):
            if values[k] and (n := number(values[k])) is not None:
                values[k] = plain_number(n)
        out.append(values)
    return out


def broken(kind: str, rules: dict, value: str) -> bool:
    """Does this value break its type or its rules?"""
    if not value:
        return bool(rules.get("required"))
    if kind == T.NUMBER:
        found = number(value)
        if found is None:
            return True
        if "min" in rules and found < Decimal(rules["min"]) or "max" in rules and found > Decimal(rules["max"]):
            return True
    if kind == T.DATE and as_date(value) is None:
        return True
    if kind == T.CHOICE and value not in rules.get("options", []):
        return True
    if kind == T.ITEMS:
        rows = items(value)
        return rows is None or any(line_broken(r) for r in rows)
    return "digits" in rules and not re.fullmatch(rf"\d{{{rules['digits']}}}", latin_digits(value))


def line_broken(row: dict) -> bool:
    qty, price, total = (number(row[k]) for k in ("qty", "price", "total"))
    return not row["name"] or total is None or (qty is not None and price is not None and qty * price != total)


def sum_differs(rules: dict, values: dict[str, str]) -> bool | None:
    """For a total: do the items add up to it? None when this field is not a total."""
    if "sum_of" not in rules:
        return None
    rows = items(values.get(rules["sum_of"], "")) or []
    amounts = [number(r["total"]) for r in rows]
    return None in amounts or not amounts or sum(amounts) != number(values.get("__self__", ""))


def flags(fields: list, values: dict[str, str]) -> dict[str, str]:
    """What the rules say about each value. `fields` are TemplateField rows."""
    found = {}
    for f in fields:
        if broken(f.type, f.rules, values.get(f.key, "")):
            found[f.key] = "rule"
        elif sum_differs(f.rules, values | {"__self__": values.get(f.key, "")}):
            found[f.key] = "sum"
    return found
