"""Push and pull (ARCHITECTURE 4.4). The server decides, once per operation."""

import hashlib
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from django.conf import settings
from django.db import IntegrityError, transaction
from rest_framework import serializers

from .auth import Actor
from .errors import ApiError
from .models import ChangeLog, SyncOp


class Rejected(Exception):
    def __init__(self, code: str, message_ar: str):
        super().__init__(code)
        self.code, self.message_ar = code, message_ar


@dataclass(frozen=True)
class Conflicted:
    """Returned when the entity changed since the device saw it. The conflict is already filed.

    Returned, not raised: raising would roll the filed conflict back.
    """

    entity: object


@dataclass(frozen=True)
class Op:
    op_id: uuid.UUID
    type: str
    entity_id: uuid.UUID
    payload: dict
    created_at_device: datetime


@dataclass(frozen=True)
class EntityKind:
    find: Callable  # (id) -> entity or None, in the current tenant
    serialize: Callable  # (entity) -> dict
    scope: Callable  # (entity) -> scope name in the change log


@dataclass
class Registry:
    ops: dict[str, tuple[str, Callable]] = field(default_factory=dict)
    kinds: dict[str, EntityKind] = field(default_factory=dict)
    scopes: dict[str, Callable] = field(default_factory=dict)  # public name -> (actor) -> scope

    def op(self, name: str, kind: str):
        def add(handler):
            self.ops[name] = (kind, handler)
            return handler

        return add


registry = Registry()


class Uuid7Field(serializers.UUIDField):
    default_error_messages = {"version": "UUIDv7 required"}

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if value.version != 7:
            self.fail("version")
        return value


class OpSerializer(serializers.Serializer):
    op_id = Uuid7Field()
    type = serializers.CharField(max_length=60)
    entity_id = Uuid7Field()
    payload = serializers.DictField()
    created_at_device = serializers.DateTimeField()


def digest(raw: dict) -> str:
    kept = {k: raw.get(k) for k in ("type", "entity_id", "payload", "created_at_device")}
    return hashlib.sha256(json.dumps(kept, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _entity(type_name: str, entity_id) -> dict | None:
    kind = registry.ops[type_name][0] if type_name in registry.ops else None
    found = registry.kinds[kind].find(entity_id) if kind else None
    return registry.kinds[kind].serialize(found) if found else None


def _answer(op_id, status: str, type_name: str, entity_id, **extra) -> dict:
    # A refused create made nothing. If its id is taken, what is there may be someone else's.
    refused = "rejected" in (status, extra.get("original")) and type_name.endswith(".create")
    entity = None if refused else _entity(type_name, entity_id)
    return {"op_id": str(op_id), "status": status, "entity": entity, **extra}


def _writable(raw) -> bool:
    """Half of a broken emoji is valid JSON, and no database or file accepts it."""
    try:
        json.dumps(raw, ensure_ascii=False).encode()
    except UnicodeEncodeError:
        return False
    return True


def apply_op(actor: Actor, raw: dict) -> dict:
    parsed = OpSerializer(data=raw)
    if not parsed.is_valid() or not _writable(raw):
        # Without a readable op_id there is nothing to remember or to answer about.
        if not isinstance(raw, dict) or "op_id" in parsed.errors:
            raise ApiError("invalid", "البيانات المرسلة غير صحيحة.", details={"fields": parsed.errors})
        return {
            "op_id": str(raw["op_id"]).lower(),
            "status": "rejected",
            "code": "invalid_op",
            "message_ar": "عملية غير صحيحة.",
            "entity": None,
        }
    op = Op(**parsed.validated_data)
    mark = digest(raw)

    with transaction.atomic():
        row = SyncOp(
            op_id=op.op_id,
            device=actor.device,
            digest=mark,
            type=op.type,
            entity_id=op.entity_id,
            status="applied",
            created_at_device=op.created_at_device,
        )
        try:
            # Taking the op_id comes first. A second copy arriving now waits here, then finds it taken.
            with transaction.atomic():
                row.save(force_insert=True)
        except IntegrityError:
            first = SyncOp.objects.get(op_id=op.op_id)
            if first.digest != mark:
                return _answer(
                    op.op_id,
                    "rejected",
                    op.type,
                    op.entity_id,
                    code="op_id_reused",
                    message_ar="رقم العملية مستخدم لعملية أخرى.",
                )
            return _answer(op.op_id, "duplicate", op.type, op.entity_id, original=first.status, code=first.code)

        extra = {}
        try:
            if op.type not in registry.ops:
                raise Rejected("unknown_op", "نوع العملية غير معروف. حدّث التطبيق.")
            with transaction.atomic():
                result = registry.ops[op.type][1](actor, op)
            if isinstance(result, Conflicted):
                row.status = "conflict"
            else:
                row.result_version = result.version
        except Rejected as why:
            row.status, row.code = "rejected", why.code
            extra = {"code": why.code, "message_ar": why.message_ar}
        row.save(update_fields=["status", "code", "result_version"])
        return _answer(op.op_id, row.status, op.type, op.entity_id, **extra)


def push(actor: Actor, ops: list) -> list[dict]:
    """Each operation commits by itself: a batch cut in the middle keeps what it finished."""
    if len(ops) > settings.ARCHIVAH["SYNC_BATCH_MAX"]:
        raise ApiError("batch_too_large", "عدد العمليات في الدفعة أكبر من المسموح.")
    return [apply_op(actor, raw) for raw in ops]


def pull(actor: Actor, scope: str, since: int) -> dict:
    name, _, rest = scope.partition(":")
    if scope in registry.scopes:
        wanted = registry.scopes[scope](actor)
    elif f"{name}:*" in registry.scopes:  # one of many, such as batch:<id>
        wanted = registry.scopes[f"{name}:*"](actor, rest)
    else:
        raise ApiError("unknown_scope", "نطاق المزامنة غير معروف.")
    size = settings.ARCHIVAH["SYNC_PAGE"]
    rows = list(ChangeLog.objects.filter(scope=wanted, seq__gt=since).order_by("seq")[: size + 1])
    page = rows[:size]
    changes, seen = [], set()
    for row in reversed(page):  # the latest mention of each entity is enough
        if (row.entity_type, row.entity_id) in seen:
            continue
        seen.add((row.entity_type, row.entity_id))
        kind = registry.kinds[row.entity_type]
        entity = None if row.deleted else kind.find(row.entity_id)
        changes.append(
            {
                "type": row.entity_type,
                "id": str(row.entity_id),
                "deleted": entity is None,
                "data": kind.serialize(entity) if entity else None,
            }
        )
    changes.reverse()
    return {"changes": changes, "next": page[-1].seq if page else since, "more": len(rows) > size}
