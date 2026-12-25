"""People of an organisation, and what its admin decides."""

import hashlib
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as PasswordProblem
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from .auth import Actor
from .errors import ApiError
from .journal import audit
from .models import Invitation, Membership, Role, Tenant, TenantSettings, User, tenant_settings
from .public import PublicWriteThrottle
from .tenancy import tenant_context
from .tenant_view import TenantView
from .text import login_name


def not_found():
    return ApiError("not_found", "العنصر غير موجود.", 404)


def invite(login: str, name: str, role: str, actor: Actor | None = None) -> tuple[Invitation, str]:
    """The token is shown once and only its hash is kept."""
    token = secrets.token_urlsafe(32)
    row = Invitation(
        login=login_name(login),
        name=name,
        role=role,
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        invited_by=actor and actor.user,
        expires_at=timezone.now() + timedelta(days=settings.ARCHIVAH["INVITATION_DAYS"]),
    )
    row.save()
    audit("member.invited", row, actor=actor, data={"role": role})
    return row, token


class MemberData(serializers.Serializer):
    login = serializers.CharField(max_length=254)
    name = serializers.CharField(max_length=200)
    role = serializers.ChoiceField(Role.choices)

    def validate_login(self, value):
        value = login_name(value)
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+|\+?\d{9,15}", value):
            raise serializers.ValidationError("e-mail or phone")
        return value


class Members(TenantView):
    roles = {Role.ADMIN}

    def get(self, request):
        waiting = Invitation.objects.filter(used_at=None, expires_at__gt=timezone.now()).order_by("-created_at")
        return Response(
            {
                "members": [
                    {
                        "id": str(m.id),
                        "name": m.user.name,
                        "login": m.user.login,
                        "role": m.role,
                        "active": m.active,
                        "me": m.user_id == self.actor.user.id,
                    }
                    for m in Membership.objects.select_related("user").order_by("created_at")
                ],
                "invitations": [
                    {"id": str(i.id), "name": i.name, "login": i.login, "role": i.role, "expires_at": i.expires_at}
                    for i in waiting
                ],
            }
        )

    def post(self, request):
        data = MemberData(data=request.data)
        data.is_valid(raise_exception=True)
        if Membership.objects.filter(user__login=data.validated_data["login"]).exists():
            raise ApiError("already_member", "هذا الشخص عضو في المؤسسة من قبل.", 409)
        with transaction.atomic():
            row, token = invite(**data.validated_data, actor=self.actor)
        # The token goes in the part of the address that browsers do not send to servers.
        return Response({"id": str(row.id), "path": f"/join/#{token}", "expires_at": row.expires_at}, 201)


class CancelInvitation(TenantView):
    roles = {Role.ADMIN}

    def post(self, request, invitation_id):
        with transaction.atomic():
            row = Invitation.objects.select_for_update().filter(id=invitation_id, used_at=None).first()
            if row is None:
                raise not_found()
            row.expires_at = timezone.now()
            row.save(update_fields=["expires_at"])
            audit("member.invitation_cancelled", row, actor=self.actor)
        return Response({"id": str(row.id)})


class ChangeData(serializers.Serializer):
    role = serializers.ChoiceField(Role.choices)
    active = serializers.BooleanField()


class MemberChange(TenantView):
    roles = {Role.ADMIN}

    def post(self, request, member_id):
        data = ChangeData(data=request.data)
        data.is_valid(raise_exception=True)
        with transaction.atomic():
            member = Membership.objects.select_for_update().filter(id=member_id).first()
            if member is None:
                raise not_found()
            if member.user_id == self.actor.user.id:  # so an organisation always keeps an admin
                raise ApiError("own_membership", "لا يمكنك تغيير صلاحيتك بنفسك. يغيّرها مدير آخر.", 409)
            member.role, member.active = data.validated_data["role"], data.validated_data["active"]
            member.save(update_fields=["role", "active"])
            audit("member.changed", member, actor=self.actor, data=dict(data.validated_data))
        return Response({"id": str(member.id)})


class AcceptData(serializers.Serializer):
    token = serializers.CharField(max_length=100)
    password = serializers.CharField(max_length=200, trim_whitespace=False, required=False)


class InvitationThrottle(SimpleRateThrottle):
    """Guesses of an existing account's password count with those of the sign-in page."""

    scope = "login_name"

    def get_cache_key(self, request, view):
        data = request.data if isinstance(request.data, dict) else {}
        if not data.get("password"):
            return None
        mark = hashlib.sha256(str(data.get("token", "")).encode(errors="replace")).hexdigest()
        login = Invitation.unscoped.filter(token_hash=mark).values_list("login", flat=True).first()
        return f"login-name:{login}".replace(" ", "_") if login else None


