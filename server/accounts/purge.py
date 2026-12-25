"""One person's documents are deleted for good, at once or after the announced days (S1, WORK_ORDER 9).

Organisations never delete (R3). Here the person's privacy comes first: the log keeps that a document was
deleted, and nothing of what was in it.
"""

import logging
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
from documents.models import (
    BatchLease,
    Document,
    ExtractionRecord,
    ExtractionTemplate,
    FieldValue,
    Page,
    VerificationToken,
)
from links.models import WebhookDelivery

log = logging.getLogger("archivah.purge")


class PurgeFailed(Exception):
    pass


def _in_use(ids) -> set:
    """Files that a document still has, or that show a template's fields."""
    pages = Page.objects.filter(Q(source__in=ids) | Q(image__in=ids)).values_list("source_id", "image_id")
    samples = ExtractionTemplate.objects.filter(sample__in=ids).values_list("sample_id", flat=True)
    return {i for pair in pages for i in pair} | set(samples)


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
        told = [str(i) for i in record.values_list("id", flat=True)]  # what was sent to client systems is a copy too
        WebhookDelivery.objects.filter(data__record_id__in=told).delete()
        for rows in (
            FieldValue.objects.filter(record__in=record), BatchLease.objects.filter(record__in=record),
            VerificationToken.objects.filter(record__in=record), record, pages,
            SyncConflict.objects.filter(entity_id=document.id),
        ):  # fmt: skip
            rows.delete()
        document.delete()
        # A PDF split into several documents is one file: it goes with the last of them.
        gone = FileObject.objects.filter(id__in=used - _in_use(used))
        keys = list(gone.values_list("storage_key", flat=True))
        uploads = Upload.objects.filter(file__in=gone)
        UploadPart.objects.filter(upload__in=uploads).delete()
        uploads.delete()
        gone.delete()
        transaction.on_commit(lambda: [default_storage.delete(key) for key in keys])


def _tidy(tenant_id, limit) -> int:
    done = 0
    for document_id in list(
        Document.objects.filter(created_at__lt=limit, status="read").values_list("id", flat=True)
    ):  # fmt: skip
        purge(document_id)
        done += 1
    # Pictures sent and never made into a document.
    for upload in Upload.objects.filter(created_at__lt=limit).select_related("file"):
        file = upload.file
        if file and _in_use([file.id]):
            continue
        with transaction.atomic():
            upload.parts.all().delete()
            upload.delete()
            if file:
                file.delete()
    IdempotentCall.objects.filter(at__lt=limit).delete()
    _sweep(f"{tenant_id}/files", lambda name: FileObject.objects.filter(storage_key=name).exists())
    for upload_id in _listed(f"{tenant_id}/parts")[0]:
        if not Upload.objects.filter(id=upload_id, file=None).exists():
            _sweep(f"{tenant_id}/parts/{upload_id}", lambda name: False)
    return done


def _listed(folder: str) -> tuple[list[str], list[str]]:
    try:
        return default_storage.listdir(folder)
    except FileNotFoundError:
        return [], []


def _sweep(folder: str, known) -> None:
    """Bytes that no row names: a store that was rolled back, or parts whose upload is gone."""
    recent = timezone.now() - timedelta(hours=1)  # a request may still be writing its row
    for name in _listed(folder)[1]:
        key = f"{folder}/{name}"
        if not known(key) and default_storage.get_modified_time(key) < recent:
            default_storage.delete(key)


def nightly() -> int:
    limit, done, failed = timezone.now() - timedelta(days=settings.ARCHIVAH["INDIVIDUAL_KEEP_DAYS"]), 0, 0
    for person in Tenant.objects.filter(kind=Tenant.Kind.INDIVIDUAL):
        with tenant_context(person.id):
            try:
                done += _tidy(person.id, limit)
            except Exception as why:  # one person's trouble must not keep everyone else's papers
                failed += 1
                log.error("purge of %s failed: %s", person.id, type(why).__name__)
    if failed:
        raise PurgeFailed(f"{failed} individuals still have documents past their time")
    return done
