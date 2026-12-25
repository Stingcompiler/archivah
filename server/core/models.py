"""The shared core (ARCHITECTURE 6.1)."""

import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .tenancy import TenantModel
from .text import login_name


class Tenant(models.Model):
    """An organisation, or one person's account (D16)."""

    class Kind(models.TextChoices):
        ORGANISATION = "organisation"
        INDIVIDUAL = "individual"

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=20, choices=Kind, default=Kind.ORGANISATION)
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
    """WORK_ORDER 6.9. The API client is a key, not a user: see auth.API."""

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
    wipe = models.BooleanField(default=False)  # lost: what it keeps is erased the next time it asks
    wipe_told_at = models.DateTimeField(null=True)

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


class TenantSettings(TenantModel):
    """What an admin decides for the organisation. Safe values until then."""

    auto_confirm = models.BooleanField(default=False)  # WORK_ORDER 6.4: a person confirms until accuracy is proven
    match_window_days = models.PositiveSmallIntegerField(default=2)
    unclaimed_after_days = models.PositiveSmallIntegerField(default=7)
    external_processing = models.BooleanField(default=False)  # R6
    lease_hours = models.PositiveSmallIntegerField(default=24)  # Q9
    page_slug = models.CharField(max_length=60, null=True, unique=True)  # noqa: DJ001  (null keeps it unique)
    page_open = models.BooleanField(default=False)
    page_note = models.CharField(max_length=300, blank=True)
    setup_done_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant"], name="settings_once")]


def tenant_settings() -> TenantSettings:
    """Of the current tenant. Unsaved defaults when nothing was chosen yet."""
    return TenantSettings.objects.first() or TenantSettings()


class Invitation(TenantModel):
    """A one-time link with which a new member chooses their own password."""

    login = models.CharField(max_length=254)
    name = models.CharField(max_length=200)
    role = models.CharField(max_length=20, choices=Role)
    token_hash = models.CharField(max_length=64, unique=True)
    invited_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True)


class IdempotentCall(TenantModel):
    """The answer to a create request, so that asking again gives the same one."""

    key = models.CharField(max_length=100)
    digest = models.CharField(max_length=64)
    status = models.PositiveSmallIntegerField(default=0)
    body = models.JSONField(default=dict)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "key"], name="idempotent_once")]


class Breach(models.Model):
    """An invariant found broken. While one is open nobody can confirm a payment (WORK_ORDER 10)."""

    name = models.CharField(max_length=10)
    found = models.PositiveIntegerField()
    at = models.DateTimeField(auto_now_add=True)
    cleared_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["name"], condition=Q(cleared_at=None), name="breach_open_once")]


class Pulse(models.Model):
    """When something that must keep happening last happened, and last failed. tools/backup writes here too."""

    name = models.CharField(max_length=20, primary_key=True)
    ok_at = models.DateTimeField(null=True)
    failed_at = models.DateTimeField(null=True)


def pulse(name: str, ok: bool = True) -> None:
    Pulse.objects.update_or_create(name=name, defaults={"ok_at" if ok else "failed_at": timezone.now()})


class Restoration(models.Model):
    """This database came back from a backup. Devices compare the last id with the one they know: the numbers the
    change log gave after the backup will be given again, so what a device "has seen" no longer means anything."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    at = models.DateTimeField(auto_now_add=True)
    taken_at = models.DateTimeField()


def epoch() -> str:
    last = Restoration.objects.order_by("-at").values_list("id", flat=True).first()
    return str(last or "")


class Job(TenantModel):
    """Work for later. This table is the truth; the queue only says "look now"."""

    class Status(models.TextChoices):
        WAITING = "waiting"
        RUNNING = "running"
        DONE = "done"
        FAILED = "failed"  # stays here until someone looks at it

    kind = models.CharField(max_length=60)
    entity_id = models.UUIDField()
    status = models.CharField(max_length=20, choices=Status, default=Status.WAITING)
    attempts = models.PositiveSmallIntegerField(default=0)
    run_at = models.DateTimeField()
    locked_until = models.DateTimeField(null=True)
    error = models.CharField(max_length=200, blank=True)  # a code or an exception's name, never its text (R5)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=["status", "run_at"])]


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
    content_type = models.CharField(max_length=100)
    size = models.BigIntegerField()
    sha256 = models.CharField(max_length=64)  # of what is stored
    source_sha256 = models.CharField(max_length=64)  # of what the device sent
    purpose = models.CharField(max_length=20, blank=True)  # "table": a statement or a list, for finance only
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)


class Upload(TenantModel):
    """A file arriving in parts. It can stop anywhere and go on later."""

    idempotency_key = models.CharField(max_length=100)
    size = models.BigIntegerField()
    sha256 = models.CharField(max_length=64)
    part_size = models.PositiveIntegerField()
    purpose = models.CharField(max_length=20, blank=True)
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
