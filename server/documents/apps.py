from django.apps import AppConfig


class DocumentsConfig(AppConfig):
    name = "documents"

    def ready(self):
        from . import ops, processing  # noqa: F401  (their sync operations and job)
