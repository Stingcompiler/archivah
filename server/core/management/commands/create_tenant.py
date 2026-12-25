from django.core.management.base import BaseCommand
from django.db import transaction

from core.members import invite
from core.models import FeatureGrant, Role, Tenant
from core.tenancy import tenant_context

FEATURES = ("payments", "documents", "invoices")


class Command(BaseCommand):
    help = "Creates an organisation and prints an invitation for its first admin, who then sets it up alone."

    def add_arguments(self, parser):
        parser.add_argument("--name", required=True)
        parser.add_argument("--admin-login", required=True, help="e-mail or phone")
        parser.add_argument("--admin-name", required=True)
        parser.add_argument("--features", nargs="*", choices=FEATURES, default=["payments"])

    @transaction.atomic
    def handle(self, *args, name, admin_login, admin_name, features, **options):
        home = Tenant.objects.create(name=name)
        with tenant_context(home.id):
            for key in features:
                FeatureGrant(key=key).save()
            _, token = invite(admin_login, admin_name, Role.ADMIN)
        self.stdout.write(f"tenant {home.id}\n/join/#{token}")
