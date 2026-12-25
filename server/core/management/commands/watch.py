from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core import watch


class Command(BaseCommand):
    help = "Looks at the server once and tells its operator what changed. For cron, every five minutes."

    def add_arguments(self, parser):
        only = parser.add_mutually_exclusive_group()
        only.add_argument("--show", action="store_true", help="print the numbers and what is wrong, tell nobody")
        only.add_argument("--test", action="store_true", help="send a test message through every channel")

    def handle(self, *args, show, test, **options):
        if show:
            wrong, unknown = watch.look()
            if "database" not in wrong:
                for name, value in watch.numbers().items():
                    self.stdout.write(f"{name}: {value}")
            for name, text in wrong.items():
                self.stdout.write(f"! {name}: {text}")
            self.stdout.write(f"{len(wrong)} wrong" + (f", not known: {', '.join(sorted(unknown))}" if unknown else ""))
            return
        if not (settings.WATCH["EMAILS"] or settings.WATCH["URL"]):
            raise CommandError("nobody would hear: set ARCHIVAH_ALERT_EMAILS or ARCHIVAH_ALERT_URL")
        try:
            failed = watch.tell("أرشيفه: رسالة تجربة\n\nالتنبيهات تصل.") if test else watch.round_()
        except RuntimeError as why:
            raise CommandError(str(why)) from why
        if failed:
            raise CommandError("; ".join(failed))