class Accept(APIView):
    """Without a password it only says what the invitation is. With one, it joins. It does not say whether the login
    already has an account: whoever made the invitation could be anyone's admin."""

    authentication_classes = permission_classes = ()
    throttle_classes = [PublicWriteThrottle, InvitationThrottle]

    def post(self, request):
        data = AcceptData(data=request.data)
        data.is_valid(raise_exception=True)
        mark = hashlib.sha256(data.validated_data["token"].encode()).hexdigest()
        found = Invitation.unscoped.select_related("tenant").filter(token_hash=mark).first()
        if found is None or found.used_at or found.expires_at <= timezone.now() or not found.tenant.active:
            raise ApiError("invitation_ended", "انتهت صلاحية الدعوة. اطلب دعوة جديدة من مدير المؤسسة.", 410)
        password = data.validated_data.get("password")
        user = User.objects.filter(login=found.login).first()
        if password is None:
            return Response({"tenant": found.tenant.name, "name": found.name, "login": found.login})
        try:
            validate_password(password)
        except PasswordProblem:
            raise ApiError("weak_password", "اكتب كلمة مرور من 10 أحرف على الأقل، وليست شائعة.") from None
        if user and authenticate(request, username=found.login, password=password) is None:
            raise ApiError("bad_credentials", "لهذا الاسم حساب من قبل، وكلمة المرور غير كلمته.", 401)
        try:
            with tenant_context(found.tenant_id), transaction.atomic():
                row = Invitation.objects.select_for_update().get(id=found.id)
                if row.used_at:
                    raise ApiError("invitation_ended", "استُخدمت هذه الدعوة من قبل.", 410)
                user = user or User.objects.create_user(found.login, password, found.name)
                member = Membership(user=user, role=found.role)
                member.save()
                row.used_at = timezone.now()
                row.save(update_fields=["used_at"])
                audit("member.added", member, data={"role": found.role})
        except IntegrityError:
            raise ApiError("already_member", "أنت عضو في هذه المؤسسة من قبل. سجّل الدخول.", 409) from None
        return Response({"login": found.login, "tenant_id": str(found.tenant_id)}, 201)


class SettingsData(serializers.ModelSerializer):
    name = serializers.CharField(max_length=200, required=False)
    page_slug = serializers.RegexField(
        r"^(?!(?:invitations|verify|signup)$)[a-z0-9][a-z0-9-]{2,58}[a-z0-9]$", allow_null=True, required=False
    )
    setup_done = serializers.BooleanField(required=False, write_only=True)

    class Meta:
        model = TenantSettings
        fields = [
            "name", "auto_confirm", "match_window_days", "unclaimed_after_days", "external_processing",
            "lease_hours", "page_slug", "page_open", "page_note", "setup_done",
        ]  # fmt: skip
        extra_kwargs = {
            "match_window_days": {"min_value": 0, "max_value": 30},
            "unclaimed_after_days": {"min_value": 0, "max_value": 365},
            "lease_hours": {"min_value": 1, "max_value": 24 * 14},
        }


class Settings(TenantView):
    roles = {Role.ADMIN}

    def describe(self) -> dict:
        row = tenant_settings()
        kept = {f: getattr(row, f) for f in SettingsData.Meta.fields if hasattr(row, f)}
        name = Tenant.objects.get(id=self.actor.tenant.id).name
        return {**kept, "name": name, "setup_done": row.setup_done_at is not None}

    def get(self, request):
        return Response(self.describe())

    def post(self, request):
        with transaction.atomic():
            row = TenantSettings.objects.select_for_update().first() or TenantSettings()
            data = SettingsData(row, data=request.data, partial=True)
            data.is_valid(raise_exception=True)
            values = dict(data.validated_data)
            if name := values.pop("name", None):
                Tenant.objects.filter(id=self.actor.tenant.id).update(name=name)
            if values.pop("setup_done", False) and row.setup_done_at is None:
                row.setup_done_at = timezone.now()
            for field, value in values.items():
                setattr(row, field, value)
            if row.page_open and not row.page_slug:
                raise ApiError("page_needs_address", "اختر عنوان الصفحة قبل فتحها.")
            try:
                with transaction.atomic():
                    row.save()
            except IntegrityError:
                raise ApiError("address_taken", "هذا العنوان مستخدم. اختر عنواناً آخر.", 409) from None
            audit("settings.changed", row, actor=self.actor, data={"fields": sorted(request.data)})
        return Response(self.describe())
