from django.conf import settings

from core import files, jobs
from core.models import tenant_settings
from reading.engine import Unreadable, engines

from . import receipts
from .models import ClaimReading


def describe(r: ClaimReading) -> dict:
    return {
        "id": str(r.id), "status": r.status, "bank": r.bank, "reference": r.reference, "amount": r.amount,
        "paid_on": r.paid_on,
    }  # fmt: skip


def available() -> bool:
    return bool(settings.ARCHIVAH["OCR_URL"]) and bool(engines(tenant_settings().external_processing))


def ask(file) -> ClaimReading:
    """One reading for each picture, however many times it is asked for."""
    row, new = ClaimReading.objects.get_or_create(file=file, defaults={"tenant_id": file.tenant_id})
    if new:
        if available():
            jobs.enqueue("receipt.read", row.id)
        else:
            row.status = ClaimReading.Status.FAILED
            row.save(update_fields=["status"])
    return row


def _failed(reading_id, code: str) -> None:
    ClaimReading.objects.filter(id=reading_id).update(status=ClaimReading.Status.FAILED)


@jobs.job("receipt.read", queue="reading", delays=(5, 30), failed=_failed)
def read(reading_id) -> None:
    row = ClaimReading.objects.select_related("file").get(id=reading_id)
    allowed = engines(tenant_settings().external_processing)  # asked again: the setting may have changed (R6)
    if not allowed or not row.file.content_type.startswith("image/"):
        raise jobs.GiveUp("no_engine")
    try:
        text = allowed[0].read(files.read(row.file)).text
    except Unreadable:
        raise jobs.GiveUp("unreadable") from None
    bank, found = receipts.read(text)
    row.engine, row.bank, row.raw_text = allowed[0].name, bank, text
    row.reference = (found["reference"] or "")[:80]
    row.amount, row.paid_on, row.status = found["amount"], found["date"], ClaimReading.Status.DONE
    row.save()
