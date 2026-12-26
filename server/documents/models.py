"""Paper to approved records (WORK_ORDER 7, ARCHITECTURE 6.3)."""

from django.db import models
from django.db.models import Q

from core.models import Device, FileObject, User
from core.tenancy import TenantModel


class ExtractionTemplate(TenantModel):
    """Editing makes a new version of the fields. Records keep the version they were read with."""

    name = models.CharField(max_length=120)
    ready = models.CharField(max_length=40, blank=True)  # the ready-made one it was copied from
    sample = models.ForeignKey(FileObject, null=True, on_delete=models.PROTECT, related_name="+")
    version = models.PositiveIntegerField(default=1)
    active = models.BooleanField(default=True)
    created_by = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)


class TemplateField(TenantModel):
    class Type(models.TextChoices):
        TEXT = "text"
        NUMBER = "number"
        DATE = "date"
        CHOICE = "choice"
        ITEMS = "items"  # invoice lines

    template = models.ForeignKey(ExtractionTemplate, on_delete=models.PROTECT, related_name="fields")
    template_version = models.PositiveIntegerField()
    position = models.PositiveSmallIntegerField()
    key = models.CharField(max_length=40)
    label = models.CharField(max_length=80)
    words = models.JSONField(default=list)  # how the label is printed on the paper
    type = models.CharField(max_length=10, choices=Type)
    rules = models.JSONField(default=dict)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["template", "template_version", "key"], name="field_key_once"),
        ]


class Batch(TenantModel):
    class Status(models.TextChoices):
        OPEN = "open"
        COMPLETED = "completed"

    class Mode(models.TextChoices):
        EXTRACT = "extract"
        CONVERT = "convert"  # no template: the text of each page is what is reviewed
        MIXED = "mixed"  # any papers: the type of each is suggested from its words, and a person may change it

    name = models.CharField(max_length=120)
    mode = models.CharField(max_length=10, choices=Mode, default=Mode.EXTRACT)
    template = models.ForeignKey(ExtractionTemplate, null=True, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status, default=Status.OPEN)
    created_by = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True)


class Subject(TenantModel):
    """The file of one person: the documents that are about them. Its numbers are those of its documents, so moving
    a document moves what it proves."""

    name = models.CharField(max_length=200)
    name_key = models.CharField(max_length=200)  # as compared
    created_by = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["tenant", "name_key", "id"])]


class Document(TenantModel):
    class Filing(models.TextChoices):
        WAITING = ""  # once approved, a person says whose it is
        FILED = "filed"
        NONE = "none"  # about no person, such as an invoice

    class Status(models.TextChoices):
        UPLOADED = "uploaded"
        READ = "read"  # its record exists; whether it is approved is the record's state

    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="documents")
    number = models.PositiveIntegerField()  # its place in the batch
    status = models.CharField(max_length=10, choices=Status, default=Status.UPLOADED)
    # Its own type: in a mixed batch each has one. Without a type, its text is what is reviewed.
    template = models.ForeignKey(ExtractionTemplate, null=True, on_delete=models.PROTECT, related_name="+")
    subject = models.ForeignKey(Subject, null=True, on_delete=models.PROTECT, related_name="documents")
    filing = models.CharField(max_length=10, choices=Filing, default=Filing.WAITING, blank=True)
    external_ref = models.CharField(max_length=120, blank=True)  # the client system's own record
    created_by = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name="+")
    created_at_device = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["batch", "number"], name="document_number_once"),
            models.CheckConstraint(
                condition=Q(filing="filed", subject__isnull=False) | (~Q(filing="filed") & Q(subject=None)),
                name="filed_in_a_file",
            ),
        ]


class Identifier(TenantModel):
    """A number in an approved document that says whose it is."""

    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="identifiers")
    kind = models.CharField(max_length=20)
    value = models.CharField(max_length=80)  # as compared (R8)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["document", "kind"], name="identifier_kind_once")]
        indexes = [models.Index(fields=["tenant", "kind", "value"])]


class Page(TenantModel):
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="pages")
    number = models.PositiveSmallIntegerField()
    source = models.ForeignKey(FileObject, on_delete=models.PROTECT, related_name="+")  # as it arrived
    source_page = models.PositiveSmallIntegerField(null=True)  # the page inside a PDF, from 0
    image = models.ForeignKey(FileObject, null=True, on_delete=models.PROTECT, related_name="+")  # made ready to read
    engine = models.CharField(max_length=60, blank=True)
    text = models.TextField(blank=True)  # all that the first engine read
    second_text = models.TextField(blank=True)  # and the second, where there is one
    problem = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["number"]
        constraints = [models.UniqueConstraint(fields=["document", "number"], name="page_number_once")]


class ExtractionRecord(TenantModel):
    class Status(models.TextChoices):
        NEEDS_REVIEW = "needs_review"
        APPROVED = "approved"  # locked: the database refuses any later change to its values
        REJECTED = "rejected"  # the picture is no good; photographed again as a new document

    document = models.OneToOneField(Document, on_delete=models.PROTECT, related_name="record")
    template_version = models.PositiveIntegerField(null=True)
    status = models.CharField(max_length=20, choices=Status, default=Status.NEEDS_REVIEW)
    note = models.CharField(max_length=300, blank=True)
    decided_by = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(null=True)
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            # R15: no approval without a person.
            models.CheckConstraint(
                condition=~Q(status="approved") | Q(decided_by__isnull=False, decided_at__isnull=False),
                name="approved_by_a_person",
            )
        ]


class FieldValue(TenantModel):
    class Flag(models.TextChoices):
        NOT_READ = "not_read"
        RULE = "rule"
        ENGINES_DIFFER = "engines_differ"
        LOW_SCORE = "low_score"
        SUM = "sum"  # the items do not add up to the total
        MIXED = "mixed"  # letters and digits in one number, read from a picture: its parts may have changed places
        GUESS = "guess"  # likely, and nothing on the paper names it: the sender is taken from the letterhead

    record = models.ForeignKey(ExtractionRecord, on_delete=models.PROTECT, related_name="fields")
    position = models.PositiveSmallIntegerField()
    key = models.CharField(max_length=40)
    label = models.CharField(max_length=80)
    type = models.CharField(max_length=10)
    read_value = models.TextField(blank=True)  # what the engine read. Never changes (I9)
    second_value = models.TextField(blank=True)  # what the second engine read, when it differs
    page = models.PositiveSmallIntegerField(null=True)
    box = models.JSONField(null=True)  # its place on the page, from engines that give one
    value = models.TextField(blank=True)
    flag = models.CharField(max_length=20, choices=Flag, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["record", "key"], name="value_key_once")]


class BatchLease(TenantModel):
    """One record held by one reviewer on one device, until a time (A6)."""

    record = models.ForeignKey(ExtractionRecord, on_delete=models.PROTECT, related_name="leases")
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    device = models.ForeignKey(Device, on_delete=models.PROTECT, related_name="+")
    expires_at = models.DateTimeField()
    released_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["record"], condition=Q(released_at=None), name="lease_once")  # I10
        ]


class VerificationToken(TenantModel):
    record = models.ForeignKey(ExtractionRecord, on_delete=models.PROTECT, related_name="tokens")
    token = models.CharField(max_length=64, unique=True)
    shown = models.JSONField(default=list)  # the field keys the organisation chose to show
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True)
