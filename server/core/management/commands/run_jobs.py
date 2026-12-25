from django.core.management.base import BaseCommand

from core import jobs


class Command(BaseCommand):
    help = "Runs every job that is due, here and now. For a machine without workers."

    def handle(self, *args, **options):
        self.stdout.write(f"{jobs.run_all()} jobs")
