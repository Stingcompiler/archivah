"""Lists by cursor, never by page number (ARCHITECTURE 7): new rows do not shift what comes next."""

from django.conf import settings
from django.core import signing
from django.db.models import Q

from .errors import ApiError


def page(request, rows, describe, name: str, *, key="id", down: bool = True) -> dict:
    """`rows` must be ordered by `key`, which is unique together."""
    keys = (key,) if isinstance(key, str) else key
    size = settings.ARCHIVAH["LIST_PAGE"]
    if cursor := request.query_params.get("cursor"):
        try:
            last = signing.loads(cursor, salt="cursor")
            assert len(last) == len(keys)  # noqa: S101
        except signing.BadSignature, AssertionError:
            raise ApiError("bad_cursor", "أعد فتح القائمة من أولها.") from None
        side, after, same = "lt" if down else "gt", Q(), Q()
        for k, value in zip(keys, last, strict=True):
            after |= same & Q(**{f"{k}__{side}": value})
            same &= Q(**{k: value})
        rows = rows.filter(after)
    found = list(rows[: size + 1])
    more = len(found) > size
    found = found[:size]
    last = [getattr(found[-1], k) for k in keys] if more else None
    return {
        name: [describe(r) for r in found],
        "next": signing.dumps([v if isinstance(v, int) else str(v) for v in last], salt="cursor") if last else None,
    }
