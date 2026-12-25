import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from core import jobs
from core.models import pulse


class Command(BaseCommand):
    help = "Runs every job that is due, here and now. For a machine without workers."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true", help="keep looking, every second")

    def handle(self, *args, watch, **options):
        self.stdout.write(f"{jobs.run_all()} jobs")
        seconds = 0
        while watch:
            time.sleep(1)
            close_old_connections()
            if seconds % 20 == 0:
                pulse("workers")
            seconds += 1
            jobs.run_all()
