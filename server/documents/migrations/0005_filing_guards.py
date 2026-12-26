"""I4 for the person files, and each document takes the type its batch had."""

from django.db import migrations

from core.guards import tenant_guards

D = "documents_"
GUARDS, UNGUARD = tenant_guards(
    [D + "subject", D + "identifier"],
    [
        (D + "document", "subject_id", D + "subject"),
        (D + "document", "template_id", D + "extractiontemplate"),
        (D + "identifier", "document_id", D + "document"),
    ],
    known=(D + "extractiontemplate", D + "document"),
)
TYPES = """update documents_document d set template_id = b.template_id
    from documents_batch b where b.id = d.batch_id and b.template_id is not null"""


class Migration(migrations.Migration):
    dependencies = [("documents", "0004_filing")]
    operations = [migrations.RunSQL(GUARDS, UNGUARD), migrations.RunSQL(TYPES, migrations.RunSQL.noop)]
