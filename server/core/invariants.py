"""WORK_ORDER 10: checks for the tables that exist so far. Each returns how many rows break it."""

from django.apps import apps
from django.db import connection

from .tenancy import TenantModel


def _count(sql: str) -> int:
    with connection.cursor() as cursor:
        cursor.execute(sql)
        return cursor.fetchone()[0]


def i4_every_row_has_its_tenant() -> int:
    """The database already refuses these. This finds a table someone adds without the guard."""
    broken = 0
    for model in apps.get_app_config("core").get_models():
        if not issubclass(model, TenantModel):
            continue
        for f in model._meta.fields:
            target = f.related_model
            if target and issubclass(target, TenantModel):
                broken += _count(
                    f'select count(*) from "{model._meta.db_table}" a join "{target._meta.db_table}" b '  # noqa: S608
                    f'on a."{f.column}" = b.id where a.tenant_id <> b.tenant_id'
                )
    return broken


def i6_every_change_is_audited() -> int:
    """Each version of a note or a conflict has exactly one audit entry."""
    return sum(
        _count(
            f"select count(*) from {table} e where e.version <> (select count(distinct a.version) "  # noqa: S608
            f"from core_auditentry a where a.tenant_id = e.tenant_id and a.entity_type = '{kind}' "
            f"and a.entity_id = e.id and a.version between 1 and e.version)"
        )
        for table, kind in (("core_note", "note"), ("core_syncconflict", "syncconflict"))
    )


def i11_each_operation_ran_once() -> int:
    return _count("select count(*) from (select 1 from core_syncop group by tenant_id, op_id having count(*) > 1) x")


CHECKS = {"I4": i4_every_row_has_its_tenant, "I6": i6_every_change_is_audited, "I11": i11_each_operation_ran_once}


def run() -> dict[str, int]:
    return {name: check() for name, check in CHECKS.items()}
