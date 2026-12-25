"""How client systems connect: keys in, signed notifications out (D3)."""

from django.db import models

from core.models import User
from core.tenancy import TenantModel


class ApiKey(TenantModel):
    name = models.CharField(max_length=120)
    prefix = models.CharField(max_length=12, unique=True)
    secret_hash = models.CharField(max_length=64)
    can_read_transactions = models.BooleanField(default=False)
    can_read_documents = models.BooleanField(default=False)  # approved records: people's papers
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True)
    revoked_at = models.DateTimeField(null=True)


class WebhookEndpoint(TenantModel):
    url = models.URLField(max_length=500)
    secret = models.TextField()  # encrypted: it signs every notification, so it must be readable
    events = models.JSONField(default=list)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)


class WebhookDelivery(TenantModel):
    class Status(models.TextChoices):
        WAITING = "waiting"
        DELIVERED = "delivered"
        FAILED = "failed"

    endpoint = models.ForeignKey(WebhookEndpoint, on_delete=models.PROTECT, related_name="+")
    event = models.CharField(max_length=40)
    data = models.JSONField()
    status = models.CharField(max_length=20, choices=Status, default=Status.WAITING)
    tries = models.PositiveSmallIntegerField(default=0)
    answer = models.CharField(max_length=60, blank=True)  # an HTTP status or an error's name
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=["tenant", "status", "created_at"])]
