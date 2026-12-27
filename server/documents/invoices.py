"""Who sent an invoice, when no label says it: the name printed at its top. Always a guess for a person to look at."""

from __future__ import annotations

import re

from payments.parsers.pdf import fold
from reading.labels import lines_of

from . import fields as rules
from .letters import ADDRESSEE, LABEL, NOT_A_SENDER
from .ready import KNOWN_LABELS

TITLE = re.compile(r"^(?=.{,40}$).*?(?<!\w)(?:فاتور[ةه]|invoice)(?!\w)|^(?:فاتور[ةه]|invoice)(?!\w)", re.I)
CUSTOMER = re.compile(r"^(?:المطلوب من|العميل|الزبون|المشتري|bill to|customer)(?!\w)", re.I)
CONTACT = re.compile(  # stands beside the name in a letterhead, before it or after
    r"^(?:هاتف|الهاتف|تلفون|ت|جوال|موبايل|فاكس|س\.? ?ت|ص\.? ?ب|السجل التجاري|الرقم الضريبي|العنوان|tel|phone|mobile|fax"
    r"|e-?mail|www)(?!\w)",
    re.I,
)
BUSINESS = re.compile(
    r"(?<!\w)(?:ال)?(?:شرك[ةه]|مؤسس[ةه]|مكتب[ةه]?|محل(?:ات)?|معرض|مركز|مصنع|مجموع[ةه]|مستودع|صيدلي[ةه]|مطبع[ةه]|ورش[ةه]"
    r"|متجر|أسواق|اسواق|مخبز|مطعم|فندق|وكال[ةه]|مستشف[ىي]|مشف[ىي])(?!\w)|\b(?:co|ltd|llc|company|store|group)\b",
    re.I,
)
HEADS = {fold(w) for w in (*KNOWN_LABELS, "الصنف", "الكمية", "العدد", "السعر", "سعر الوحدة", "الإجمالي", "بيان", "م")}
TOP, LETTERHEAD, LONGEST = 8, 14, 70  # lines the name is looked for in, and the word "invoice"


def supplier(text: str) -> str:
    """The first name on the page. After the word "invoice" comes the customer as often, so there it must be a
    business by its own words."""
    rows = [row for row in (r.strip() for r in lines_of(text)) if row]
    if not any(TITLE.match(row) for row in rows[:LETTERHEAD]):
        return ""  # a second page, or a paper of another kind
    titled = False
    for row in rows[:TOP]:
        if TITLE.match(row):
            titled = True
        elif NOT_A_SENDER.match(row) or CONTACT.match(row) or sum(c.isalpha() for c in row) < 3:
            continue
        elif (
            len(row) > LONGEST
            or fold(row) in HEADS
            or any(p.match(row) for p in (LABEL, ADDRESSEE, CUSTOMER))
            or rules.as_date(row)
            or (titled and not BUSINESS.search(row))
        ):
            return ""
        else:
            return row
    return ""
