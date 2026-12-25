from .webhooks import drop_old


def nightly() -> None:
    drop_old()
