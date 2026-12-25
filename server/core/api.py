"""HTTP endpoints. The rules live in auth, sync, notes and files."""

import uuid
from datetime import timedelta

from django.contrib.auth import authenticate, login, logout
from django.db import connection, transaction
from django.db.models import Q
from django.http import FileResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.parsers import BaseParser
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from . import files, sync
from .auth import SESSION_DEVICE, WRITERS, OptionalAuthentication, actor_for
from .errors import ApiError
from .invariants import halted
from .journal import audit
from .models import Device, FeatureGrant, Membership, Role, epoch
from .tenancy import tenant_context
from .tenant_view import TenantView
from .text import login_name


class Health(APIView):
    authentication_classes = permission_classes = ()

    def get(self, request):
        with connection.cursor() as cursor:
            cursor.execute("select 1")
        return Response({"ok": True})


class LoginThrottle(SimpleRateThrottle):
    def allow_request(self, request, view):
        return request.method != "POST" or super().allow_request(request, view)


class LoginAddressThrottle(LoginThrottle):
    scope = "login_address"

    def get_cache_key(self, request, view):
        return f"login-address:{self.get_ident(request)}"


class LoginNameThrottle(LoginThrottle):
    scope = "login_name"

    def get_cache_key(self, request, view):
        name = request.data.get("login") if isinstance(request.data, dict) else None
        return f"login-name:{login_name(str(name))[:254]}".replace(" ", "_") if name else None


class LoginData(serializers.Serializer):
    login = serializers.CharField(max_length=254)
    password = serializers.CharField(max_length=200, trim_whitespace=False)
    client_id = sync.Uuid7Field()
    device_name = serializers.CharField(max_length=120, allow_blank=True, default="")
    tenant_id = serializers.UUIDField(required=False)


def describe_session(request, actor) -> dict:
    features = FeatureGrant.unscoped.filter(tenant=actor.tenant).values_list("key", flat=True)
    return {
        "signed_in": True,
        "csrf_token": get_token(request),
        "user": {"id": str(actor.user.id), "name": actor.user.name},
        "tenant": {"id": str(actor.tenant.id), "name": actor.tenant.name, "kind": actor.tenant.kind},
        "device_id": str(actor.device.id),
        "role": actor.role,
        "can_write": actor.role in WRITERS,
        "features": sorted(features),
        "halted": halted(),
        "epoch": epoch(),
    }


def told_to_wipe(device_id: str) -> bool:
    """A lost device has no session left. It names itself by its own unguessable id, and learns nothing else."""
    try:
        lost = Device.unscoped.filter(id=uuid.UUID(device_id), wipe=True)
    except ValueError:
        return False
    lost.filter(wipe_told_at=None).update(wipe_told_at=timezone.now())
    return lost.exists()


class Session(APIView):
    """GET says who is signed in, POST signs in, DELETE signs out."""

    authentication_classes = [OptionalAuthentication]
    permission_classes = ()
    throttle_classes = [LoginAddressThrottle, LoginNameThrottle]

    def get(self, request):
        if request.auth is None:
            wipe = told_to_wipe(request.query_params.get("device", ""))
            return Response({"signed_in": False, "csrf_token": get_token(request), "wipe": wipe})
        return Response(describe_session(request, request.auth))

    def post(self, request):
        SessionAuthentication().enforce_csrf(request)
        parsed = LoginData(data=request.data)
        parsed.is_valid(raise_exception=True)
        data = parsed.validated_data
        user = authenticate(request, username=data["login"], password=data["password"])
        if user is None:
            raise ApiError("bad_credentials", "اسم الدخول أو كلمة المرور غير صحيحة.", 401)
        homes = list(
            Membership.unscoped.select_related("tenant")
            .filter(user=user, active=True, tenant__active=True)
            .order_by("created_at")
        )
        if "tenant_id" in data:
            homes = [m for m in homes if m.tenant_id == data["tenant_id"]]
        if not homes:
            raise ApiError("no_tenant", "حسابك غير مرتبط بمؤسسة نشطة.", 403)
        if len(homes) > 1:
            raise ApiError(
                "choose_tenant",
                "اختر المؤسسة.",
                409,
                {"tenants": [{"id": str(m.tenant_id), "name": m.tenant.name} for m in homes]},
            )
        home = homes[0]
        with tenant_context(home.tenant_id), transaction.atomic():
            device, _ = Device.objects.update_or_create(
                user=user,
                client_id=data["client_id"],
                revoked_at=None,
                defaults={"name": data["device_name"], "last_seen_at": timezone.now()},
                create_defaults={
                    "name": data["device_name"],
                    "last_seen_at": timezone.now(),
                    "tenant_id": home.tenant_id,
                },
            )
            login(request._request, user)
            request._request.session[SESSION_DEVICE] = str(device.id)
            audit("session.opened", device)
        return Response(describe_session(request, actor_for(user, device.id)))

    def delete(self, request):
        SessionAuthentication().enforce_csrf(request)
        if actor := request.auth:  # signing out wipes the device, so its registration ends too
            with tenant_context(actor.tenant.id), transaction.atomic():
                Device.objects.filter(id=actor.device.id).update(revoked_at=timezone.now())
                audit("session.closed", actor.device, actor=actor)
        logout(request._request)
        return Response({"signed_in": False, "csrf_token": get_token(request)})


