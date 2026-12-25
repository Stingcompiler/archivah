"""Files: resumable upload, cleaning, and short-lived links (ARCHITECTURE 4.6 and 9)."""

import codecs
import hashlib
import io
import tempfile
import warnings
import zipfile

from django.conf import settings
from django.core import signing
from django.core.files.base import ContentFile, File
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from PIL import Image, ImageCms, ImageOps
from rest_framework import serializers

from .auth import FINANCE, READERS, Actor
from .errors import ApiError
from .journal import audit
from .models import FileObject, Upload, UploadPart
from .tenancy import current_tenant_id

LIMITS = settings.ARCHIVAH
_LINK = signing.TimestampSigner(salt="file-link")
TABLE = "table"  # a bank statement or a list of payers: PDF, XLSX or CSV
DOCUMENT = "document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class UploadStart(serializers.Serializer):
    size = serializers.IntegerField(min_value=1, max_value=LIMITS["UPLOAD_MAX_BYTES"])
    sha256 = serializers.RegexField(r"^[0-9a-f]{64}$")
    purpose = serializers.ChoiceField([TABLE, DOCUMENT, ""], default="")


def part_count(upload: Upload) -> int:
    return -(-upload.size // upload.part_size)


def describe(upload: Upload) -> dict:
    return {
        "id": str(upload.id),
        "part_size": upload.part_size,
        "parts": part_count(upload),
        "received": sorted(upload.parts.values_list("number", flat=True)) if not upload.file_id else [],
        "file_id": str(upload.file_id) if upload.file_id else None,
    }


def start(actor: Actor, key: str, data: dict) -> tuple[Upload, bool]:
    if data["purpose"] == TABLE and actor.role not in FINANCE:
        raise ApiError("permission_denied", "لا تسمح صلاحيتك بهذا الفعل.", 403)
    if not 8 <= len(key) <= 100:
        raise ApiError("idempotency_key_required", "الطلب ينقصه المفتاح Idempotency-Key.")
    upload = Upload(idempotency_key=key, device=actor.device, part_size=LIMITS["UPLOAD_PART_BYTES"], **data)
    try:
        with transaction.atomic():
            upload.save(force_insert=True)
        return upload, True
    except IntegrityError:
        first = Upload.objects.get(idempotency_key=key)
        if (first.size, first.sha256) != (data["size"], data["sha256"]):
            raise ApiError("idempotency_key_reused", "المفتاح مستخدم لملف آخر.", 409) from None
        return first, False


def _own(actor: Actor, upload_id, **lock) -> Upload:
    rows = Upload.objects.select_for_update() if lock.get("lock") else Upload.objects
    upload = rows.filter(id=upload_id, device__user=actor.user).first()
    if upload is None:
        raise ApiError("not_found", "العنصر غير موجود.", 404)
    return upload


def get(actor: Actor, upload_id) -> Upload:
    return _own(actor, upload_id)


def _part_key(upload: Upload, number: int) -> str:
    return f"{upload.tenant_id}/parts/{upload.id}/{number}"


def put_part(actor: Actor, upload_id, number: int, body: bytes) -> Upload:
    with transaction.atomic():
        upload = _own(actor, upload_id, lock=True)
        total = part_count(upload)
        if upload.file_id:
            return upload
        if number >= total:
            raise ApiError("bad_part", "رقم الجزء خارج الملف.")
        expected = upload.size - number * upload.part_size if number == total - 1 else upload.part_size
        if len(body) != expected:
            raise ApiError("bad_part", "حجم الجزء غير صحيح. أعد إرساله.")
        default_storage.delete(_part_key(upload, number))
        default_storage.save(_part_key(upload, number), ContentFile(body))
        UploadPart.objects.get_or_create(upload=upload, number=number, defaults={"tenant_id": upload.tenant_id})
    return upload


def upload_by_key(actor: Actor, key) -> FileObject | None:
    """The finished file of a capture, by the id the device gave the capture."""
    upload = Upload.objects.select_related("file").filter(idempotency_key=str(key), device__user=actor.user).first()
    return upload and upload.file


def _clean_image(source) -> tuple[bytes, str]:
    """Re-encode: drops location and every other metadata, and anything hidden in the file."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        image = Image.open(source, formats=("JPEG", "PNG", "WEBP"))
        if image.width * image.height > LIMITS["IMAGE_MAX_PIXELS"]:
            raise ValueError("too many pixels")
        kind, profile = image.format, image.info.get("icc_profile")
        image = ImageOps.exif_transpose(image)
        if profile and image.mode in ("RGB", "RGBA"):  # phone colours stay right without the profile
            image = ImageCms.profileToProfile(
                image, ImageCms.ImageCmsProfile(io.BytesIO(profile)), ImageCms.createProfile("sRGB")
            )
        out = io.BytesIO()
        if kind == "PNG":  # screenshots: lossless
            clean = Image.new(image.mode, image.size)
            if image.mode == "P":
                clean = image.convert("RGBA")
            else:
                clean.paste(image)
            clean.info.clear()
            clean.save(out, "PNG", optimize=True)
            return out.getvalue(), "image/png"
        image = image.convert("L" if image.mode == "L" else "RGB")
        image.info.clear()
        image.save(out, "JPEG", quality=92)
        return out.getvalue(), "image/jpeg"


def _table_kind(content: bytes) -> str:
    """Which table file this is, from what is inside it and not from its name."""
    if content[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(content)) as inside:
            if "xl/workbook.xml" not in inside.namelist():
                raise ValueError("not a workbook")
            if sum(i.file_size for i in inside.infolist()) > 200 * 1024 * 1024:
                raise ValueError("too large when opened")
        return XLSX
    marked = content[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)  # Excel's "Unicode text"
    if (b"\0" in content and not marked) or not content.strip():
        raise ValueError("not text")
    return "text/csv"


def prepare(content: bytes, purpose: str) -> tuple[bytes, str]:
    """The bytes to keep and their type. Raises ApiError for a file that is not what it should be."""
    try:
        if content[:5] == b"%PDF-":  # kept byte for byte
            return content, "application/pdf"
        if purpose == TABLE:
            return content, _table_kind(content)
        return _clean_image(io.BytesIO(content))
    except Exception as why:  # Pillow raises many types on a damaged or hostile file
        wanted = "كشفاً بصيغة PDF أو Excel أو CSV" if purpose == TABLE else "صورة أو PDF صالحاً"
        raise ApiError("unreadable_file", f"الملف ليس {wanted}.", 422) from why


def store(content: bytes, kind: str, *, purpose: str = "", source_sha256: str = "", user=None) -> FileObject:
    mark = hashlib.sha256(content).hexdigest()
    stored = FileObject(content_type=kind, size=len(content), sha256=mark, source_sha256=source_sha256 or mark,
                        purpose=purpose, created_by=user)  # fmt: skip
    stored.storage_key = f"{current_tenant_id()}/files/{stored.id}"
    default_storage.save(stored.storage_key, ContentFile(content))
    stored.save()
    return stored


def read(stored: FileObject) -> bytes:
    with default_storage.open(stored.storage_key) as content:
        return content.read()


def complete(actor: Actor, upload_id) -> Upload:
    with transaction.atomic():
        upload = _own(actor, upload_id, lock=True)
        if upload.file_id:
            return upload  # asked twice: same answer
        total = part_count(upload)
        if upload.parts.count() != total:
            raise ApiError("parts_missing", "لم يكتمل رفع الملف بعد.", 409, {"received": describe(upload)["received"]})
        with tempfile.TemporaryFile() as whole:
            mark = hashlib.sha256()
            for number in range(total):
                with default_storage.open(_part_key(upload, number)) as part:
                    data = part.read()
                mark.update(data)
                whole.write(data)
            if mark.hexdigest() != upload.sha256:
                raise ApiError("checksum_mismatch", "وصل الملف ناقصاً أو تالفاً. أعد رفعه.", 422)
            whole.seek(0)
            content, kind = prepare(whole.read(), upload.purpose)
        stored = store(content, kind, purpose=upload.purpose, source_sha256=upload.sha256, user=actor.user)
        upload.file = stored
        upload.save(update_fields=["file"])
        audit("file.stored", stored, actor=actor, version=1)
        transaction.on_commit(lambda: _drop_parts(upload, total))
    return upload


def _drop_parts(upload: Upload, total: int) -> None:
    for number in range(total):
        default_storage.delete(_part_key(upload, number))


def visible(actor: Actor, stored: FileObject) -> bool:
    if stored.purpose == TABLE:
        return actor.role in FINANCE
    return actor.role in READERS or stored.purpose == DOCUMENT or stored.created_by_id == actor.user.id


def link(actor: Actor, file_id) -> str:
    stored = FileObject.objects.filter(id=file_id).first()
    if stored is None or not visible(actor, stored):
        raise ApiError("not_found", "العنصر غير موجود.", 404)
    return _LINK.sign(str(stored.id))


def open_link(token: str) -> tuple[FileObject, File]:
    """The signature is the permission: it was given to someone who could see the file."""
    try:
        file_id = _LINK.unsign(token, max_age=LIMITS["FILE_LINK_SECONDS"])
    except signing.BadSignature:
        raise ApiError("link_expired", "انتهت صلاحية الرابط. افتح الملف من جديد.", 403) from None
    stored = FileObject.unscoped.get(id=file_id)
    return stored, default_storage.open(stored.storage_key)
