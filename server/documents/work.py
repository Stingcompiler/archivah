"""Batches, documents, reviewing and approving. Every change goes through here."""

from __future__ import annotations

import uuid
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from core import jobs
from core.auth import WRITERS, Actor
from core.errors import ApiError
from core.events import emit
from core.invariants import halted
from core.journal import audit, lock, record_change
from core.models import FileObject, Tenant, tenant_settings
from core.tenancy import current_tenant_id

from . import fields as rules
from . import processing
from .models import Batch, BatchLease, Document, ExtractionRecord, ExtractionTemplate, Page, TemplateField

R = ExtractionRecord.Status
MOST_LEASES = 50


def missing():
    return ApiError("not_found", "العنصر غير موجود.", 404)


def personal() -> bool:
    return Tenant.objects.get(id=current_tenant_id()).kind == Tenant.Kind.INDIVIDUAL


def credit():
    from accounts import credit  # the accounts unit is built on this one

    return credit


def log(entity, action: str, actor: Actor | None = None, **data) -> None:
    """The audit entry, and the change that devices fetch."""
    audit(action, entity, actor=actor, version=getattr(entity, "version", None), data=data)
    document = entity.document if isinstance(entity, ExtractionRecord) else entity
    if isinstance(document, Document):
        record_change(document, f"batch:{document.batch_id}")


# ----------------------------------------------------------------- templates


def save_template(actor: Actor, name: str, wanted: list[dict], *, template=None, ready="", sample=None):
    """Editing writes a new version of the fields. Records read before keep theirs (WORK_ORDER 7.2)."""
    with transaction.atomic():
        if template is None:
            template = ExtractionTemplate(name=name, ready=ready, created_by=actor and actor.user, version=1)
        else:
            template = ExtractionTemplate.objects.select_for_update().get(id=template.id)
            template.name, template.version = name, template.version + 1
        if sample:
            template.sample = sample
        template.save()
        for position, field in enumerate(wanted, 1):
            TemplateField(template=template, template_version=template.version, position=position, **field).save()
        audit("template.saved", template, actor=actor, version=template.version)
    return template


# ----------------------------------------------------- batches and documents


def progress(batches):
    record = "documents__record__status"
    return batches.annotate(
        documents_total=Count("documents"),
        reading=Count("documents", filter=Q(documents__status=Document.Status.UPLOADED)),
        to_review=Count("documents", filter=Q(**{record: R.NEEDS_REVIEW})),
        approved=Count("documents", filter=Q(**{record: R.APPROVED})),
        rejected=Count("documents", filter=Q(**{record: R.REJECTED})),
    )


def add_document(actor: Actor, batch_id, sources: list[FileObject], *, split=False, external_ref="", **known):
    """`split`: every page is a document of its own, as when a stack of forms is scanned into one PDF."""
    pages = [(file, inside) for file in sources for inside in processing.pages_of(file)]
    if not pages or len(pages) > processing.MAX_PAGES:
        raise ApiError("too_many_pages", f"الحد الأقصى {processing.MAX_PAGES} صفحة في المرة الواحدة.")
    with transaction.atomic():
        batch = Batch.objects.select_for_update().filter(id=batch_id).first()  # one at a time: the numbers follow
        if batch is None:
            raise missing()
        if batch.status != Batch.Status.OPEN:
            raise ApiError("batch_completed", "أُنهيت هذه الدفعة. افتح دفعة جديدة.", 409)
        number = batch.documents.aggregate(last=Max("number"))["last"] or 0
        made = []
        for group in [[p] for p in pages] if split else [pages]:
            number += 1
            document = Document(batch=batch, template=batch.template, number=number, external_ref=external_ref,
                                created_by=actor.user if actor else None, **known)  # fmt: skip
            known.pop("id", None)  # the device names the first one; the rest are made here
            document.save(force_insert=True)
            for i, (file, inside) in enumerate(group, 1):
                Page(document=document, number=i, source=file, source_page=inside).save()
            log(document, "document.added", actor)
            if personal():
                credit().spend(len(group), document.id)
            jobs.enqueue("document.read", document.id)
            made.append(document)
    return made


