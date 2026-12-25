"""Notes: the first users of the sync."""

from django.db import IntegrityError
from rest_framework import serializers

from .auth import Actor
from .conflicts import Target, may_write, open_conflict, payload, targets
from .journal import audit, record_change
from .models import Note, SyncOp
from .sync import Conflicted, EntityKind, Op, Rejected, Uuid7Field, registry

NOTE_MAX = 4000


registry.kinds["note"] = EntityKind(
    find=lambda entity_id: Note.objects.select_related("created_by").filter(id=entity_id).first(),
    serialize=lambda n: {
        "id": str(n.id),
        "body": n.body,
        "version": n.version,
        "author": n.created_by.name,
        "created_at_device": n.created_at_device.isoformat(),
        "updated_at": n.updated_at.isoformat(),
    },
    scope=lambda n: "notes",
)
registry.scopes["notes"] = lambda actor: "notes"


class CreatePayload(serializers.Serializer):
    body = serializers.CharField(max_length=NOTE_MAX)


class UpdatePayload(CreatePayload):
    """What the user was looking at: a version, or this device's own earlier unsent change."""

    base_version = serializers.IntegerField(min_value=1, required=False)
    after_op = Uuid7Field(required=False)

    def validate(self, data):
        if ("base_version" in data) == ("after_op" in data):
            raise serializers.ValidationError("one of base_version, after_op")
        return data


def _log(actor: Actor, entity, action: str, **data) -> None:
    audit(action, entity, actor=actor, version=entity.version, data=data)
    record_change(entity, registry.kinds[entity._meta.model_name].scope(entity))


def _write_body(actor: Actor, note: Note, body: str, action: str) -> Note:
    if body != note.body:
        before, note.body, note.version = note.body, body, note.version + 1
        note.save(update_fields=["body", "version", "updated_at"])
        _log(actor, note, action, before=before)
    return note


@registry.op("note.create", "note")
def create(actor: Actor, op: Op):
    may_write(actor)
    data = payload(CreatePayload, op)
    note = Note(id=op.entity_id, body=data["body"], created_by=actor.user, created_at_device=op.created_at_device)
    try:
        note.save(force_insert=True)
    except IntegrityError:
        raise Rejected("id_taken", "المعرّف مستخدم من قبل.") from None
    _log(actor, note, "note.created")
    return note


@registry.op("note.update", "note")
def update(actor: Actor, op: Op):
    may_write(actor)
    data = payload(UpdatePayload, op)
    note = Note.objects.select_for_update().filter(id=op.entity_id).first()
    if note is None:
        raise Rejected("not_found", "الملاحظة غير موجودة في الخادم.")
    base = data.get("base_version")
    if "after_op" in data:
        base = (
            SyncOp.objects.filter(op_id=data["after_op"], entity_id=note.id)
            .values_list("result_version", flat=True)
            .first()
        )
    if base != note.version and data["body"] != note.body:
        open_conflict(actor, note, "body", data["body"], note.body)
        return Conflicted(note)
    return _write_body(actor, note, data["body"], "note.updated")


targets["note"] = Target(
    lock=lambda note_id: Note.objects.select_for_update().get(id=note_id),
    value=lambda note, field: note.body,
    write=lambda actor, note, field, value: _write_body(actor, note, value, "note.updated"),
)
