"""Unit 1: what a payer says was paid, against what the bank statement shows (WORK_ORDER 6.2)."""

from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import Q

from core.models import FileObject, User
from core.tenancy import TenantModel


class BankAccount(TenantModel):
    bank = models.CharField(max_length=120)
    number = models.CharField(max_length=60)
    holder = models.CharField(max_length=200, blank=True)
    currency = models.CharField(max_length=3, default="SDG")  # one for each account (D8)
    active = models.BooleanField(default=True)
    column_map = models.JSONField(default=dict)  # header of a table file -> the columns a person chose for it
    date_orders = models.JSONField(default=dict)  # file type -> "day" or "month": what its dates begin with
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "bank", "number"], name="account_once")]


class StatementImport(TenantModel):
    class Status(models.TextChoices):
        UPLOADED = "uploaded"
        NEEDS_COLUMNS = "needs_columns"
        IMPORTED = "imported"
        REJECTED = "rejected"
        VOIDED = "voided"  # brought in by mistake: its rows stay, and prove nothing

    account = models.ForeignKey(BankAccount, on_delete=models.PROTECT, related_name="+")
    file = models.ForeignKey(FileObject, on_delete=models.PROTECT, related_name="+")
    file_name = models.CharField(max_length=200, blank=True)
    columns = models.JSONField(null=True)
    status = models.CharField(max_length=20, choices=Status, default=Status.UPLOADED)
    problem = models.TextField(blank=True)  # what is wrong and where, in the user's words
    warnings = models.JSONField(default=list)
    period_from = models.DateField(null=True)
    period_to = models.DateField(null=True)
    opening_balance = models.BigIntegerField(null=True)
    closing_balance = models.BigIntegerField(null=True)
    rows_total = models.PositiveIntegerField(default=0)
    rows_new = models.PositiveIntegerField(default=0)
    claims_matched = models.PositiveIntegerField(default=0)
    voided_at = models.DateTimeField(null=True)
    voided_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, related_name="+")
    void_note = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)


class BankTransaction(TenantModel):
    """One row of a statement. Never changed and never deleted (I3), by a database trigger."""

    account = models.ForeignKey(BankAccount, on_delete=models.PROTECT, related_name="+")
    date = models.DateField()
    description = models.TextField(blank=True)
    reference = models.TextField(blank=True)
    # Every number in the row that a payer's reference could be. Q5: only spaces are dropped.
    tokens = ArrayField(models.CharField(max_length=80), default=list)
    debit = models.BigIntegerField()
    credit = models.BigIntegerField()
    balance = models.BigIntegerField()
    occurrence = models.PositiveSmallIntegerField()  # two truly equal rows in one statement are both real
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            # R4. The text is not part of it: the same row in PDF and in Excel is worded differently.
            models.UniqueConstraint(
                fields=["account", "date", "debit", "credit", "balance", "occurrence"], name="transaction_once"
            ),
            models.CheckConstraint(condition=Q(debit__gte=0, credit__gte=0), name="transaction_not_negative"),
        ]
        indexes = [GinIndex(fields=["tokens"]), models.Index(fields=["account", "date"])]


class StatementLine(TenantModel):
    """Which row stood where in which file: what makes the balance chain checkable later (I5)."""

    statement = models.ForeignKey(StatementImport, on_delete=models.PROTECT, related_name="+")
    position = models.PositiveIntegerField()  # oldest first
    transaction = models.ForeignKey(BankTransaction, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["statement", "position"], name="line_once")]


class Payer(TenantModel):
    external_id = models.CharField(max_length=80)  # their number in the client's system
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=30, blank=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "external_id"], name="payer_once")]


class ClaimReading(TenantModel):
    """What the engine read from a receipt picture. Kept as read, whatever the person then typed."""

    class Status(models.TextChoices):
        WAITING = "waiting"
        DONE = "done"
        FAILED = "failed"

    file = models.OneToOneField(FileObject, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=20, choices=Status, default=Status.WAITING)
    engine = models.CharField(max_length=60, blank=True)
    bank = models.CharField(max_length=60, blank=True)
    raw_text = models.TextField(blank=True)
    reference = models.CharField(max_length=80, blank=True)
    amount = models.BigIntegerField(null=True)
    paid_on = models.DateField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)


class PaymentClaim(TenantModel):
    class Status(models.TextChoices):
        SUBMITTED = "submitted"
        AWAITING = "awaiting_statement"
        MATCHED = "matched"
        NEEDS_REVIEW = "needs_review"
        CONFIRMED = "confirmed"
        REJECTED = "rejected"
        REVERSED = "reversed"

    class Reason(models.TextChoices):
        """Why a person must look (WORK_ORDER 6.4)."""

        AMOUNT_DIFFERS = "amount_differs"
        DUPLICATE = "duplicate"
        SUGGESTION = "suggestion"
        NOT_FOUND = "not_found"
        SEVERAL_ROWS = "several_rows"  # the reference is in more than one row
        ALREADY_USED = "already_used"  # its row was given to another claim

    class Source(models.TextChoices):
        API = "api"
        PAGE = "page"
        STAFF = "staff"

    number = models.PositiveIntegerField()  # what people quote to each other
    payer = models.ForeignKey(Payer, on_delete=models.PROTECT, null=True, related_name="+")
    payer_number = models.CharField(max_length=80, blank=True)  # as typed, when nobody is registered with it
    payer_name = models.CharField(max_length=200, blank=True)
    account = models.ForeignKey(BankAccount, on_delete=models.PROTECT, null=True, related_name="+")
    reference = models.CharField(max_length=80)  # as typed
    reference_key = models.CharField(max_length=80)  # as compared (R8)
    amount = models.BigIntegerField()
    currency = models.CharField(max_length=3)
    paid_on = models.DateField()
    purpose = models.CharField(max_length=200, blank=True)
    external_id = models.CharField(max_length=80, blank=True)  # the claim's id in the client's system
    file = models.ForeignKey(FileObject, on_delete=models.PROTECT, null=True, related_name="+")
    source = models.CharField(max_length=10, choices=Source)
    status = models.CharField(max_length=20, choices=Status, default=Status.SUBMITTED)
    reason = models.CharField(max_length=20, choices=Reason, blank=True)
    # The row it matches or may match. Only an allocation is proof (D4).
    candidate = models.ForeignKey(BankTransaction, on_delete=models.PROTECT, null=True, related_name="+")
    decision_note = models.CharField(max_length=500, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, related_name="+")
    created_at_device = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="claim_number_once"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="claim_amount_positive"),
        ]
        indexes = [
            models.Index(fields=["tenant", "status", "id"]),
            models.Index(fields=["tenant", "reference_key"]),
        ]


OPEN = (
    PaymentClaim.Status.SUBMITTED,
    PaymentClaim.Status.AWAITING,
    PaymentClaim.Status.MATCHED,
    PaymentClaim.Status.NEEDS_REVIEW,
)
ENDED = (PaymentClaim.Status.REJECTED, PaymentClaim.Status.REVERSED)


class Allocation(TenantModel):
    """Part of a bank row given to a claim. Undone by marking it, never by deleting it (R3).

    The database refuses to give away more than the row holds (I1).
    """

    transaction = models.ForeignKey(BankTransaction, on_delete=models.PROTECT, related_name="allocations")
    claim = models.ForeignKey(PaymentClaim, on_delete=models.PROTECT, related_name="allocations")
    amount = models.BigIntegerField()
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, related_name="+")  # null: automatic
    created_at = models.DateTimeField(auto_now_add=True)
    reversed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="allocation_positive")]
