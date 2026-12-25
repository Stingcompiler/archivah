"""One person's account: prepaid units, bought by transfer (WORK_ORDER 9)."""

from django.db import models
from django.db.models import Q

from core.tenancy import TenantModel


class CreditLedger(TenantModel):
    """Only grows. The database works out each balance and refuses one below zero (I12)."""

    class Kind(models.TextChoices):
        FREE = "free"
        TOPUP = "topup"
        SPENT = "spent"
        RETURNED = "returned"  # pages that could not be read
        REVERSED = "reversed"  # a top-up whose transfer was reversed

    position = models.PositiveBigIntegerField(default=0)  # set by the database
    kind = models.CharField(max_length=20, choices=Kind)
    units = models.BigIntegerField()
    balance = models.BigIntegerField(default=0)  # set by the database
    about = models.UUIDField(null=True)  # the document or the top-up
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "position"], name="ledger_position_once"),
            models.UniqueConstraint(fields=["tenant", "kind", "about"], name="ledger_once_for_each"),
            models.CheckConstraint(condition=Q(balance__gte=0), name="ledger_never_negative"),
        ]


class TopUp(TenantModel):
    class Status(models.TextChoices):
        WAITING = "waiting"
        CREDITED = "credited"
        REJECTED = "rejected"
        REVERSED = "reversed"

    # The claim lives in the platform's own organisation, so this is its number and not a link.
    claim_id = models.UUIDField(unique=True)
    number = models.PositiveIntegerField()
    reference = models.CharField(max_length=80)
    amount = models.BigIntegerField()
    unit_price = models.BigIntegerField()  # as it was when the person paid
    status = models.CharField(max_length=20, choices=Status, default=Status.WAITING)
    created_at = models.DateTimeField(auto_now_add=True)
