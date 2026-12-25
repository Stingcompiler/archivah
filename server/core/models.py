"""The shared core (ARCHITECTURE 6.1), only the tables phase 1 uses."""

import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models import Q

from .tenancy import TenantModel
from .text import login_name


class Tenant(models.Model):
    """An organisation, or one person's account (D16)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    name = models.CharField(max_length=200)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return str(self.id)


class UserManager(BaseUserManager):
    def get_by_natural_key(self, username):
        return self.get(login=login_name(username))

    def create_user(self, login: str, password: str, name: str):
        user = self.model(login=login_name(login), name=name)
        user.set_password(password)
        user.save()
        return user


class User(AbstractBaseUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    login = models.CharField(max_length=254, unique=True)  # e-mail or phone, see login_name()
    name = models.CharField(max_length=200)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    USERNAME_FIELD = "login"
    objects = UserManager()

    def __str__(self):
        return str(self.id)


class Role(models.TextChoices):
    """WORK_ORDER 6.9. The API client is a key, not a user, and comes in phase 4."""

    ADMIN = "admin"
    FINANCE = "finance"
    ENTRY = "entry"
    REVIEWER = "reviewer"


class Membership(TenantModel):
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="memberships")
    role = models.CharField(max_length=20, choices=Role)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "user"], name="membership_once"),
            models.CheckConstraint(condition=Q(role__in=Role.values), name="membership_role_known"),
        ]


class Device(TenantModel):
    """One user on one device in one tenant. Revoking it ends its session."""

    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    client_id = models.UUIDField()  # made by the device on first start
    name = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "user", "client_id"], condition=Q(revoked_at=None), name="device_active_once"
            ),
        ]


class FeatureGrant(TenantModel):
    key = models.CharField(max_length=60)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "key"], name="feature_once")]


def has_feature(tenant_id, key: str) -> bool:
    """The one place that decides what a tenant has (D9, D10)."""
    return FeatureGrant.unscoped.filter(tenant_id=tenant_id, key=key).exists()


class AuditEntry(TenantModel):
    """Append-only, enforced by a database trigger (I6)."""

    at = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey(User, on_delete=models.PROTECT, null=True, related_name="+")
    device = models.ForeignKey(Device, on_delete=models.PROTECT, null=True, related_name="+")
    action = models.CharField(max_length=60)
    entity_type = models.CharField(max_length=40)
    entity_id = models.UUIDField()
    version = models.PositiveIntegerField(null=True)
    data = models.JSONField(default=dict)

    class Meta:
        indexes = [models.Index(fields=["tenant", "entity_type", "entity_id"])]


class ChangeLog(TenantModel):
    """What changed, in one order per tenant. Append-only. Devices pull it by scope."""

    seq = models.BigIntegerField()
    scope = models.CharField(max_length=80)
    entity_type = models.CharField(max_length=40)
    entity_id = models.UUIDField()
    deleted = models.BooleanField(default=False)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "seq"], name="change_seq_once")]
        indexes = [models.Index(fields=["tenant", "scope", "seq"])]


class SyncOp(TenantModel):
    """An operation a device sent. The unique op_id is what makes it run once (I11)."""

    op_id = models.UUIDField()
    device = models.ForeignKey(Device, on_delete=models.PROTECT, related_name="+")
    digest = models.CharField(max_length=64)
    type = models.CharField(max_length=60)
    entity_id = models.UUIDField()
    status = models.CharField(max_length=20)
    code = models.CharField(max_length=60, blank=True)
    result_version = models.PositiveIntegerField(null=True)
    created_at_device = models.DateTimeField()  # shown, never used in a decision
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "op_id"], name="sync_op_once")]


class SyncConflict(TenantModel):
    """A change that met a newer one. It stays open until the user chooses (A7)."""

    class Status(models.TextChoices):
        OPEN = "open"
        KEPT_MINE = "kept_mine"
        TOOK_SERVER = "took_server"
        SUPERSEDED = "superseded"  # the same user sent a newer change to the same field

    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    device = models.ForeignKey(Device, on_delete=models.PROTECT, related_name="+")
    entity_type = models.CharField(max_length=40)
    entity_id = models.UUIDField()
    field = models.CharField(max_length=60)
    mine = models.TextField()
    server = models.TextField()
    server_version = models.PositiveIntegerField()
    status = models.CharField(max_length=20, choices=Status, default=Status.OPEN)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "user", "entity_id", "field"], condition=Q(status="open"), name="conflict_open_once"
            ),
        ]


class Note(TenantModel):
    """The smallest thing that can be written offline: it proves the sync (phase 1 acceptance)."""

    body = models.TextField()
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at_device = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class FileObject(TenantModel):
    storage_key = models.CharField(max_length=200, unique=True)
    content_type = models.CharField(max_length=60)
    size = models.BigIntegerField()
    sha256 = models.CharField(max_length=64)  # of what is stored
    source_sha256 = models.CharField(max_length=64)  # of what the device sent
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)


class Upload(TenantModel):
    """A file arriving in parts. It can stop anywhere and go on later."""

    idempotency_key = models.CharField(max_length=100)
    size = models.BigIntegerField()
    sha256 = models.CharField(max_length=64)
    part_size = models.PositiveIntegerField()
    device = models.ForeignKey(Device, on_delete=models.PROTECT, related_name="+")
    file = models.OneToOneField(FileObject, on_delete=models.PROTECT, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "idempotency_key"], name="upload_once")]


class UploadPart(TenantModel):
    upload = models.ForeignKey(Upload, on_delete=models.CASCADE, related_name="parts")
    number = models.PositiveIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["upload", "number"], name="upload_part_once")]
