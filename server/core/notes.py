"""Notes and their conflicts: the first users of the sync."""

from django.db import IntegrityError
from rest_framework import serializers

from .auth import Actor
from .journal import audit, record_change
from .models import Note, SyncConflict, SyncOp
from .sync import Conflicted, EntityKind, Op, Rejected, Uuid7Field, registry

NOTE_MAX = 4000


def _find(model):
    return lambda entity_id: model.objects.filter(id=entity_id).first()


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
registry.kinds["syncconflict"] = EntityKind(
    find=_find(SyncConflict),
    serialize=lambda c: {
        "id": str(c.id),
        "entity_type": c.entity_type,
        "entity_id": str(c.entity_id),
        "field": c.field,
        "mine": c.mine,
        "server": c.server,
        "status": c.status,
        "version": c.version,
        "created_at": c.created_at.isoformat(),
    },
    scope=lambda c: f"conflicts:{c.user_id}",
)
registry.scopes["notes"] = lambda actor: "notes"
registry.scopes["conflicts:mine"] = lambda actor: f"conflicts:{actor.user.id}"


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


class ResolvePayload(serializers.Serializer):
    choice = serializers.ChoiceField(["mine", "server"])


def _payload(serializer, op: Op) -> dict:
    parsed = serializer(data=op.payload)
    if not parsed.is_valid():
        raise Rejected("invalid_payload", "محتوى العملية غير صحيح.")
    return parsed.validated_data


def _may_write(actor: Actor) -> None:
    if not actor.can_write:
        raise Rejected("permission_denied", "لا تسمح صلاحيتك بهذا الفعل.")


def _log(actor: Actor, entity, action: str, **data) -> None:
    audit(action, entity, actor=actor, version=entity.version, data=data)
    record_change(entity, registry.kinds[entity._meta.model_name].scope(entity))


def _close(actor: Actor, conflict: SyncConflict, status: str) -> None:
    conflict.status, conflict.version = status, conflict.version + 1
    conflict.save(update_fields=["status", "version"])
    _log(actor, conflict, f"conflict.{status}")


def _write_body(actor: Actor, note: Note, body: str, action: str) -> Note:
    if body != note.body:
        before, note.body, note.version = note.body, body, note.version + 1
        note.save(update_fields=["body", "version", "updated_at"])
        _log(actor, note, action, before=before)
    return note


def _open_conflict(actor: Actor, note: Note, mine: str) -> None:
    for older in SyncConflict.objects.select_for_update().filter(
        user=actor.user, entity_id=note.id, field="body", status=SyncConflict.Status.OPEN
    ):
        _close(actor, older, SyncConflict.Status.SUPERSEDED)
    conflict = SyncConflict(
        user=actor.user,
        device=actor.device,
        entity_type="note",
        entity_id=note.id,
        field="body",
        mine=mine,
        server=note.body,
        server_version=note.version,
    )
    conflict.save()
    _log(actor, conflict, "conflict.opened")


@registry.op("note.create", "note")
def create(actor: Actor, op: Op):
    _may_write(actor)
    data = _payload(CreatePayload, op)
    note = Note(id=op.entity_id, body=data["body"], created_by=actor.user, created_at_device=op.created_at_device)
    try:
        note.save(force_insert=True)
    except IntegrityError:
        raise Rejected("id_taken", "المعرّف مستخدم من قبل.") from None
    _log(actor, note, "note.created")
    return note


@registry.op("note.update", "note")
def update(actor: Actor, op: Op):
    _may_write(actor)
    data = _payload(UpdatePayload, op)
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
        _open_conflict(actor, note, data["body"])
        return Conflicted(note)
    return _write_body(actor, note, data["body"], "note.updated")


@registry.op("conflict.resolve", "syncconflict")
def resolve(actor: Actor, op: Op):
    _may_write(actor)
    choice = _payload(ResolvePayload, op)["choice"]
    seen = SyncConflict.objects.filter(id=op.entity_id, user=actor.user).first()
    if seen is None:
        raise Rejected("not_found", "التعارض غير موجود.")
    # The note is always locked first, as in update(): two orders could deadlock.
    note = Note.objects.select_for_update().get(id=seen.entity_id)
    conflict = SyncConflict.objects.select_for_update().get(id=seen.id)
    if conflict.status != SyncConflict.Status.OPEN:
        raise Rejected("already_resolved", "حُلّ هذا التعارض من قبل.")
    if choice == "server":
        _close(actor, conflict, SyncConflict.Status.TOOK_SERVER)
    elif note.version == conflict.server_version:
        _close(actor, conflict, SyncConflict.Status.KEPT_MINE)
        _write_body(actor, note, conflict.mine, "note.updated")
    else:  # it changed again since the user looked: show the newer value
        _open_conflict(actor, note, conflict.mine)
        return Conflicted(conflict)
    return conflict
