"""The two append-only logs: audit (who did what) and changes (what devices must fetch)."""

from django.db import connection
from django.db.models import Max

from .models import AuditEntry, ChangeLog
from .tenancy import current_tenant_id


def audit(action: str, entity, *, actor=None, version: int | None = None, data: dict | None = None) -> None:
    AuditEntry(
        actor=actor and actor.user,
        device=actor and actor.device,
        action=action,
        entity_type=entity._meta.model_name,
        entity_id=entity.id,
        version=version,
        data=data or {},
    ).save()


def record_change(entity, scope: str, *, deleted: bool = False) -> int:
    """Give the change the tenant's next number.

    The lock is held until commit, so number 8 is never visible before number 7:
    a device that has seen 8 has seen everything up to it.
    """
    with connection.cursor() as cursor:
        cursor.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"seq:{current_tenant_id()}"])
    seq = (ChangeLog.objects.aggregate(last=Max("seq"))["last"] or 0) + 1
    ChangeLog(seq=seq, scope=scope, entity_type=entity._meta.model_name, entity_id=entity.id, deleted=deleted).save()
    return seq
