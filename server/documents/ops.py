"""Capturing and reviewing on a device, with or without a network (ARCHITECTURE 4.1)."""

from rest_framework import serializers

from core import files
from core.auth import READERS, WRITERS, Actor
from core.conflicts import Target, open_conflict, payload, targets
from core.errors import ApiError
from core.models import has_feature
from core.sync import Conflicted, EntityKind, Op, Rejected, Uuid7Field, registry

from . import work
from .models import Document


def describe(document: Document) -> dict:
    record = getattr(document, "record", None)
    held = next((x for x in record.leases.all() if x.released_at is None), None) if record else None
    return {
        "id": str(document.id),
        "batch_id": str(document.batch_id),
        "number": document.number,
        "template": document.template and {"id": str(document.template_id), "name": document.template.name},
        "status": record.status if record else "reading",
        "external_ref": document.external_ref,
        "pages": [
            {"number": p.number, "file_id": str(p.image_id) if p.image_id else None, "problem": p.problem}
            for p in document.pages.all()
        ],
        "record": record
        and {
            "id": str(record.id),
            "version": record.version,
            "template_version": record.template_version,
            "note": record.note,
            "lease": held
            and {"device_id": str(held.device_id), "user": held.user.name, "expires_at": held.expires_at.isoformat()},
            "fields": [
                {
                    "key": v.key, "label": v.label, "type": v.type, "value": v.value, "read_value": v.read_value,
                    "second_value": v.second_value, "flag": v.flag, "page": v.page, "box": v.box,
                }
                for v in record.fields.all()
            ],
        },
    }  # fmt: skip


def full(rows):
    return rows.select_related("record", "template").prefetch_related("pages", "record__fields", "record__leases__user")


def _batch_scope(actor: Actor, batch_id: str) -> str:
    if actor.role not in WRITERS | READERS or not has_feature(actor.tenant.id, "documents"):
        raise ApiError("permission_denied", "لا تسمح صلاحيتك بهذا الفعل.", 403)
    return f"batch:{batch_id}"  # the change log itself is limited to this organisation


registry.kinds["document"] = EntityKind(
    find=lambda document_id: full(Document.objects.filter(id=document_id)).first(),
    serialize=describe,
    scope=lambda d: f"batch:{d.batch_id}",
)
registry.scopes["batch:*"] = _batch_scope


def _allowed(actor: Actor) -> None:
    if actor.role not in WRITERS or not has_feature(actor.tenant.id, "documents"):
        raise Rejected("permission_denied", "لا تسمح صلاحيتك بهذا الفعل.")


class CreatePayload(serializers.Serializer):
    batch_id = serializers.UUIDField()
    captures = serializers.ListField(child=Uuid7Field(), min_length=1, max_length=50)
    split = serializers.BooleanField(default=False)


@registry.op("document.create", "document")
def create(actor: Actor, op: Op):
    _allowed(actor)
    data = payload(CreatePayload, op)
    if Document.unscoped.filter(id=op.entity_id).exists():
        raise Rejected("id_taken", "المعرّف مستخدم من قبل.")
    sources = [files.upload_by_key(actor, key) for key in data["captures"]]
    if None in sources:
        raise Rejected("picture_missing", "لم تصل كل صور المستند. صوّره من جديد.")
    if any(s.purpose != files.DOCUMENT for s in sources):
        raise Rejected("invalid_payload", "محتوى العملية غير صحيح.")
    try:
        made = work.add_document(actor, data["batch_id"], sources, split=data["split"], id=op.entity_id,
                                 created_at_device=op.created_at_device)  # fmt: skip
    except ApiError as why:
        raise Rejected(why.code, why.message_ar) from why
    made[0].version = 1  # what the sync remembers about the operation
    return made[0]


class ChangeData(serializers.Serializer):
    def to_internal_value(self, data):
        if not isinstance(data, dict) or set(data) != {"from", "to"}:
            raise serializers.ValidationError("from, to")
        if not all(isinstance(v, str) and len(v) <= 20_000 for v in data.values()):
            raise serializers.ValidationError("text")
        return data


class ReviewPayload(serializers.Serializer):
    fields_seen = serializers.DictField(child=ChangeData(), default=dict)
    decision = serializers.ChoiceField(["", "approved", "rejected"], default="")
    note = serializers.CharField(max_length=300, allow_blank=True, default="")


@registry.op("document.review", "document")
def review(actor: Actor, op: Op):
    _allowed(actor)
    data = payload(ReviewPayload, op)
    try:
        document, differs = work.review(
            actor, op.entity_id, data["fields_seen"], decision=data["decision"], note=data["note"]
        )
    except ApiError as why:
        raise Rejected(why.code, why.message_ar) from why
    document.version = document.record.version
    for key, (mine, server) in differs.items():
        open_conflict(actor, document, key, mine, server)
    return Conflicted(document) if differs else document


def _lock(document_id) -> Document:
    record = work.lock_record(document_id)
    record.document.record = record
    return record.document


def _write(actor: Actor, document: Document, field: str, value: str) -> None:
    if document.record.status != "needs_review":
        raise Rejected("record_closed", "السجل معتمد ومقفل. اختر قيمة الخادم.")
    work.write_field(actor, document.record, field, value)


targets["document"] = Target(
    lock=_lock, value=lambda document, field: document.record.fields.get(key=field).value, write=_write
)