def complete(actor: Actor, batch_id) -> Batch:
    with transaction.atomic():
        batch = Batch.objects.select_for_update().filter(id=batch_id, status=Batch.Status.OPEN).first()
        if batch is None:
            raise missing()
        counts = progress(Batch.objects.filter(id=batch.id)).get()
        if counts.reading or counts.to_review:
            raise ApiError("batch_unfinished", "في الدفعة مستندات لم تُراجع بعد.", 409)
        batch.status, batch.completed_at = Batch.Status.COMPLETED, timezone.now()
        batch.save(update_fields=["status", "completed_at"])
        audit("batch.completed", batch, actor=actor)
        emit("batch.completed", {"batch_id": str(batch.id), "name": batch.name, "approved": counts.approved,
                                 "rejected": counts.rejected})  # fmt: skip
    return batch


# -------------------------------------------------------------------- leases


def active(record_id):
    return (
        BatchLease.objects.select_related("user")
        .filter(record=record_id, released_at=None, expires_at__gt=timezone.now(), device__revoked_at=None)
        .first()
    )


def _release_ended() -> None:
    """Out of time, or held by a device that signed out or was revoked."""
    ended = Q(expires_at__lte=timezone.now()) | Q(device__revoked_at__isnull=False)
    BatchLease.objects.filter(ended, released_at=None).update(released_at=timezone.now())


def lease(actor: Actor, *, batch_id=None, record_id=None, count: int = 1) -> list[ExtractionRecord]:
    """Take records nobody else holds, the flagged ones first. Asking again extends what this device holds."""
    until = timezone.now() + timedelta(hours=tenant_settings().lease_hours)
    with transaction.atomic():
        lock("leases")
        _release_ended()
        rows = ExtractionRecord.objects.select_related("document").filter(status=R.NEEDS_REVIEW)
        rows = rows.filter(id=record_id) if record_id else rows.filter(document__batch=batch_id)
        mine = Q(leases__released_at=None, leases__device=actor.device)
        held = BatchLease.objects.filter(released_at=None).values("record")
        taken = list(rows.filter(mine).distinct())
        free = rows.exclude(id__in=held).annotate(flagged=Count("fields", filter=~Q(fields__flag="")))
        for record in free.order_by("-flagged", "document__number")[: max(0, min(count, MOST_LEASES) - len(taken))]:
            BatchLease(record=record, user=actor.user, device=actor.device, expires_at=until).save()
            taken.append(record)
        BatchLease.objects.filter(released_at=None, record__in=taken).update(expires_at=until)
        for record in taken:
            log(record, "record.leased", actor)
        if record_id and not taken:
            other = active(record_id)
            if other is None:
                raise missing()
            raise ApiError("leased", f"السجل محجوز الآن لدى {other.user.name}.", 409)
    return taken


def release(actor: Actor, batch_id) -> int:
    """Give back every record of a batch that this device holds."""
    with transaction.atomic():
        held = BatchLease.objects.select_related("record__document").filter(
            record__document__batch=batch_id, device=actor.device, released_at=None
        )
        rows = list(held)
        held.update(released_at=timezone.now())
        for row in rows:
            log(row.record, "record.released", actor)
    return len(rows)


# ----------------------------------------------------------------- reviewing


