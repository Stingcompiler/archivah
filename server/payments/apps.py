from django.apps import AppConfig


class PaymentsConfig(AppConfig):
    name = "payments"

    def ready(self):
        from . import ops, statements  # noqa: F401  (their jobs and sync operations)
