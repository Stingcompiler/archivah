import hashlib
import hmac
import secrets
from datetime import timedelta

from django.utils import timezone
from rest_framework.authentication import BaseAuthentication
from rest_framework.throttling import SimpleRateThrottle

from core.auth import API, Actor
from core.errors import ApiError

from .models import ApiKey


def make(name: str, user, can_read_transactions: bool) -> tuple[ApiKey, str]:
    prefix, secret = secrets.token_hex(6), secrets.token_urlsafe(32)
    row = ApiKey(
        name=name,
        prefix=prefix,
        secret_hash=hashlib.sha256(secret.encode()).hexdigest(),
        created_by=user,
        can_read_transactions=can_read_transactions,
    )
    row.save()
    return row, f"ak_{prefix}_{secret}"


class KeyAuthentication(BaseAuthentication):
    """Authorization: Bearer ak_<prefix>_<secret>"""

    def authenticate(self, request):
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer ak_"):
            return None
        prefix, _, secret = header.removeprefix("Bearer ak_").partition("_")
        key = ApiKey.unscoped.select_related("tenant").filter(prefix=prefix, revoked_at=None).first()
        mark = hashlib.sha256(secret.encode()).hexdigest()
        if key is None or not hmac.compare_digest(mark, key.secret_hash) or not key.tenant.active:
            raise ApiError("bad_key", "مفتاح الربط غير صحيح أو ملغى.", 401)
        now = timezone.now()
        if key.last_used_at is None or now - key.last_used_at > timedelta(minutes=5):
            ApiKey.unscoped.filter(id=key.id).update(last_used_at=now)
        return None, Actor(None, key.tenant, None, API, key)

    def authenticate_header(self, request):
        return "Bearer"


class KeyThrottle(SimpleRateThrottle):
    scope = "api_key"

    def get_cache_key(self, request, view):
        key = request.auth.key if isinstance(request.auth, Actor) else None
        return key and f"api-key:{key.id}"
