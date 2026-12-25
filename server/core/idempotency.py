"""Every create request carries an Idempotency-Key (ARCHITECTURE 7). Sending it twice does the work once."""

import hashlib
import json

from django.db import IntegrityError, transaction
from rest_framework.response import Response
from rest_framework.utils.encoders import JSONEncoder

from .errors import ApiError
from .models import IdempotentCall


def once(request, work, status: int = 201, space: str = "") -> Response:
    """`work()` returns the JSON body. If it raises, the key stays free for another try.
    `space` keeps the keys of anonymous visitors apart from those of client systems."""
    key = request.headers.get("Idempotency-Key", "")
    if not 8 <= len(key) <= 100 - len(space):
        raise ApiError("idempotency_key_required", "الطلب ينقصه المفتاح Idempotency-Key.")
    key = space + key
    seen = json.dumps([request.get_full_path(), request.data], sort_keys=True, ensure_ascii=False, default=str)
    mark = hashlib.sha256(seen.encode()).hexdigest()
    with transaction.atomic():
        row = IdempotentCall(key=key, digest=mark)
        try:
            with transaction.atomic():
                row.save(force_insert=True)  # a second copy arriving now waits here
        except IntegrityError:
            first = IdempotentCall.objects.get(key=key)
            if first.digest != mark:
                raise ApiError("idempotency_key_reused", "المفتاح مستخدم لطلب آخر.", 409) from None
            return Response(first.body, first.status)
        row.body = json.loads(json.dumps(work(), cls=JSONEncoder))
        row.status = status
        row.save(update_fields=["body", "status"])
        return Response(row.body, status)
