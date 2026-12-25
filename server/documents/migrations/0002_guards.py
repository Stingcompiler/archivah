"""I9: what an engine read never changes. And an approved record is locked, by the database itself."""

from django.db import migrations

from core.guards import tenant_guards

D = "documents_"
GUARDS, UNGUARD = tenant_guards(
    [D + t for t in ("extractiontemplate", "templatefield", "batch", "document", "page", "extractionrecord",
                     "fieldvalue", "batchlease", "verificationtoken")],
    [
        (D + "extractiontemplate", "sample_id", "core_fileobject"),
        (D + "templatefield", "template_id", D + "extractiontemplate"),
        (D + "batch", "template_id", D + "extractiontemplate"),
        (D + "document", "batch_id", D + "batch"),
        (D + "page", "document_id", D + "document"),
        (D + "page", "source_id", "core_fileobject"),
        (D + "page", "image_id", "core_fileobject"),
        (D + "extractionrecord", "document_id", D + "document"),
        (D + "fieldvalue", "record_id", D + "extractionrecord"),
        (D + "batchlease", "record_id", D + "extractionrecord"),
        (D + "batchlease", "device_id", "core_device"),
        (D + "verificationtoken", "record_id", D + "extractionrecord"),
    ],
    known=("core_fileobject", "core_device"),
)

FORWARD = [
    *GUARDS,
    """create function documents_value_kept() returns trigger language plpgsql as $$
    begin
      if (select status from documents_extractionrecord where id = old.record_id) <> 'needs_review' then
        raise exception 'the record is closed' using errcode = 'restrict_violation';
      end if;
      if (new.record_id, new.key, new.type, new.read_value, new.second_value)
         is distinct from (old.record_id, old.key, old.type, old.read_value, old.second_value) then
        raise exception 'what was read does not change' using errcode = 'restrict_violation';
      end if;
      return new;
    end $$""",
    """create trigger value_kept before update on documents_fieldvalue
    for each row execute function documents_value_kept()""",
    """create function documents_record_locked() returns trigger language plpgsql as $$
    begin
      raise exception 'the record is closed' using errcode = 'restrict_violation';
    end $$""",
    """create trigger record_locked before update on documents_extractionrecord
    for each row when (old.status <> 'needs_review') execute function documents_record_locked()""",
]
REVERSE = [
    "drop trigger record_locked on documents_extractionrecord",
    "drop function documents_record_locked()",
    "drop trigger value_kept on documents_fieldvalue",
    "drop function documents_value_kept()",
    *UNGUARD,
]


class Migration(migrations.Migration):
    dependencies = [("documents", "0001_phase2"), ("core", "0004_guards")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
