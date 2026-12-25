from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "accounts"

    def ready(self):
        from . import credit  # noqa: F401  (listens for confirmed top-ups)