class Devices(TenantView):
    roles = {Role.ADMIN}

    def get(self, request):
        lost = Q(wipe=True, revoked_at__gte=timezone.now() - timedelta(days=30))
        rows = Device.objects.select_related("user").filter(Q(revoked_at=None) | lost).order_by("-last_seen_at")
        return Response(
            {
                "devices": [
                    {
                        "id": str(d.id),
                        "name": d.name,
                        "user": d.user.name,
                        "last_seen_at": d.last_seen_at,
                        "current": d.id == self.actor.device.id,
                        "wipe": d.wipe,
                        "wipe_told_at": d.wipe_told_at,
                    }
                    for d in rows
                ]
            }
        )


class RevokeDevice(TenantView):
    """Ends its session. What it did not send stays on it, unless `wipe` says the device is lost."""

    roles = {Role.ADMIN}

    def post(self, request, device_id):
        wipe = isinstance(request.data, dict) and request.data.get("wipe") is True
        with transaction.atomic():
            device = Device.objects.select_for_update().filter(id=device_id).first()
            if device is None:
                raise ApiError("not_found", "العنصر غير موجود.", 404)
            if device.revoked_at is None:
                device.revoked_at, device.wipe = timezone.now(), wipe
                device.save(update_fields=["revoked_at", "wipe"])
                audit("device.revoked", device, actor=self.actor, data={"wipe": wipe})
        return Response({"id": str(device.id)})


class Push(TenantView):
    def post(self, request):
        ops = request.data.get("ops") if isinstance(request.data, dict) else None
        if not isinstance(ops, list):
            raise ApiError("invalid", "البيانات المرسلة غير صحيحة.")
        return Response({"results": sync.push(self.actor, ops)})


class Pull(TenantView):
    def get(self, request):
        try:
            since = max(0, int(request.query_params.get("since", 0)))
        except ValueError:
            raise ApiError("invalid", "البيانات المرسلة غير صحيحة.") from None
        return Response(sync.pull(self.actor, request.query_params.get("scope", ""), since))


class BytesParser(BaseParser):
    media_type = "application/octet-stream"

    def parse(self, stream, media_type=None, parser_context=None):
        limit = files.LIMITS["UPLOAD_PART_BYTES"]
        body = stream.read(limit + 1)
        if len(body) > limit:
            raise ApiError("bad_part", "حجم الجزء غير صحيح. أعد إرساله.")
        return body


class Uploads(TenantView):
    roles = WRITERS

    def post(self, request):
        parsed = files.UploadStart(data=request.data)
        parsed.is_valid(raise_exception=True)
        upload, new = files.start(self.actor, request.headers.get("Idempotency-Key", ""), parsed.validated_data)
        return Response(files.describe(upload), 201 if new else 200)


class UploadState(TenantView):
    roles = WRITERS

    def get(self, request, upload_id):
        return Response(files.describe(files.get(self.actor, upload_id)))


class UploadPartView(TenantView):
    roles = WRITERS
    parser_classes = [BytesParser]

    def put(self, request, upload_id, number):
        body = request.data if isinstance(request.data, bytes) else b""
        return Response(files.describe(files.put_part(self.actor, upload_id, number, body)))


class UploadComplete(TenantView):
    roles = WRITERS

    def post(self, request, upload_id):
        return Response(files.describe(files.complete(self.actor, upload_id)))


class FileLink(TenantView):
    def get(self, request, file_id):
        return Response(
            {
                "url": f"/api/v1/files/raw/{files.link(self.actor, file_id)}",
                "expires_in": files.LIMITS["FILE_LINK_SECONDS"],
            }
        )


class FileRaw(APIView):
    authentication_classes = permission_classes = ()

    def get(self, request, token):
        stored, content = files.open_link(token)
        response = FileResponse(content, content_type=stored.content_type)
        response["Cache-Control"] = "private, no-store"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response
