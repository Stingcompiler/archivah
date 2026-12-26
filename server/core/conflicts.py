"""A change that met a newer one waits here for its user to choose (A7). Any unit's fields can use it."""

from collections.abc import Callable
from dataclasses import dataclass

from rest_framework import serializers

from .auth import Actor
from .journal import audit, record_change
from .models import SyncConflict
from .sync import Conflicted, EntityKind, Op, Rejected, registry


@dataclass(frozen=True)
class Target:
    lock: Callable  # (entity_id) -> the entity, locked
    value: Callable  # (entity, field) -> its value now
    write: Callable  # (actor, entity, field, value). Raises Rejected when the entity is closed


targets: dict[str, Target] = {}  # by entity type

registry.kinds["syncconflict"] = EntityKind(
    find=lambda conflict_id: SyncConflict.objects.filter(id=conflict_id).first(),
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
registry.scopes["conflicts:mine"] = lambda actor: f"conflicts:{actor.user.id}"


def payload(serializer, op: Op) -> dict:
    parsed = serializer(data=op.payload)
    if not parsed.is_valid():
        raise Rejected("invalid_payload", "محتوى العملية غير صحيح.")
    return parsed.validated_data


def may_write(actor: Actor) -> None:
    if not actor.can_write:
        raise Rejected("permission_denied", "لا تسمح صلاحيتك بهذا الفعل.")


def _log(actor: Actor, conflict: SyncConflict, action: str) -> None:
    audit(action, conflict, actor=actor, version=conflict.version)
    record_change(conflict, registry.kinds["syncconflict"].scope(conflict))


def _close(actor: Actor, conflict: SyncConflict, status: str) -> None:
    conflict.status, conflict.version = status, conflict.version + 1
    conflict.save(update_fields=["status", "version"])
    _log(actor, conflict, f"conflict.{status}")


def supersede(actor: Actor, entity) -> None:
    """The fields that waited for a choice are gone. Call with the entity locked."""
    for older in SyncConflict.objects.select_for_update().filter(
        entity_id=entity.id, status=SyncConflict.Status.OPEN
    ):  # fmt: skip
        _close(actor, older, SyncConflict.Status.SUPERSEDED)


def open_conflict(actor: Actor, entity, field: str, mine: str, server: str) -> None:
    """Call with the entity locked."""
    kind = entity._meta.model_name
    for older in SyncConflict.objects.select_for_update().filter(
        user=actor.user, entity_id=entity.id, field=field, status=SyncConflict.Status.OPEN
    ):
        _close(actor, older, SyncConflict.Status.SUPERSEDED)
    conflict = SyncConflict(
        user=actor.user,
        device=actor.device,
        entity_type=kind,
        entity_id=entity.id,
        field=field,
        mine=mine,
        server=server,
        server_version=getattr(entity, "version", 1),
    )
    conflict.save()
    _log(actor, conflict, "conflict.opened")


class ResolvePayload(serializers.Serializer):
    choice = serializers.ChoiceField(["mine", "server"])


@registry.op("conflict.resolve", "syncconflict")
def resolve(actor: Actor, op: Op):
    may_write(actor)
    choice = payload(ResolvePayload, op)["choice"]
    seen = SyncConflict.objects.filter(id=op.entity_id, user=actor.user).first()
    if seen is None:
        raise Rejected("not_found", "التعارض غير موجود.")
    # The entity is always locked first, as when it is changed: two orders could deadlock.
    target = targets[seen.entity_type]
    entity = target.lock(seen.entity_id)
    conflict = SyncConflict.objects.select_for_update().get(id=seen.id)
    if conflict.status != SyncConflict.Status.OPEN:
        raise Rejected("already_resolved", "حُلّ هذا التعارض من قبل.")
    now = target.value(entity, conflict.field)
    if choice == "server":
        _close(actor, conflict, SyncConflict.Status.TOOK_SERVER)
    elif now == conflict.server:
        target.write(actor, entity, conflict.field, conflict.mine)
        _close(actor, conflict, SyncConflict.Status.KEPT_MINE)
    else:  # it changed again since the user looked: show the newer value
        open_conflict(actor, entity, conflict.field, conflict.mine, now)
        return Conflicted(conflict)
    return conflict
