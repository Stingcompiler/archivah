"""Read a bank statement: rows out of a PDF or a table, checked against its own balances.

It fails closed: anything it cannot read with certainty is reported as a problem,
never guessed or skipped in silence. Amounts are integers in the smallest
currency unit (I7). Phase 0 measured this same code (tools/phase0).
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path

import pdfplumber
from pdfplumber.utils.exceptions import PdfminerException

MINOR_DIGITS = 2

# --------------------------------------------------------------------- text


def ascii_digits(text: str) -> str:
    """Arabic-Indic and Persian digits and separators to Latin (R8)."""
    out = []
    for ch in text:
        if ch.isdecimal():
            out.append(str(unicodedata.decimal(ch)))
        else:
            out.append({"٬": ",", "٫": ".", "−": "-", "–": "-"}.get(ch, ch))
    return "".join(out)


def clean(text: str | None) -> str:
    text = ascii_digits(unicodedata.normalize("NFKC", text or ""))
    text = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]", "", text)
    return re.sub(r"[^\S\n]+", " ", text).strip()


def _fold(text: str) -> str:
    text = clean(text).casefold()
    text = re.sub(r"[\u064b-\u065f\u0640]", "", text)
    text = text.translate(str.maketrans("أإآىة", "ااايه"))
    return re.sub(r"\s+", " ", text)


def keyword_forms(text: str) -> tuple[str, str]:
    """The text as extracted, and with each line reversed.

    PDF extraction orders characters left to right, so Arabic comes out in
    visual (reversed) order. Only keyword matching uses the reversed form,
    because reversing would also reverse the digits.
    """
    text = text or ""
    return _fold(text), _fold("\n".join(line[::-1] for line in text.split("\n")))


_ARABIC = r"\u0621-\u064a\u0671-\u06d3"
# Digits and Latin words read left to right inside an Arabic line. Latin words side by side stay in their order.
_REST = rf"(?:[^\s{_ARABIC}]*[A-Za-z0-9])?"
_LATIN = re.compile(rf"[A-Za-z0-9]{_REST}(?: +[A-Za-z]{_REST})*")
_MIRROR = str.maketrans("()[]<>", ")(][><")


def reading_order(text: str) -> str:
    """Text as a person reads it. A page gives letters by position, left to right, so Arabic comes backwards."""

    def turn(line: str) -> str:
        arabic, latin = len(re.findall(f"[{_ARABIC}]", line)), len(re.findall("[A-Za-z]", line))
        if not arabic:
            return line
        if latin > arabic:  # an English line with an Arabic name in it
            return re.sub(rf"[{_ARABIC}]+(?: +[{_ARABIC}]+)*", lambda m: m[0][::-1], line)
        kept = _LATIN.sub(lambda m: m[0][::-1], line)
        return kept[::-1].translate(_MIRROR)

    return "\n".join(turn(line) for line in text.split("\n"))


def number_forms(text: str) -> set[str]:
    """The text as written, and with the numbers that were cut in two made whole again: by a space, or by the end of a
    line. In a line of Arabic the first half may stand at either end, so both ends are tried."""
    forms = {text, text.replace("\n", ""), re.sub(r"(?<=\d)\s+(?=\d)", "", text)}
    ends = [
        [*re.findall(r"^\d{2,}\b", line), *re.findall(r"\b\d{2,}$", line)] for line in map(str.strip, text.split("\n"))
    ]
    return forms | {a + b for here, below in zip(ends, ends[1:], strict=False) for a in here for b in below}


def _single_letters(page) -> None:
    """One shape may stand for several letters, as in \u0644\u0627. They are put backwards too, like the rest of it."""
    for char in page.chars:
        text = unicodedata.normalize("NFKC", char["text"])
        if len(text) > 1 and re.search(f"[{_ARABIC}]", text):
            char["text"] = text[::-1]


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", form) for form in keyword_forms(text) for w in words)


OPENING = (
    "opening balance",
    "balance brought forward",
    "brought forward",
    "b/f",
    "carried forward",
    "c/f",
    "الرصيد الافتتاحي",
    "رصيد افتتاحي",
    "الرصيد السابق",
    "رصيد سابق",
    "رصيد مرحل",
    "الرصيد المرحل",
    "رصيد ما قبله",
    "رصيد اول المده",
)
# Said once, before the first movement. The others are said again on every page.
FIRST = tuple(w for w in OPENING if "opening" in w or "افتتاحي" in w)
CLOSING = (
    "closing balance",
    "ending balance",
    "الرصيد الختامي",
    "رصيد ختامي",
    "الرصيد النهائي",
    "رصيد اخر المده",
)
FOOTER = ("تاريخ الطباعه", "وقت الطباعه", "طبع في", "printed on", "print date", "صفحه", "page")
TOTAL = ("total", "totals", "الاجمالي", "اجمالي", "المجموع", "مجموع")

# Order matters: the first role that matches wins.
ROLE_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("drcr", ("dr/cr", "cr/dr", "d/c", "debit/credit", "مدين/دائن", "دائن/مدين")),
    ("balance", ("balance", "الرصيد", "رصيد")),
    (
        "debit",
        (
            "debit",
            "debits",
            "withdrawal",
            "withdrawals",
            "paid out",
            "مدين",
            "المدين",
            "سحب",
            "السحب",
            "مسحوبات",
            "المسحوبات",
            "خصم",
            "منه",
        ),
    ),
    (
        "credit",
        (
            "credit",
            "credits",
            "deposit",
            "deposits",
            "paid in",
            "دائن",
            "الدائن",
            "ايداع",
            "الايداع",
            "ايداعات",
            "الايداعات",
            "اضافه",
            "له",
        ),
    ),
    ("value_date", ("value date", "تاريخ القيمه", "تاريخ الحق", "تاريخ الاستحقاق")),
    ("date", ("date", "تاريخ", "التاريخ")),
    (
        "description",
        (
            "description",
            "details",
            "narration",
            "narrative",
            "particulars",
            "remarks",
            "البيان",
            "بيان",
            "الوصف",
            "وصف",
            "التفاصيل",
            "تفاصيل",
            "الشرح",
            "شرح",
        ),
    ),
    (
        "reference",
        (
            "reference",
            "ref",
            "ref no",
            "transaction id",
            "transaction no",
            "transaction number",
            "trx id",
            "trx no",
            "المرجع",
            "مرجع",
            "رقم العمليه",
            "رقم الحركه",
            "رقم المعامله",
            "رقم الاشعار",
            "رقم القيد",
        ),
    ),
    ("amount", ("amount", "المبلغ", "مبلغ")),
)
NUMERIC = ("debit", "credit", "amount", "balance")


def header_role(text: str) -> str:
    for role, words in ROLE_WORDS:
        if _has(text, words):
            return role
    return "other"


def is_header(roles: list[str]) -> bool:
    return "balance" in roles and "date" in roles and ("amount" in roles or ("debit" in roles and "credit" in roles))


# ------------------------------------------------------------ money, dates

_MONEY = re.compile(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?")


def parse_money(text: str, minor_digits: int = MINOR_DIGITS) -> tuple[int | None, str]:
    """Return (signed minor units, "DR" | "CR" | ""). None means an empty cell.

    Raises ValueError on anything it does not fully understand. It never rounds.
    """
    raw = clean(text).replace("\n", " ").strip()
    if raw in ("", "-", "--"):
        return None, ""
    side = ""
    m = re.fullmatch(r"(.*?)\s*\b(DR|CR)\.?", raw, re.I)
    if m:
        raw, side = m.group(1).strip(), m.group(2).upper()
    negative = False
    if raw.startswith("(") and raw.endswith(")"):
        raw, negative = raw[1:-1].strip(), True
    elif raw.startswith("-") or raw.endswith("-"):
        raw, negative = raw.strip("-").strip(), True
    elif raw.startswith("+"):
        raw = raw[1:].strip()
    m = _MONEY.fullmatch(raw)
    if not m:
        raise ValueError("not an amount")
    fraction = m.group(1) or ""
    if len(fraction.rstrip("0")) > minor_digits:
        raise ValueError("more decimals than the currency has")
    whole = raw.split(".")[0].replace(",", "")
    value = int(whole) * 10**minor_digits + int(fraction[:minor_digits].ljust(minor_digits, "0") or 0)
    return (-value if negative else value), side


MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
MONTHS |= {
    "يناير": 1,
    "فبراير": 2,
    "مارس": 3,
    "ابريل": 4,
    "مايو": 5,
    "يونيو": 6,
    "يوليو": 7,
    "اغسطس": 8,
    "سبتمبر": 9,
    "اكتوبر": 10,
    "نوفمبر": 11,
    "ديسمبر": 12,
}
_ISO = re.compile(r"(?<!\d)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)")
_NUM = re.compile(r"(?<!\d)(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})(?![\d.,])")
_NAMED = re.compile(r"(?<!\d)(\d{1,2})[-/ ]([^\W\d_]{3,})[-/ ,]+(\d{4}|\d{2})(?!\d)")


def parse_date(text: str, month_first: bool = False) -> date | None:
    text = clean(text).replace("\n", " ")
    try:
        if m := _ISO.search(text):
            return date(int(m[1]), int(m[2]), int(m[3]))
        if m := _NUM.search(text):
            a, b, y = int(m[1]), int(m[2]), int(m[3])
            y += 2000 if y < 100 else 0
            return date(y, a, b) if month_first else date(y, b, a)
        if m := _NAMED.search(text):
            month = next((MONTHS[k] for form in keyword_forms(m[2]) for k in (form, form[:3]) if k in MONTHS), None)
            y = int(m[3]) + (2000 if int(m[3]) < 100 else 0)
            return date(y, month, int(m[1])) if month else None
    except ValueError:
        return None
    return None


def date_order(texts: list[str]) -> str:
    """Which of 03/04 is the day. "either" when every date can be read both ways and the two readings differ:
    then nothing in the file can tell. Empty when it makes no difference, as in 2026-04-03."""
    latest = date.today() + timedelta(days=2)  # a movement in the future proves a wrong reading
    day, month = [parse_date(t) for t in texts], [parse_date(t, True) for t in texts]
    day_ok, month_ok = (all(d and d <= latest for d in found) for found in (day, month))
    if day_ok and month_ok:
        return "" if day == month else "either"
    if not day_ok and (month_ok or not all(day) and all(month)):
        return "month"
    return "day"


def looks_like_date(text: str) -> bool:
    return bool(parse_date(text) or parse_date(text, month_first=True))


# --------------------------------------------------------------- data model


@dataclass
class RawRow:
    page: int
    cells: dict[str, str]


@dataclass(frozen=True)
class Row:
    number: int  # 1-based, in document order
    page: int
    date: date
    debit: int
    credit: int
    balance: int
    reference: str
    description: str
    other: str


@dataclass(frozen=True)
class Marker:
    """A balance line with no movement: opening, brought or carried forward."""

    page: int
    balance: int


@dataclass
class Statement:
    path: Path
    pages: int = 0
    pages_without_text: list[int] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    headers: list[str] = field(default_factory=list)
    method: str = ""
    date_order: str = ""  # see date_order()
    unsure_dates: list[list[str]] = field(default_factory=list)  # as printed, day first, month first
    rows: list[Row] = field(default_factory=list)
    newest_first: bool = False
    links_checked: int = 0
    breaks: list[int] = field(default_factory=list)
    opening_seen: bool = False
    closing_seen: bool = False
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    @property
    def period(self) -> tuple[date, date] | None:
        days = [r.date for r in self.rows]
        return (min(days), max(days)) if days else None


# --------------------------------------------------- extraction: ruled table


def _collapse(roles: list[str], cells: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for role, cell in zip(roles, cells, strict=False):
        if cell:
            out[role] = f"{out[role]} {cell}" if role in out else cell
    return out


def _from_ruled(pdf) -> tuple[list[str], list[str], list[RawRow]]:
    roles: list[str] = []
    headers: list[str] = []
    raw: list[RawRow] = []
    for page_no, page in enumerate(pdf.pages, 1):
        for table in page.extract_tables():
            for cells in table:
                cells = [clean(c) for c in cells]
                found = [header_role(c) if c else "other" for c in cells]
                if is_header(found):
                    roles, headers = found, cells
                elif roles and len(cells) == len(roles):
                    raw.append(RawRow(page_no, _collapse(roles, cells)))
                elif roles and any(cells):
                    # A row whose shape does not fit the header: keep it visible.
                    raw.append(RawRow(page_no, {"misfit": " ".join(filter(None, cells))}))
    return roles, headers, raw


# ------------------------------------------- extraction: position of words


@dataclass
class _Token:
    text: str
    x0: float
    x1: float
    top: float
    height: float


def _lines(page) -> list[list[_Token]]:
    words = sorted(page.extract_words(), key=lambda w: (w["top"], w["x0"]))
    lines: list[list[_Token]] = []
    for w in words:
        token = _Token(clean(w["text"]), w["x0"], w["x1"], w["top"], w["bottom"] - w["top"])
        if lines and abs(lines[-1][0].top - token.top) <= 0.4 * token.height:
            lines[-1].append(token)
        else:
            lines.append([token])
    return [sorted(line, key=lambda t: t.x0) for line in lines]


def _join(tokens: list[_Token]) -> _Token:
    return _Token(
        " ".join(t.text for t in tokens), tokens[0].x0, tokens[-1].x1, tokens[0].top, max(t.height for t in tokens)
    )


def _money_token(text: str) -> bool:
    """Formatted like an amount: has a thousands or decimal separator."""
    if not re.search(r"\d[.,]\d", text):
        return False
    try:
        return parse_money(text)[0] is not None
    except ValueError:
        return False


def _phrases(line: list[_Token]) -> list[_Token]:
    """Group neighbouring words, keeping dates and amounts as their own tokens."""
    out: list[tuple[str, _Token]] = []
    i = 0
    while i < len(line):
        for size in (3, 1):
            part = line[i : i + size]
            if (
                len(part) == size
                and all(b.x0 - a.x1 < 0.6 * a.height for a, b in zip(part, part[1:], strict=False))
                and re.fullmatch(
                    r"\d{1,4}\D+\d{1,2}\D+\d{2,4}|\d{1,2}[-/ ][^\W\d_]{3,}[-/ ,]+\d{2,4}", _join(part).text
                )
                and looks_like_date(_join(part).text)
            ):
                out.append(("date", _join(part)))
                i += size
                break
        else:
            token = line[i]
            kind = "money" if _money_token(token.text) else "text"
            near = out and token.x0 - out[-1][1].x1 < 0.6 * token.height
            if near and out[-1][0] == "money" and token.text.upper() in ("CR", "DR"):
                out[-1] = ("money", _join([out[-1][1], token]))
            elif near and kind == "text" and out[-1][0] == "text":
                out[-1] = ("text", _join([out[-1][1], token]))
            else:
                out.append((kind, token))
            i += 1
    return [t for _, t in out]


def _distance(token: _Token, col: _Token) -> float:
    if token.x0 <= col.x1 and col.x0 <= token.x1:
        return 0.0
    return min(abs(token.x0 - col.x0), abs(token.x1 - col.x1), abs((token.x0 + token.x1) - (col.x0 + col.x1)) / 2)


def _from_words(pdf) -> tuple[list[str], list[str], list[RawRow]]:
    columns: list[tuple[str, _Token]] = []
    raw: list[RawRow] = []
    for page_no, page in enumerate(pdf.pages, 1):
        previous_top: float | None = None
        for line in _lines(page):
            # Header words sit closer together than columns do.
            groups: list[list[_Token]] = []
            for token in line:
                if groups and token.x0 - groups[-1][-1].x1 < 0.6 * token.height:
                    groups[-1].append(token)
                else:
                    groups.append([token])
            merged = [_join(g) for g in groups]
            found = [header_role(t.text) for t in merged]
            if is_header(found):
                columns = list(zip(found, merged, strict=False))
                previous_top = line[0].top
                continue
            if not columns:
                continue
            cells: dict[str, str] = {}
            for token in _phrases(line):
                if looks_like_date(token.text):
                    group = [c for c in columns if c[0] in ("date", "value_date")]
                elif _money_token(token.text) or token.text == "-":
                    group = [c for c in columns if c[0] in NUMERIC]
                else:
                    group = []
                    if re.fullmatch(r"\d{1,6}", token.text):  # "500" under an amount column
                        group = [c for c in columns if c[0] in NUMERIC and _distance(token, c[1]) == 0]
                    group = group or [c for c in columns if c[0] not in NUMERIC and "date" not in c[0]]
                if not group:
                    group = columns
                role = min(group, key=lambda c: _distance(token, c[1]))[0]
                cells[role] = f"{cells[role]} {token.text}" if role in cells else token.text
            text_only = not any(cells.get(r) for r in (*NUMERIC, "date"))
            if text_only:
                # A wrapped description belongs to the row above only if it touches it.
                close = previous_top is not None and (line[0].top - previous_top <= 1.8 * line[0].height)
                if not close or not raw or raw[-1].page != page_no:
                    continue
            previous_top = line[0].top
            raw.append(RawRow(page_no, cells))
    return [c[0] for c in columns], [c[1].text for c in columns], raw


# --------------------------------------------------------------- raw to rows


def _build(raw: list[RawRow], month_first: bool) -> tuple[list[Row | Marker], int | None, list[str]]:
    """Return (rows and markers in document order, closing balance, problems)."""
    items: list[Row | Marker] = []
    closing: int | None = None
    problems: list[str] = []
    drafts: list[dict] = []

    for r in raw:
        cells = r.cells
        label = " ".join(cells.get(k, "") for k in ("description", "reference", "other", "date", "misfit"))
        everything = " ".join(cells.values())
        if not everything.strip():
            continue
        day = parse_date(cells.get("date", ""), month_first)
        try:
            balance, side = parse_money(cells.get("balance", ""))
            if balance is not None and side == "DR":
                balance = -abs(balance)
            debit = parse_money(cells.get("debit", ""))[0]
            credit = parse_money(cells.get("credit", ""))[0]
            amount, amount_side = parse_money(cells.get("amount", ""))
            readable = "misfit" not in cells
        except ValueError:
            balance = debit = credit = amount = None
            amount_side, readable = "", False

        moved = any((debit, credit, amount))
        if readable and balance is not None and not moved:
            if _has(label, CLOSING):
                closing = balance
                continue
            if _has(label, OPENING):
                drafts.append({"marker": balance, "page": r.page})
                continue
        # Totals, and balances printed under the table. The balances are checked
        # against the rows in _attempt, from the text lines.
        if day is None and _has(everything, TOTAL + OPENING + CLOSING):
            continue
        if readable and day is None and balance is None and not moved:
            last = drafts[-1] if drafts else None
            if last and "marker" not in last:
                for key in ("reference", "description", "other"):
                    if cells.get(key):
                        last[key] = f"{last[key]}\n{cells[key]}".strip()
            continue
        if readable and balance is None and not moved and _has(everything, FOOTER):
            continue  # a date at the foot of the page. A line with any amount in it is never passed over
        if not readable or day is None or balance is None:
            problems.append(f"صفحة {r.page}: صف لم يُقرأ كاملاً")
            continue
        if amount is not None:
            kind = cells.get("drcr", "")
            is_debit = amount < 0 or amount_side == "DR" or _has(kind, ("dr", "d", "debit", "مدين"))
            debit, credit = (abs(amount), 0) if is_debit else (0, amount)
        drafts.append(
            {
                "page": r.page,
                "date": day,
                "debit": debit or 0,
                "credit": credit or 0,
                "balance": balance,
                "reference": cells.get("reference", ""),
                "description": cells.get("description", ""),
                "other": cells.get("other", ""),
            }
        )

    # Some statements print every debit with a minus sign.
    debits = [d["debit"] for d in drafts if d.get("debit")]
    if debits and all(v < 0 for v in debits):
        for d in drafts:
            if "debit" in d:
                d["debit"] = -d["debit"]

    number = 0
    for d in drafts:
        if "marker" in d:
            items.append(Marker(d["page"], d["marker"]))
        else:
            number += 1
            items.append(Row(number=number, **d))
    return items, closing, problems


def check_chain(items: list[Row | Marker]) -> tuple[int, list[int]]:
    """Follow the balance oldest to newest. Return (links checked, broken rows)."""
    previous: int | None = None
    checked, broken = 0, []
    last_row = 0
    for item in items:
        if isinstance(item, Marker):
            if previous is not None:
                checked += 1
                if item.balance != previous:
                    broken.append(last_row)
        else:
            if previous is not None:
                checked += 1
                if item.balance != previous + item.credit - item.debit:
                    broken.append(item.number)
            last_row = item.number
        previous = item.balance
    return checked, broken


# --------------------------------------------------------------- whole file


def _labelled_balance(lines: list[str], words: tuple[str, ...]) -> int | None:
    """A balance printed outside the table, as "label amount" on one line."""
    found = set()
    for line in lines:
        if _has(line, words):
            amounts = [t for t in line.split() if _money_token(t)]
            if len(amounts) == 1:
                value, side = parse_money(amounts[0])
                found.add(-abs(value) if side == "DR" or re.search(r"\bDR\b", line) else value)
    return found.pop() if len(found) == 1 else None


def _attempt(st: Statement, method: str, extracted, text_lines: list[str], order: str = "") -> Statement:
    roles, headers, raw = extracted
    out = Statement(path=st.path, pages=st.pages, method=method, columns=roles, headers=headers)
    if not roles:
        out.problems.append("لم يُعثر على رأس جدول فيه التاريخ والرصيد والمبالغ")
        return out
    dates = [r.cells["date"] for r in raw if looks_like_date(r.cells.get("date", ""))]
    out.date_order = date_order(dates)
    if out.date_order == "either":
        out.unsure_dates = [[d, str(parse_date(d)), str(parse_date(d, True))] for d in dict.fromkeys(dates)]
    items, closing, row_problems = _build(raw, (order if out.date_order == "either" else out.date_order) == "month")
    out.rows = [i for i in items if isinstance(i, Row)]
    out.problems += row_problems
    if not out.rows:
        out.problems.append("لا صفوف حركات مقروءة")
        return out

    has_marker = any(isinstance(i, Marker) for i in items)
    opening = _labelled_balance(text_lines, FIRST if has_marker else OPENING)
    if closing is None:
        closing = _labelled_balance(text_lines, CLOSING)

    def run(newest_first: bool):
        seq = items[::-1] if newest_first else list(items)
        if opening is not None and not isinstance(seq[0], Marker):
            seq = [Marker(1, opening), *seq]
        return *check_chain(seq), seq

    up, down = run(False), run(True)
    dates_fall = out.rows[0].date > out.rows[-1].date
    out.newest_first = len(down[1]) < len(up[1]) or (len(down[1]) == len(up[1]) and dates_fall)
    out.links_checked, out.breaks, seq = down if out.newest_first else up
    out.opening_seen = isinstance(seq[0], Marker)
    out.closing_seen = closing is not None

    if not out.links_checked:
        out.problems.append("لا يمكن فحص تسلسل الأرصدة: صف واحد بلا رصيد افتتاحي")
    if out.breaks:
        out.problems.append(f"تسلسل الأرصدة مكسور عند {len(out.breaks)} صف")
        swapped = [
            i if isinstance(i, Marker) else Row(**{**i.__dict__, "debit": i.credit, "credit": i.debit}) for i in seq
        ]
        if not check_chain(swapped)[1]:
            out.warnings.append("التسلسل يصح إن عُكس عمودا المدين والدائن")
    last = next(i for i in reversed(seq) if isinstance(i, Row))
    if closing is not None and closing != last.balance:
        out.problems.append("الرصيد الختامي المطبوع لا يساوي رصيد آخر حركة مقروءة")

    dated = sum(
        1
        for line in text_lines
        if looks_like_date(line) and any(_money_token(t) for t in line.split()) and not _has(line, OPENING + CLOSING)
    )
    if dated > len(out.rows):
        note = f"{dated - len(out.rows)} سطر فيه تاريخ ومبلغ ولم يُقرأ صفاً"
        # A verified closing balance already proves that no row was lost.
        proven = closing is not None and not out.breaks and out.opening_seen
        (out.warnings if proven else out.problems).append(note)
    if not out.opening_seen:
        out.warnings.append("لا رصيد افتتاحي مقروء: مبلغ أقدم حركة غير مفحوص")
    if not out.closing_seen:
        out.warnings.append("لا رصيد ختامي مقروء للمقارنة")
    return out


def read_statement(path: Path, order: str = "") -> Statement:
    """`order` is "day" or "month": what comes first in dates that can be read both ways."""
    st = Statement(path=path)
    try:
        pdf = pdfplumber.open(path)
    except PdfminerException as exc:
        locked = "Password" in repr(exc)
        st.problems.append("الملف محمي بكلمة سر" if locked else "الملف ليس PDF صالحاً")
        return st
    with pdf:
        st.pages = len(pdf.pages)
        text_lines: list[str] = []
        for number, page in enumerate(pdf.pages, 1):
            _single_letters(page)
            text = page.extract_text() or ""
            if len(text.strip()) < 20 and (page.images or not text.strip()):
                st.pages_without_text.append(number)
            if text.count("(cid:") * 5 > len(text) * 0.1:
                st.problems.append(f"صفحة {number}: طبقة النص موجودة لكنها غير قابلة للقراءة")
            text_lines += [clean(line) for line in text.split("\n")]
        if len(st.pages_without_text) == st.pages:
            st.problems = ["لا طبقة نصية: الملف صور ممسوحة"]
            return st
        if st.pages_without_text:
            st.problems.append(f"{len(st.pages_without_text)} صفحة بلا طبقة نصية")
        if st.problems:
            return st

        attempts = [
            _attempt(st, "ruled", _from_ruled(pdf), text_lines, order),
            _attempt(st, "words", _from_words(pdf), text_lines, order),
        ]
    # The balance chain is the judge: a method that satisfies it read the file right.
    best = min(attempts, key=lambda a: (not a.ok, len(a.breaks) if a.rows else 10**9, -len(a.rows)))
    best.headers = [reading_order(h) for h in best.headers]
    best.rows = [
        replace(r, **{k: reading_order(getattr(r, k)) for k in ("reference", "description", "other")})
        for r in best.rows
    ]
    return best


def find_statements(folder: Path) -> list[Path]:
    return sorted(p for p in folder.glob("*") if p.suffix.lower() == ".pdf")


def merge_rows(statements: list[Statement]) -> list[tuple[int, Row]]:
    """Rows of all statements as (statement index, row), overlaps counted once.

    Identical rows inside one file are real and stay. The same row in two files
    whose periods overlap is one transaction (R4).
    """
    seen: Counter = Counter()
    out = []
    for index, st in enumerate(statements):
        here: Counter = Counter()
        for row in st.rows:
            key = (row.date, row.debit, row.credit, row.balance, re.sub(r"\s", "", row.reference + row.description))
            here[key] += 1
            if here[key] > seen[key]:
                out.append((index, row))
        seen |= here
    return out
