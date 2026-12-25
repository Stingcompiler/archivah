from django.core.management.base import BaseCommand, CommandError

from core.invariants import record, run


class Command(BaseCommand):
    help = "Check the invariants on the whole database. Prints counts only. A broken one stops confirming payments."

    def handle(self, *args, **options):
        results = run()
        record(results)
        for name, broken in results.items():
            self.stdout.write(f"{name}: {'ok' if not broken else f'{broken} broken'}")
        if any(results.values()):
            raise CommandError("invariants broken")
