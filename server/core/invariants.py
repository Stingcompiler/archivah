"""WORK_ORDER 10. Each check returns how many rows break it. Units add theirs in their own `invariants`."""

from importlib import import_module
from importlib.util import find_spec

from django.apps import apps
from django.db import connection, transaction
from django.utils import timezone

from .models import Breach
from .tenancy import TenantModel


def count(sql: str) -> int:
    with connection.cursor() as cursor:
        cursor.execute(sql)
        return cursor.fetchone()[0]


def i4_every_row_has_its_tenant() -> int:
    """The database already refuses these. This finds a table someone adds without the guard."""
    broken = 0
    for model in apps.get_models():
        if not issubclass(model, TenantModel):
            continue
        for f in model._meta.fields:
            target = f.related_model
            if isinstance(target, type) and issubclass(target, TenantModel):
                broken += count(
                    f'select count(*) from "{model._meta.db_table}" a join "{target._meta.db_table}" b '  # noqa: S608
                    f'on a."{f.column}" = b.id where a.tenant_id <> b.tenant_id'
                )
    return broken


# Tables whose rows have a version, with the name the audit log knows them by.
VERSIONED = {"core_note": "note", "core_syncconflict": "syncconflict"}


def i6_every_change_is_audited() -> int:
    """Each version of these rows has exactly one audit entry."""
    return sum(
        count(
            f"select count(*) from {table} e where e.version <> (select count(distinct a.version) "  # noqa: S608
            f"from core_auditentry a where a.tenant_id = e.tenant_id and a.entity_type = '{kind}' "
            f"and a.entity_id = e.id and a.version between 1 and e.version)"
        )
        for table, kind in VERSIONED.items()
    )


def i11_each_operation_ran_once() -> int:
    return count("select count(*) from (select 1 from core_syncop group by tenant_id, op_id having count(*) > 1) x")


CHECKS = {"I4": i4_every_row_has_its_tenant, "I6": i6_every_change_is_audited, "I11": i11_each_operation_ran_once}


def run() -> dict[str, int]:
    checks = dict(CHECKS)
    for app in apps.get_app_configs():
        if app.name != "core" and app.name.isidentifier() and find_spec(f"{app.name}.invariants"):
            unit = import_module(f"{app.name}.invariants")
            VERSIONED.update(getattr(unit, "VERSIONED", {}))
            checks |= unit.CHECKS
    return {name: check() for name, check in sorted(checks.items(), key=lambda c: int(c[0][1:]))}


@transaction.atomic
def record(results: dict[str, int]) -> None:
    """Opens a breach for each broken invariant, and closes those that hold again."""
    Breach.objects.filter(cleared_at=None, name__in=[n for n, b in results.items() if not b]).update(
        cleared_at=timezone.now()
    )
    for name, broken in results.items():
        if broken and not Breach.objects.filter(name=name, cleared_at=None).update(found=broken):
            Breach.objects.create(name=name, found=broken)


def halted() -> bool:
    return Breach.objects.filter(cleared_at=None).exists()
