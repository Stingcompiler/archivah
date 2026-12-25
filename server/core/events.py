"""What happened, for whoever wants to know. The links app sends these to client systems (D3)."""

from collections.abc import Callable

NAMES = (
    "claim.confirmed",
    "claim.rejected",
    "claim.needs_review",
    "claim.reversed",
    "record.approved",
    "batch.completed",
)
listeners: list[Callable] = []


def emit(name: str, data: dict) -> None:
    assert name in NAMES, name  # noqa: S101
    for listener in listeners:
        listener(name, data)
