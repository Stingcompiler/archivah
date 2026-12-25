import hashlib
from importlib import import_module
from importlib.util import find_spec

from django.apps import apps
from django.contrib.sessions.models import Session
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.dateparse import parse_datetime

from core.journal import audit
from core.models import FileObject, Restoration, Tenant
from core.tenancy import tenant_context


def damaged_files() -> int:
    """Files that a row names and that are missing or are not what was stored."""
    bad = 0
    for key, size, sha256 in FileObject.unscoped.values_list("storage_key", "size", "sha256").iterator():
        try:
            with default_storage.open(key) as file:
                bad += file.size != size or hashlib.file_digest(file, "sha256").hexdigest() != sha256
        except OSError:
            bad += 1
    return bad


class Command(BaseCommand):
    help = "Once on a database that came from a backup, before anyone uses it. tools/backup/restore.sh runs it."

    def add_arguments(self, parser):
        parser.add_argument("--taken-at", required=True, help="when the backup was made (ISO 8601)")

    def handle(self, *args, taken_at, **options):
        if (taken := parse_datetime(taken_at)) is None or taken.tzinfo is None:
            raise CommandError("--taken-at needs a date, a time and a zone")
        with transaction.atomic():
            Restoration.objects.create(taken_at=taken)
            # A device or a member stopped after the backup would be signed in again. Everyone signs in anew.
            Session.objects.all().delete()
            for tenant in Tenant.objects.all():
                with tenant_context(tenant.id):
                    audit("server.restored", tenant, data={"taken_at": taken.isoformat()})
        wrong = []
        if bad := damaged_files():
            wrong.append(f"{bad} files are missing or damaged")
        for app in apps.get_app_configs():
            if app.name.isidentifier() and find_spec(f"{app.name}.upkeep"):
                check = getattr(import_module(f"{app.name}.upkeep"), "after_restore", None)
                if check and (bad := check()):
                    wrong.append(f"{bad} secrets of {app.name} do not open: ARCHIVAH_SECRET_KEY is not the old one")
        try:
            call_command("check_invariants", stdout=self.stdout)
        except CommandError:
            wrong.append("invariants broken")
        self.stdout.write(f"files checked: {FileObject.unscoped.count()}")
        if wrong:
            raise CommandError("; ".join(wrong))
