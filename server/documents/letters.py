"""An official letter is sentences, not labels: who sent it is its letterhead, and whom it is about is in its middle.

What a label or the sentence itself proves is read. What is only likely, such as a sender taken from the letterhead,
is a guess: it is shown as one, and a person says whether it is right.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import fields as rules


@dataclass(frozen=True)
class Part:
    text: str
    sure: bool


SALUTATION = re.compile(r"^(?:السلام عليكم|تحي[ةه] طيب[ةه]|بعد التحي[ةه])")
CLOSING = re.compile(r"^(?:و?تفضلوا بقبول|و?تقبلوا |مع خالص|ولكم (?:خالص|جزيل|وافر))")
TITLE = re.compile(r"^(?:[إا]لى من يهمه ال[أا]مر|[إا]فاد[ةه]|تعميم|قرار|خطاب|[إا]شعار|[إا]نذار|[إا]خلاء طرف)(?!\w)")
ADDRESSEE = re.compile(r"^(?:السيد|الساد[ةه]|السيد[ةه]|سعاد[ةه]|معالي|الأخ|الأستاذ|الدكتور|[إا]لى\s*[:：])(?!\w)")
NOT_A_SENDER = re.compile(r"^(?:بسم الله|جمهوري[ةه] السودان$|المحترم|الموقر|سري|عاجل)")
LABEL = re.compile(r"^[^:：]{2,24}[:：]")
SENDER = re.compile(r"^(?:من|المرسل|الجه[ةه] المرسل[ةه]|مقدم(?:[ةه])? الطلب|مقدمه)\s*[:：]\s*(.*)$")
SUBJECT = re.compile(r"^(?:الموضوع|موضوع الخطاب|موضوع|م)\s*[:：/]\s*(.*)$")
DATE = re.compile(
    r"(?:^(?:التاريخ|الموافق|تاريخ الخطاب|حُ?رر (?:في|بتاريخ))\s*[:：]?|(?<!\w)(?:التاريخ|الموافق)\s*[:：])\s*(.*)$"
)
# An engine may write a page as one line. These begin a line of their own on a letter.
BEGINS = re.compile(
    r"\s+(?=(?:التاريخ|الموضوع|النمر[ةه]|الرقم|المرفقات|من|[إا]لى|التوقيع)\s*[:：]|السلام عليكم|تحي[ةه] طيب[ةه]"
    r"|و?تفضلوا بقبول|[إا]لى من يهمه|السيد\s*/)"
)

_WHO = r"(?:الطالب|الموظف|المتدرب|السيد|المواطن|العامل|المهندس|الدكتور|المريض|ال[أا]ستاذ)[ةه]?"
PERSON = re.compile(
    rf"(?<!\w)(?:(?:ب?[أإا]ن|[أا]نا|ب?قبول|منح|بخصوص|بش[أا]ن)\s+{_WHO}\s*/?|{_WHO}\s*/)\s*(.*)$"
    r"|^(?:الاسم|اسم الطالب[ةه]?|اسم الموظف[ةه]?|مقدم(?:[ةه])? الطلب)\s*[:：]\s*(.*)$"
)
# After "السيد/" these are an office, not a name.
OFFICE = set(
    "مدير مديرة عميد عميدة رئيس رئيسة مسجل وزير وكيل أمين مشرف مسؤول قنصل سفير قاضي المدير العميد الرئيس".split()
)
AFTER_A_NAME = set(
    "مقيد مقيدة مسجل مسجلة منتظم منتظمة يعمل تعمل يدرس تدرس يستحق تستحق قد وقد حامل حاملة يحمل تحمل الذي التي المذكور "
    "المذكورة أعلاه أدناه إجازة لمدة اعتباراً اعتبارا من في إلى على عن مع رقم الرقم وهو وهي هو هي كان كانت تخرج تخرجت "
    "التحق التحقت طالب طالبة موظف موظفة حضر حضرت سدد سددت أكمل أكملت أنهى أنهت اجتاز اجتازت لديه لديها لدينا بناء "
    "بناءً بموجب حسب ابتداء ابتداءً منذ حتى المستوى قسم كلية بتاريخ سوداني سودانية السوداني السودانية المحترم".split()
)
PLACE = re.compile(r"ب(?:ال|كلي|جامع|قسم|وظيف|شرك|معهد|مدرس|مستشف|[إا]دار)")
LONGEST = 4  # names. More than that with nothing to end them, and the sentence has gone on


def _name(text: str) -> Part | None:
    found: list[str] = []
    sure = True
    for word in re.findall(r"[^\W\d_]+|\S", re.sub(r"[\u064b-\u065f\u0640]", "", text)):
        if not word[0].isalpha() or word in AFTER_A_NAME or (found and word in OFFICE) or PLACE.match(word):
            break
        found.append(word)
        if len([w for w in found if w not in ("عبد", "أبو", "ابو")]) > LONGEST:
            found.pop()
            sure = False
            break
    if len(found) < 2 or found[0] in OFFICE:
        return None
    return Part(" ".join(found), sure)


def lines(text: str) -> list[str]:
    from reading.labels import lines_of

    return [line for raw in lines_of(text) for line in (x.strip() for x in BEGINS.sub("\n", raw).split("\n")) if line]


def _after(pattern: re.Pattern, rows: list[str]) -> list[str]:
    """What follows a label, on its line or alone on the next."""
    out = []
    for n, row in enumerate(rows):
        if m := pattern.search(row):
            out.append(m[1].strip() or (rows[n + 1] if n + 1 < len(rows) and not LABEL.match(rows[n + 1]) else ""))
    return [x for x in out if x]


def _letterhead(rows: list[str]) -> str:
    found: list[str] = []
    for row in rows[:8]:
        if NOT_A_SENDER.match(row):
            continue
        if (
            len(row) > 70
            or any(p.match(row) for p in (SALUTATION, CLOSING, TITLE, ADDRESSEE, LABEL, SUBJECT))
            or rules.as_date(row)
        ):
            break
        found.append(row)
    return "، ".join(found[:3])


def read(text: str) -> dict[str, Part]:
    rows = lines(text)
    out: dict[str, Part] = {}
    top = next((n for n, row in enumerate(rows) if SALUTATION.match(row)), 12)
    if named := _after(SENDER, rows[:top]) or _after(SENDER, rows[-4:]):
        out["sender"] = Part(named[0], True)
    elif head := _letterhead(rows):
        out["sender"] = Part(head, False)

    dates = _after(DATE, rows)
    if good := next((d for d in dates if rules.as_date(d)), dates[0] if dates else ""):
        out["date"] = Part(good, True)
    elif row := next((r for r in [*rows[:8], *rows[-4:]] if len(r) <= 60 and rules.as_date(r)), ""):
        out["date"] = Part(row, False)

    if subjects := _after(SUBJECT, rows):
        out["subject"] = Part(subjects[0], len(subjects[0]) <= 90)  # a longer one has run into the letter
    elif title := next((r for r in rows[:12] if TITLE.match(r) and len(r) <= 60), ""):
        out["subject"] = Part(title, False)

    people = [p for row in rows if (m := PERSON.search(row)) and (p := _name(m[1] or m[2] or ""))]
    if people:
        # The fullest: a subject line often has the short form of the name.
        first = people[0]
        out["name"] = max(
            (p for p in people if p.sure and p.text.startswith(first.text)), key=lambda p: len(p.text), default=first
        )
    return out


def signs(text: str) -> int:
    """How it opens and how it ends. Forms and receipts do neither."""
    rows = lines(text)
    return sum(any(p.match(row) for row in rows) for p in (SALUTATION, CLOSING))
