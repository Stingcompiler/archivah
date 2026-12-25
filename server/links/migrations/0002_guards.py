from django.db import migrations

from core.guards import tenant_guards

FORWARD, REVERSE = tenant_guards(
    ["links_apikey", "links_webhookendpoint", "links_webhookdelivery"],
    [("links_webhookdelivery", "endpoint_id", "links_webhookendpoint")],
)


class Migration(migrations.Migration):
    dependencies = [("links", "0001_phase2"), ("core", "0004_guards")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
