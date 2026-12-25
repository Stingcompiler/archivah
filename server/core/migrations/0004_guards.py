from django.db import migrations

from core.guards import tenant_guards

FORWARD, REVERSE = tenant_guards(
    ["core_tenantsettings", "core_invitation", "core_idempotentcall", "core_job"], []
)


class Migration(migrations.Migration):
    dependencies = [("core", "0003_phase2")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
