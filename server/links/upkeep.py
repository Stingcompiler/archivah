from .models import WebhookEndpoint
from .webhooks import drop_old, opens


def nightly() -> None:
    drop_old()


def after_restore() -> int:
    """Secrets sealed with another ARCHIVAH_SECRET_KEY cannot sign anything."""
    return sum(not opens(secret) for secret in WebhookEndpoint.unscoped.values_list("secret", flat=True))
