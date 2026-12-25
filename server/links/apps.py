from django.apps import AppConfig


class LinksConfig(AppConfig):
    name = "links"

    def ready(self):
        from . import webhooks  # noqa: F401  (its job and its listener)
