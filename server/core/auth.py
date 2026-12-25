"""Who is asking: a user, in one tenant, on one registered device. Or a system, with an API key."""

from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import BasePermission

from .errors import ApiError
from .models import Device, Membership, Role, Tenant, User

SESSION_DEVICE = "device_id"
API = "api"  # the role of a request made with an API key
WRITERS = frozenset({Role.ADMIN, Role.FINANCE, Role.ENTRY})
FINANCE = frozenset({Role.ADMIN, Role.FINANCE})
READERS = frozenset({Role.ADMIN, Role.FINANCE, Role.REVIEWER})  # see the whole organisation's work


@dataclass(frozen=True)
class Actor:
    user: User | None
    tenant: Tenant
    device: Device | None
    role: str
    key: object = None  # the API key, when a system is asking and not a person

    @property
    def can_write(self) -> bool:
        return self.role in WRITERS


def actor_for(user: User, device_id) -> Actor:
    """The session is only good while its device, membership and tenant are."""
    device = Device.unscoped.select_related("tenant").filter(id=device_id, user=user).first()
    if device is None or device.revoked_at:
        raise ApiError("session_ended", "انتهت الجلسة على هذا الجهاز. سجّل الدخول من جديد.", 401)
    membership = Membership.unscoped.filter(tenant=device.tenant, user=user, active=True).first()
    if membership is None or not device.tenant.active:
        raise ApiError("session_ended", "لم يعد لحسابك وصول إلى هذه المؤسسة.", 401)
    now = timezone.now()
    if now - device.last_seen_at > timedelta(minutes=10):
        Device.unscoped.filter(id=device.id).update(last_seen_at=now)
    return Actor(user, device.tenant, device, membership.role)


class DeviceSessionAuthentication(SessionAuthentication):
    def authenticate(self, request):
        found = super().authenticate(request)  # also enforces CSRF
        if not found:
            return None
        return found[0], actor_for(found[0], request._request.session.get(SESSION_DEVICE))

    def authenticate_header(self, request):
        return "Session"  # so "not signed in" is 401, not 403


class OptionalAuthentication(DeviceSessionAuthentication):
    """For the session endpoint: an ended session is simply "not signed in"."""

    def authenticate(self, request):
        try:
            return super().authenticate(request)
        except ApiError:
            return None


class HasRole(BasePermission):
    """The view names its `roles`; without them every member may use it. An API key only where named."""

    def has_permission(self, request, view):
        roles = getattr(view, "roles", None)
        if isinstance(roles, dict):  # per method
            roles = roles.get(request.method, frozenset())
        if not isinstance(request.auth, Actor):
            return False
        if roles is None:
            return request.auth.role != API
        return request.auth.role in roles
