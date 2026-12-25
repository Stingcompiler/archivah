import secrets

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response

from core import events
from core.errors import ApiError
from core.journal import audit
from core.models import Role
from core.tenant_view import TenantView

from . import keys, webhooks
from .models import ApiKey, WebhookDelivery, WebhookEndpoint


def missing():
    return ApiError("not_found", "العنصر غير موجود.", 404)


class KeyData(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    can_read_transactions = serializers.BooleanField(default=False)
    can_read_documents = serializers.BooleanField(default=False)


class Keys(TenantView):
    roles = {Role.ADMIN}

    def get(self, request):
        rows = ApiKey.objects.filter(revoked_at=None).order_by("created_at")
        return Response(
            {
                "keys": [
                    {
                        "id": str(k.id),
                        "name": k.name,
                        "starts_with": f"ak_{k.prefix}",
                        "can_read_transactions": k.can_read_transactions,
                        "can_read_documents": k.can_read_documents,
                        "last_used_at": k.last_used_at,
                    }
                    for k in rows
                ]
            }
        )

    def post(self, request):
        data = KeyData(data=request.data)
        data.is_valid(raise_exception=True)
        with transaction.atomic():
            row, secret = keys.make(user=self.actor.user, **data.validated_data)
            audit("key.created", row, actor=self.actor)
        return Response({"id": str(row.id), "key": secret}, 201)  # the only time it is shown


class RevokeKey(TenantView):
    roles = {Role.ADMIN}

    def post(self, request, key_id):
        with transaction.atomic():
            row = ApiKey.objects.select_for_update().filter(id=key_id, revoked_at=None).first()
            if row is None:
                raise missing()
            row.revoked_at = timezone.now()
            row.save(update_fields=["revoked_at"])
            audit("key.revoked", row, actor=self.actor)
        return Response({"id": str(row.id)})


class EndpointData(serializers.Serializer):
    url = serializers.CharField(max_length=500)
    events = serializers.ListField(child=serializers.ChoiceField(events.NAMES), allow_empty=False)

    def validate_url(self, value):
        try:
            webhooks.check_url(value)
        except (webhooks.Refused, ValueError) as why:
            raise ApiError("bad_url", "اكتب عنواناً كاملاً يبدأ بـ https.") from why
        return value


class Endpoints(TenantView):
    roles = {Role.ADMIN}

    def get(self, request):
        rows = WebhookEndpoint.objects.filter(active=True).order_by("created_at")
        failed = WebhookDelivery.objects.filter(status=WebhookDelivery.Status.FAILED).order_by("-created_at")[:50]
        return Response(
            {
                "endpoints": [{"id": str(e.id), "url": e.url, "events": e.events} for e in rows],
                "failed": [
                    {"id": str(d.id), "event": d.event, "answer": d.answer, "tries": d.tries, "at": d.created_at}
                    for d in failed
                ],
            }
        )

    def post(self, request):
        data = EndpointData(data=request.data)
        data.is_valid(raise_exception=True)
        secret = secrets.token_urlsafe(32)
        with transaction.atomic():
            row = WebhookEndpoint(secret=webhooks.seal(secret), **data.validated_data)
            row.save()
            audit("webhook.created", row, actor=self.actor)
        return Response({"id": str(row.id), "secret": secret}, 201)


class CloseEndpoint(TenantView):
    roles = {Role.ADMIN}

    def post(self, request, endpoint_id):
        with transaction.atomic():
            row = WebhookEndpoint.objects.select_for_update().filter(id=endpoint_id, active=True).first()
            if row is None:
                raise missing()
            row.active = False
            row.save(update_fields=["active"])
            audit("webhook.closed", row, actor=self.actor)
        return Response({"id": str(row.id)})


class RetryDelivery(TenantView):
    roles = {Role.ADMIN}

    def post(self, request, delivery_id):
        with transaction.atomic():
            row = WebhookDelivery.objects.select_for_update().filter(id=delivery_id, status="failed").first()
            if row is None:
                raise missing()
            webhooks.retry(row)
        return Response({"id": str(row.id)})
