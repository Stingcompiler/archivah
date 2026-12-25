"""I4, I6 and I11, first in the code and then in the database itself."""

import uuid

import pytest
from django.db import DatabaseError, connection, transaction

from core.invariants import run
from core.models import AuditEntry, ChangeLog, Device, Note, SyncOp
from core.tenancy import NoTenant, TenantModel, WrongTenant, tenant_context

from .conftest import op


def refused(sql, *params):
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(sql, params)
        cursor.execute("set constraints all immediate")


def test_queries_without_a_tenant_fail_closed(sign_in):
    sign_in().push(op("note.create", body="x"))
    with pytest.raises(NoTenant):
        Note.objects.count()
    with pytest.raises(NoTenant):
        Note(body="x").save()


def test_i4_code_refuses_another_tenants_row(sign_in):
    a, b = sign_in("a"), sign_in("b", "omar")
    a.push(op("note.create", body="x"))
    note = Note.unscoped.get()
    with tenant_context(b.tenant.id):
        assert not Note.objects.filter(id=note.id).exists()
        with pytest.raises(WrongTenant):
            note.save()


def test_i4_database_refuses_links_and_moves_between_tenants(sign_in):
    a, b = sign_in("a"), sign_in("b", "omar")
    a.push(op("note.create", body="x"))
    refused("update core_note set tenant_id = %s", b.tenant.id)
    refused("update core_syncop set device_id = %s", b.device_id)


def test_i4_every_link_between_tenant_tables_is_guarded(db):
    """A new table with a foreign key and no guard fails here."""
    with connection.cursor() as cursor:
        cursor.execute("select conname from pg_constraint where conname like %s", ["%_same_tenant"])
        guards = {row[0] for row in cursor.fetchall()}
        cursor.execute("select tgrelid::regclass::text from pg_trigger where tgname = 'fixed_tenant'")
        fixed = {row[0] for row in cursor.fetchall()}
        cursor.execute("select tgrelid::regclass::text from pg_trigger where tgname = 'append_only'")
        append_only = {row[0] for row in cursor.fetchall()}
    assert {"core_auditentry", "core_changelog", "payments_banktransaction"} <= append_only
    for model in TenantModel.__subclasses__():
        table = model._meta.db_table
        assert table in fixed | append_only, table
        for f in model._meta.fields:
            if f.related_model and issubclass(f.related_model, TenantModel):
                assert f"{table}_{f.column}_same_tenant" in guards, f"{table}.{f.column}"


@pytest.mark.parametrize("model", [AuditEntry, ChangeLog])
def test_i6_logs_only_grow(sign_in, model):
    sign_in().push(op("note.create", body="x"))
    table = model._meta.db_table
    refused(f"update {table} set entity_id = entity_id")
    refused(f"delete from {table}")


def test_i6_every_version_has_an_audit_entry(sign_in):
    a = sign_in()
    create = op("note.create", body="1")
    a.push(create, op("note.update", create["entity_id"], body="2", base_version=1))
    entries = AuditEntry.unscoped.filter(entity_type="note").order_by("version")
    assert [(e.action, e.version, e.actor_id, str(e.device_id)) for e in entries] == [
        ("note.created", 1, a.user.id, a.device_id),
        ("note.updated", 2, a.user.id, a.device_id),
    ]
    assert entries[1].data == {"before": "1"}  # nothing is lost by an edit
    assert not any(run().values())


def test_i6_check_finds_a_silent_change(sign_in):
    sign_in().push(op("note.create", body="x"))
    Note.unscoped.update(version=2)
    assert run()["I6"] == 1


def test_i11_database_refuses_the_same_operation_twice(sign_in):
    a = sign_in()
    a.push(op("note.create", body="x"))
    done, device = SyncOp.unscoped.get(), Device.unscoped.get()
    refused(
        """insert into core_syncop (id, tenant_id, op_id, device_id, digest, type, entity_id, status, code,
               created_at_device, at) values (%s, %s, %s, %s, '', '', %s, '', '', now(), now())""",
        uuid.uuid7(),
        a.tenant.id,
        done.op_id,
        device.id,
        uuid.uuid7(),
    )
