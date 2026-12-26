"""Whose document is it? Approved documents of one person come together in one file.

Certain, and filed at once: the same national, student or employee number, or the same phone and name, with nothing
that says otherwise. Anything less is a suggestion, and a person says yes or no: two people may share a name, and a
family may share a phone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from django.db import transaction
from django.db.models import Q

from core.auth import Actor
from core.errors import ApiError
from core.journal import audit, lock
from core.models import has_feature
from core.tenancy import current_tenant_id
from core.text import latin_digits
from payments.parsers.pdf import fold

from . import work
from .models import Document, ExtractionRecord, FieldValue, Identifier, Subject
from .ready import READY

NUMBERS = {"national_id": "الرقم الوطني", "student_id": "الرقم الجامعي", "employee_id": "الرقم الوظيفي",
           "phone": "رقم الهاتف"}  # fmt: skip
STRONG = set(NUMBERS) - {"phone"}
F = Document.Filing
MOST_FOUND = 20


def _words() -> dict[str, str]:
    """What the ready types call a name and each number, so that a type the organisation made itself is understood."""
    fields = [f for t in READY.values() for f in t["fields"] if f["key"] in {"name", *NUMBERS}]
    return {fold(word): f["key"] for f in fields for word in f["words"]}


WORDS = _words()


def name_key(name: str) -> str:
    """Written one way: with or without hamza, "عبد الله" or "عبدالله"."""
    text = re.sub(r"[^\w\s]", " ", fold(name))
    return re.sub(r"\s+", " ", re.sub(r"\b(عبد|ابو|ابن) ", r"\1", text)).strip()[:200]


def same_name(a: str, b: str) -> bool:
    """Two keys that may be one person: equal, or one goes on to the grandfather where the other stopped."""
    short, long = sorted((a.split(), b.split()), key=len)
    return bool(short) and (short == long or (len(short) >= 2 and long[: len(short)] == short))


def number_key(kind: str, value: str) -> str:
    text = re.sub(r"[\W_]", "", latin_digits(value)).casefold()
    if kind == "phone":
        text = re.sub(r"\D", "", text)
        return text[-9:] if len(text) >= 7 else ""  # with or without the country and the zero
    return text[:80] if len(text) >= 3 else ""


def about(record: ExtractionRecord) -> tuple[bool, str, dict[str, str]]:
    """(is it about a person at all?, the name in it, its numbers). A plain text says nothing by itself."""
    kinds, name, numbers = set(), "", {}
    if record.template_version is None:
        return True, "", {}
    for v in record.fields.all():
        kind = v.key if v.key in {"name", *NUMBERS} else WORDS.get(fold(v.label))
        if kind is None or v.type == "items":
            continue
        kinds.add(kind)
        if kind == "name":
            name = name or v.value.strip()[:200]
        elif key := number_key(kind, v.value):
            numbers.setdefault(kind, key)
    return bool(kinds), name, numbers


@dataclass(frozen=True)
class Found:
    subject: Subject
    by: str  # what they share: "name", or a number's kind
    certain: bool


def numbers_of(subjects) -> dict:
    """{subject id: {kind: the values in its documents}}"""
    out: dict = {}
    rows = Identifier.objects.filter(document__subject__in=subjects)
    for subject, kind, value in rows.values_list("document__subject", "kind", "value"):
        out.setdefault(subject, {}).setdefault(kind, set()).add(value)
    return out


def matches(name: str, numbers: dict[str, str]) -> list[Found]:
    key = name_key(name)
    shared, alike = Q(pk__in=[]), Q(pk__in=[])
    for kind, value in numbers.items():
        shared |= Q(documents__identifiers__kind=kind, documents__identifiers__value=value)
    if key:
        alike = Q(name_key=key)
        if len(first := key.split()[:2]) == 2:
            alike |= Q(name_key=" ".join(first)) | Q(name_key__startswith=" ".join(first) + " ")
    used = Subject.objects.filter(documents__isnull=False)
    rows = {s.id: s for q in (shared, alike) for s in used.filter(q).distinct()[:MOST_FOUND]}
    have, out = numbers_of(rows), []
    for subject in rows.values():
        theirs = have.get(subject.id, {})
        same = [k for k in NUMBERS if k in numbers and numbers[k] in theirs.get(k, ())]
        differs = any(k in theirs and numbers[k] not in theirs[k] for k in STRONG & set(numbers))
        named = same_name(key, subject.name_key)
        if not same and (differs or not named):
            continue  # someone else of the same name
        certain = not differs and (named if key else bool(STRONG & set(same))) and bool(same)
        out.append(Found(subject, same[0] if same else "name", certain))
    return sorted(out, key=lambda f: (not f.certain, f.by == "name", f.subject.id))


def open_file(actor: Actor | None, name: str) -> Subject:
    subject = Subject(name=name, name_key=name_key(name), created_by=actor and actor.user)
    subject.save()
    audit("subject.created", subject, actor=actor)
    return subject


def _put(actor, document: Document, filing: str, subject: Subject | None, by: str) -> None:
    before = {"filing": document.filing, "subject": str(document.subject_id or "")}
    document.filing, document.subject = filing, subject
    document.save(update_fields=["filing", "subject"])
    work.log(document, "document.filed", actor, by=by, before=before, subject=str(subject.id) if subject else "")


def approved(actor: Actor, record: ExtractionRecord) -> None:
    """Called as the record is approved, inside its transaction."""
    document = record.document
    if work.personal():  # their own papers. Nothing about them outlives the document
        return
    person, name, numbers = about(record)
    if not person:
        return _put(actor, document, F.NONE, None, "type")
    lock("filing")  # two papers of one new person, approved at the same moment, make one file
    for kind, value in numbers.items():
        Identifier(document=document, kind=kind, value=value).save()
    found = matches(name, numbers)
    certain = [f for f in found if f.certain]
    if len(certain) == 1:
        _put(actor, document, F.FILED, certain[0].subject, certain[0].by)
    elif not found and name_key(name):
        _put(actor, document, F.FILED, open_file(actor, name), "new")


def by_hand(actor: Actor, document_id, *, subject_id=None, name="", none=False) -> Document:
    """A person says whose it is, or that it is about no person. What was filed wrong is moved the same way."""
    with transaction.atomic():
        rows = Document.objects.select_for_update(of=("self",)).filter(id=document_id, record__status="approved")
        document = rows.first()
        if document is None or work.personal():
            raise work.missing()
        lock("filing")
        if none:
            _put(actor, document, F.NONE, None, "person")
            return document
        if subject_id:
            subject = Subject.objects.filter(id=subject_id).first()
            if subject is None:
                raise work.missing()
        elif name_key(name):
            subject = open_file(actor, name.strip()[:200])
        else:
            raise ApiError("name_required", "اكتب اسم صاحب الملف.")
        _put(actor, document, F.FILED, subject, "person")
    return document


def rename(actor: Actor, subject_id, name: str) -> Subject:
    if not name_key(name):
        raise ApiError("name_required", "اكتب اسم صاحب الملف.")
    with transaction.atomic():
        subject = Subject.objects.select_for_update().filter(id=subject_id).first()
        if subject is None:
            raise work.missing()
        before, subject.name, subject.name_key = subject.name, name.strip()[:200], name_key(name)
        subject.save(update_fields=["name", "name_key"])
        audit("subject.renamed", subject, actor=actor, data={"before": before})
    return subject


# ------------------------------------------------------------------ payments


def _claims():
    from payments.models import PaymentClaim

    return PaymentClaim.objects.select_related("payer").order_by("-number")


def _claim(c) -> dict:
    return {"id": str(c.id), "number": c.number, "amount": c.amount, "currency": c.currency, "status": c.status,
            "paid_on": c.paid_on, "reference": c.reference}  # fmt: skip


def sees_payments(actor: Actor) -> bool:
    from core.auth import READERS

    return actor.role in READERS and has_feature(current_tenant_id(), "payments")


def payment_of(record: ExtractionRecord) -> dict | None:
    """A transfer receipt and the payment it is the paper of: they share the transaction number. {} when none does."""
    from payments.statements import reference_key

    if record.document.template is None or record.document.template.ready != "receipt":
        return None
    reference = next((v.value for v in record.fields.all() if v.key == "reference"), "")
    key = reference_key(reference)
    found = _claims().filter(reference_key=key).exclude(status__in=("rejected", "reversed")).first() if key else None
    return _claim(found) if found else {}


def payments_of(subject: Subject) -> list[dict]:
    """Payments of the payer registered with this person's own number, when the names agree too."""
    values = {v for k, vs in numbers_of([subject.id]).get(subject.id, {}).items() if k in STRONG for v in vs}
    written = FieldValue.objects.filter(record__document__subject=subject, key__in=STRONG).exclude(value="")
    values |= set(written.values_list("value", flat=True))  # "A-15" as the payers' list has it
    rows = _claims().filter(payer__external_id__in=values) if values else []
    return [_claim(c) for c in list(rows[:50]) if same_name(name_key(c.payer.name), subject.name_key)]