def review(actor: Actor, document_id, seen: dict[str, dict], *, decision="", note="") -> tuple:
    """Correct values, and approve or reject. Returns (document, {field: (mine, server)} for the user to choose).

    `seen` is {key: {"from": what the reviewer saw, "to": what they want}}. A field someone else changed
    meanwhile is never overwritten, and then nothing is approved. Approving names every field, changed or
    not: a person approves what they saw.
    """
    if actor.role not in WRITERS:
        raise ApiError("permission_denied", "لا تسمح صلاحيتك بهذا الفعل.", 403)
    if decision == R.APPROVED and halted():
        raise ApiError("halted", "الاعتماد موقوف: وجد الفحص الدوري خللاً في البيانات. تواصل مع الدعم.", 503)
    with transaction.atomic():
        record = lock_record(document_id)
        holder = active(record.id)
        if holder and holder.user_id != actor.user.id:
            # A late correction from someone who held it before is still welcome (A6). The person counts and not
            # the device: signing in again on the same phone makes a new one.
            if not BatchLease.objects.filter(record=record, user=actor.user).exists():
                raise ApiError("leased", f"السجل محجوز الآن لدى {holder.user.name}.", 409)
        values = {v.key: v for v in record.fields.all()}
        if not set(seen) <= set(values) or (decision == R.APPROVED and set(seen) != set(values)):
            raise ApiError("invalid", "حقول السجل ناقصة أو زائدة.")
        differs, before = {}, {}
        for key, change in seen.items():
            row = values[key]
            wanted = rules.normal(row.type, change["to"])
            if wanted == row.value:
                continue
            if record.status != R.NEEDS_REVIEW or row.value != rules.normal(row.type, change["from"]):
                differs[key] = (wanted, row.value)
                continue
            before[key], row.value = row.value, wanted
        if record.status != R.NEEDS_REVIEW:
            if not differs and decision and decision != record.status:
                raise ApiError("record_closed", "اتُّخذ قرار في هذا السجل من قبل.", 409)
        elif before or (decision and not differs):
            _write(actor, record, values, before, "" if differs else decision, note)
    return record.document, differs


def lock_record(document_id) -> ExtractionRecord:
    rows = ExtractionRecord.objects.select_for_update(of=("self",)).select_related(
        "document__batch", "document__template"
    )
    record = rows.filter(document=document_id).first()
    if record is None:
        raise missing()
    return record


def set_type(actor: Actor, document_id, choice: str) -> Document:
    """Another type for a document of a mixed batch: a template's id, "ready:<key>", or "text".

    Its pages are not read again. What was typed stays where the new type has the same field, and what the first
    type read goes to the log, which nothing erases (I9).
    """
    from core.conflicts import supersede

    from . import types
    from .ready import READY

    with transaction.atomic():
        record = lock_record(document_id)
        document = record.document
        if record.status != R.NEEDS_REVIEW:
            raise ApiError("record_closed", "اتُّخذ قرار في هذا السجل من قبل.", 409)
        if document.batch.mode != Batch.Mode.MIXED:
            raise ApiError("type_fixed", "نوع مستندات هذه الدفعة ثابت.", 409)
        holder = active(record.id)
        if holder and holder.user_id != actor.user.id:
            raise ApiError("leased", f"السجل محجوز الآن لدى {holder.user.name}.", 409)
        kind, _, key = choice.partition(":")
        if choice == "text":
            template = None
        elif kind == "ready" and key in READY and types.on_offer(key):
            template = types.adopt(key, actor)
        else:
            template = ExtractionTemplate.objects.filter(id=as_uuid(choice), active=True).first()
            if template is None:
                raise missing()
        if template and template.id == document.template_id:
            return document
        old = list(record.fields.all())
        typed = {v.key: v.value for v in old if v.value != rules.normal(v.type, v.read_value)}
        texts = [(p.text, p.second_text) for p in document.pages.all()]
        supersede(actor, document)
        record.fields.all().delete()
        document.template = template
        document.save(update_fields=["template"])
        record.template_version, values = processing.values_of(template, texts)
        record.version += 1
        record.save()
        for value in values:
            value.record = record
            if value.key in typed:
                value.value, value.flag = rules.normal(value.type, typed[value.key]), ""
            value.save()
        kept = {} if personal() else {v.key: [v.read_value, v.value] for v in old}
        log(record, "record.retyped", actor, before=kept)
    return document


def as_uuid(text: str):
    try:
        return uuid.UUID(text)
    except ValueError:
        return None


