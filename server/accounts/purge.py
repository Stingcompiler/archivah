"""One person's documents are deleted for good, at once or after the announced days (S1, WORK_ORDER 9).

Organisations never delete (R3). Here the person's privacy comes first: the log keeps that a document was
deleted, and nothing of what was in it.
"""

from datetime import timedelta

from django.conf import settings
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.auth import Actor
from core.errors import ApiError
from core.journal import audit, record_change
from core.models import FileObject, IdempotentCall, SyncConflict, Tenant, Upload, UploadPart
from core.tenancy import tenant_context
from documents.models import BatchLease, Document, ExtractionRecord, FieldValue, Page, VerificationToken


def purge(document_id, actor: Actor | None = None) -> None:
    with transaction.atomic():
        document = Document.objects.select_for_update().filter(id=document_id).first()
        if document is None:
            raise ApiError("not_found", "العنصر غير موجود.", 404)
        if document.status == Document.Status.UPLOADED:
            raise ApiError("still_reading", "المستند قيد القراءة. احذفه بعد قليل.", 409)
        audit("document.purged", document, actor=actor)
        record_change(document, f"batch:{document.batch_id}", deleted=True)
        pages = Page.objects.filter(document=document)
        used = {i for p in pages for i in (p.source_id, p.image_id) if i}
        record = ExtractionRecord.objects.filter(document=document)
        for rows in (
            FieldValue.objects.filter(record__in=record), BatchLease.objects.filter(record__in=record),
            VerificationToken.objects.filter(record__in=record), record, pages,
            SyncConflict.objects.filter(entity_id=document.id),
        ):  # fmt: skip
            rows.delete()
        document.delete()
        # A PDF split into several documents is one file: it goes with the last of them.
        still = Page.objects.filter(Q(source__in=used) | Q(image__in=used)).values_list("source_id", "image_id")
        gone = FileObject.objects.filter(id__in=used - {i for pair in still for i in pair})
        keys = list(gone.values_list("storage_key", flat=True))
        uploads = Upload.objects.filter(file__in=gone)
        UploadPart.objects.filter(upload__in=uploads).delete()
        uploads.delete()
        gone.delete()
        transaction.on_commit(lambda: [default_storage.delete(key) for key in keys])


def nightly() -> int:
    limit, done = timezone.now() - timedelta(days=settings.ARCHIVAH["INDIVIDUAL_KEEP_DAYS"]), 0
    for person in Tenant.objects.filter(kind=Tenant.Kind.INDIVIDUAL):
        with tenant_context(person.id):
            for document_id in list(
                Document.objects.filter(created_at__lt=limit, status="read").values_list("id", flat=True)
            ):
                purge(document_id)
                done += 1
            # Pictures sent and never made into a document.
            for upload in Upload.objects.filter(created_at__lt=limit).select_related("file"):
                file = upload.file
                if file and Page.objects.filter(Q(source=file) | Q(image=file)).exists():
                    continue
                with transaction.atomic():
                    upload.parts.all().delete()
                    upload.delete()
                    if file:
                        file.delete()
                        transaction.on_commit(lambda key=file.storage_key: default_storage.delete(key))
            IdempotentCall.objects.filter(at__lt=limit).delete()
    return done
