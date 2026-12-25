from datetime import timedelta
from importlib import import_module
from importlib.util import find_spec

from django.apps import apps
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.models import IdempotentCall, Job, pulse


class Command(BaseCommand):
    help = "Once a day: checks the invariants, and removes what is no longer needed."

    def handle(self, *args, **options):
        try:
            self.work()
        except Exception:
            pulse("nightly", ok=False)
            raise
        pulse("nightly")

    def work(self):
        old = timezone.now() - timedelta(days=30)
        IdempotentCall.unscoped.filter(at__lt=old).delete()
        Job.unscoped.filter(status=Job.Status.DONE, finished_at__lt=old).delete()
        broken = []
        for app in apps.get_app_configs():
            if app.name.isidentifier() and find_spec(f"{app.name}.upkeep"):
                try:
                    import_module(f"{app.name}.upkeep").nightly()
                except Exception as why:  # the rest, and the check of the invariants, still run
                    broken.append(f"{app.name}: {type(why).__name__}")
        failed = Job.unscoped.filter(status=Job.Status.FAILED).count()
        self.stdout.write(f"failed jobs waiting for a person: {failed}")
        try:
            call_command("check_invariants", stdout=self.stdout)
        except CommandError as why:
            raise CommandError("invariants broken: confirming payments is stopped") from why
        if broken:
            raise CommandError("upkeep failed: " + ", ".join(broken))