def inbox(actor: Actor) -> Batch:
    """Where papers go when nobody sorted them: one mixed batch for each day, while it is open."""
    name = f"وارد {timezone.localdate().isoformat()}"
    with transaction.atomic():
        lock("inbox")
        batch = Batch.objects.filter(name=name, mode=Batch.Mode.MIXED, status=Batch.Status.OPEN).first()
        if batch is None:
            batch = Batch(name=name, mode=Batch.Mode.MIXED, created_by=actor.user)
            batch.save()
            audit("batch.created", batch, actor=actor)
    return batch


def write_field(actor: Actor, record: ExtractionRecord, key: str, value: str) -> None:
    """After a conflict: the user chose their own value over the newer one."""
    values = {v.key: v for v in record.fields.all()}
    before = {key: values[key].value}
    values[key].value = value
    _write(actor, record, values, before, "", "")


def _wanted(record: ExtractionRecord) -> list[TemplateField]:
    template = record.document.template_id
    return list(TemplateField.objects.filter(template=template, template_version=record.template_version))


def _write(actor, record, values, before, decision, note) -> None:
    if decision == R.APPROVED and not any(row.value.strip() for row in values.values()):
        # Nobody would ever find it: the archive searches what is written.
        raise ApiError("empty_record", "السجل فارغ. اكتب ما في المستند، أو سطراً يصفه، ثم اعتمده.")
    if record.template_version:
        broken = rules.flags(_wanted(record), {k: v.value for k, v in values.items()})
        for key, row in values.items():
            # A person has seen the value: what stays flagged is only what still breaks a rule.
            seen = key in before or decision == R.APPROVED
            row.flag = broken.get(key, "" if seen or row.flag in ("rule", "sum") else row.flag)
        if decision == R.APPROVED and broken and not note:
            names = "، ".join(values[k].label for k in list(broken)[:3])
            raise ApiError("reason_required", f"راجع هذه الحقول أو اكتب سبب اعتمادها كما هي: {names}.")
    elif decision == R.APPROVED or before:
        for key, row in values.items():
            row.flag = "" if key in before or decision == R.APPROVED else row.flag
    if decision == R.REJECTED and not note:
        raise ApiError("reason_required", "اكتب سبب الرفض.")
    for row in values.values():
        row.save(update_fields=["value", "flag"])
    record.version += 1
    if decision:
        record.status, record.note = decision, note
        record.decided_by, record.decided_at = actor.user, timezone.now()
        BatchLease.objects.filter(record=record, released_at=None).update(released_at=timezone.now())
    record.save()
    if decision == R.APPROVED:
        from . import filing

        filing.approved(actor, record)
    if personal():  # their documents are deleted for good, and the log never is: it keeps no content of theirs
        before, note = sorted(before), ""
    log(record, f"record.{decision or 'corrected'}", actor, before=before, note=note)
    if decision == R.APPROVED:
        emit("record.approved", describe_approved(record))


def describe_approved(record: ExtractionRecord) -> dict:
    """What leaves the platform (I8)."""
    if record.status != R.APPROVED:
        raise AssertionError("only approved records leave")
    document = record.document
    return {
        "record_id": str(record.id),
        "batch_id": str(document.batch_id),
        "document_number": document.number,
        "external_ref": document.external_ref,
        "approved_at": record.decided_at.isoformat(),
        "values": {v.key: rules.items(v.value) if v.type == "items" else v.value for v in record.fields.all()},
    }


def set_reference(actor: Actor, record_id, reference: str) -> ExtractionRecord:
    """Ties an archived record to the client system's own (WORK_ORDER 7.3)."""
    with transaction.atomic():
        record = ExtractionRecord.objects.select_related("document").filter(id=record_id, status=R.APPROVED).first()
        if record is None:
            raise missing()
        document = record.document
        before, document.external_ref = document.external_ref, reference
        document.save(update_fields=["external_ref"])
        log(document, "document.linked", actor, before=before)
    return record
