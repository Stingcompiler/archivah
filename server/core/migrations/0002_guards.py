"""Rules the database keeps by itself, whatever the code does.

I4: a row cannot point at another tenant's row, and cannot move to another tenant.
I6: the audit log and the change log only grow.
"""

from django.db import migrations

APPEND_ONLY = ["core_auditentry", "core_changelog"]
TENANT_TABLES = [
    "core_membership", "core_device", "core_featuregrant", "core_syncop", "core_syncconflict", "core_note",
    "core_fileobject", "core_upload", "core_uploadpart",
]
# (table, column, target): both rows must have the same tenant.
SAME_TENANT = [
    ("core_auditentry", "device_id", "core_device"),
    ("core_syncop", "device_id", "core_device"),
    ("core_syncconflict", "device_id", "core_device"),
    ("core_upload", "device_id", "core_device"),
    ("core_upload", "file_id", "core_fileobject"),
    ("core_uploadpart", "upload_id", "core_upload"),
]
TARGETS = sorted({target for _, _, target in SAME_TENANT})

FORWARD = [
    """create function archivah_append_only() returns trigger language plpgsql as $$
    begin raise exception 'append-only table %', tg_table_name using errcode = 'restrict_violation'; end $$""",
    """create function archivah_fixed_tenant() returns trigger language plpgsql as $$
    begin raise exception 'tenant is fixed in %', tg_table_name using errcode = 'restrict_violation'; end $$""",
    *[f"create trigger append_only before update or delete on {t} "
      f"for each row execute function archivah_append_only()" for t in APPEND_ONLY],
    *[f"create trigger fixed_tenant before update of tenant_id on {t} for each row "
      f"when (old.tenant_id is distinct from new.tenant_id) execute function archivah_fixed_tenant()"
      for t in TENANT_TABLES],
    *[f"alter table {t} add constraint {t}_tenant_id_uniq unique (tenant_id, id)" for t in TARGETS],
    *[f"alter table {t} add constraint {t}_{c}_same_tenant foreign key (tenant_id, {c}) "
      f"references {target} (tenant_id, id) deferrable initially deferred" for t, c, target in SAME_TENANT],
]
REVERSE = [
    *[f"alter table {t} drop constraint {t}_{c}_same_tenant" for t, c, _ in SAME_TENANT],
    *[f"alter table {t} drop constraint {t}_tenant_id_uniq" for t in TARGETS],
    *[f"drop trigger fixed_tenant on {t}" for t in TENANT_TABLES],
    *[f"drop trigger append_only on {t}" for t in APPEND_ONLY],
    "drop function archivah_fixed_tenant()",
    "drop function archivah_append_only()",
]


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
