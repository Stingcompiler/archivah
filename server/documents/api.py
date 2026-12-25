"""Documents over HTTP. The rules live in processing and work."""

import re
import secrets

from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.parsers import BaseParser, JSONParser
from rest_framework.response import Response
from rest_framework.views import APIView

from core import files
from core.auth import API, READERS, WRITERS
from core.errors import ApiError
from core.idempotency import once
from core.journal import audit
from core.models import Role, has_feature
from core.paging import page
from core.public import PublicReadThrottle
from core.tenancy import enter_tenant, leave_tenant
from core.tenant_view import TenantView
from core.text import latin_digits
from links.keys import KeyThrottle

from . import exports, work
from .fields import RuleData
from .models import Batch, Document, ExtractionRecord, ExtractionTemplate, FieldValue, TemplateField, VerificationToken
from .ops import describe, full
from .ready import READY

UUID = r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}"
# Fixed wording: do not change (D22).
VERIFIED = "تحقق من أرشيف المؤسسة، وليس توثيقاً رسمياً"


class DocumentsView(TenantView):
    feature = "documents"
    throttle_classes = [KeyThrottle]

    def check(self, serializer, **options) -> dict:
        data = serializer(data=self.request.data, **options)
        data.is_valid(raise_exception=True)
        return data.validated_data


# ----------------------------------------------------------------- templates


class FieldData(serializers.Serializer):
    key = serializers.RegexField(r"^[a-z][a-z0-9_]{0,39}$")
    label = serializers.CharField(max_length=80)
    words = serializers.ListField(child=serializers.CharField(max_length=80), max_length=12, default=list)
    type = serializers.ChoiceField(TemplateField.Type.choices)
    rules = RuleData(default=dict)

    def validate(self, data):
        if data["type"] == "choice" and not data["rules"].get("options"):
            raise ApiError("options_required", f"اكتب القيم المسموحة للحقل: {data['label']}.")
        return data


class TemplateData(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    fields = FieldData(many=True, allow_empty=False, max_length=60)
    ready = serializers.ChoiceField([*READY, ""], default="")
    capture_id = serializers.UUIDField(required=False)  # a picture of the paper, to name its fields beside

    def validate(self, data):
        keys = [f["key"] for f in data["fields"]]
        if len(set(keys)) != len(keys):
            raise ApiError("repeated", "حقلان بالمفتاح نفسه.")
        kinds = {f["key"]: f["type"] for f in data["fields"]}
        if any(kinds.get(f["rules"]["sum_of"]) != "items" for f in data["fields"] if "sum_of" in f["rules"]):
            raise ApiError("invalid", "مجموع الأصناف يحتاج حقلاً من نوع الأصناف.")
        return data


def describe_template(t: ExtractionTemplate, fields=None) -> dict:
    rows = fields if fields is not None else t.fields.filter(template_version=t.version)
    return {
        "id": str(t.id), "name": t.name, "ready": t.ready, "version": t.version, "active": t.active,
        "sample_id": str(t.sample_id) if t.sample_id else None,
        "fields": [{"key": f.key, "label": f.label, "words": f.words, "type": f.type, "rules": f.rules} for f in rows],
    }  # fmt: skip


class Templates(DocumentsView):
    roles = {"GET": WRITERS | READERS | {API}, "POST": {Role.ADMIN}}

    def get(self, request):
        rows = ExtractionTemplate.objects.filter(active=True).prefetch_related("fields").order_by("created_at")
        mine = [describe_template(t, [f for f in t.fields.all() if f.template_version == t.version]) for t in rows]
        ready = [
            {"key": k, "name": t["name"], "fields": t["fields"]} for k, t in READY.items()
            if "feature" not in t or has_feature(self.actor.tenant.id, t["feature"])
        ]  # fmt: skip
        return Response({"templates": mine, "ready": [] if self.actor.key else ready})

    def post(self, request):
        return once(request, lambda: self.save(None))

    def save(self, template) -> dict:
        data = self.check(TemplateData)
        need = READY.get(data["ready"], {}).get("feature") or (
            "invoices" if any(f["type"] == "items" for f in data["fields"]) else None
        )
        if need and not has_feature(self.actor.tenant.id, need):
            raise ApiError("feature_off", "هذه الوحدة غير مفعّلة لمؤسستك.", 403)
        sample = None
        if key := data.get("capture_id"):
            sample = files.upload_by_key(self.actor, key)
            if sample is None or sample.purpose != files.DOCUMENT:
                raise work.missing()
        fields = [dict(f) for f in data["fields"]]
        saved = work.save_template(self.actor, data["name"], fields, template=template, ready=data["ready"],
                                   sample=sample)  # fmt: skip
        return describe_template(saved)


class Template(Templates):
    roles = {"GET": WRITERS | READERS, "POST": {Role.ADMIN}}

    def find(self, template_id) -> ExtractionTemplate:
        found = ExtractionTemplate.objects.filter(id=template_id).first()
        if found is None:
            raise work.missing()
        return found

    def get(self, request, template_id):
        """One version of the fields: a record in review is checked by the rules it was read with."""
        found, version = self.find(template_id), request.query_params.get("version", "")
        rows = found.fields.filter(template_version=int(version)) if version.isdigit() else None
        return Response(describe_template(found, rows))

    def post(self, request, template_id):
        return Response(self.save(self.find(template_id)))


class CloseTemplate(DocumentsView):
    roles = {Role.ADMIN}

    def post(self, request, template_id):
        with transaction.atomic():
            row = ExtractionTemplate.objects.select_for_update().filter(id=template_id, active=True).first()
            if row is None:
                raise work.missing()
            row.active = False
            row.save(update_fields=["active"])
            audit("template.closed", row, actor=self.actor)
        return Response({"id": str(row.id)})


# ------------------------------------------------------------------- batches


class BatchData(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    mode = serializers.ChoiceField(Batch.Mode.choices, default=Batch.Mode.EXTRACT)
    template_id = serializers.UUIDField(allow_null=True, default=None)


def describe_batch(b: Batch) -> dict:
    return {
        "id": str(b.id), "name": b.name, "mode": b.mode, "status": b.status, "created_at": b.created_at,
        "template": b.template and {"id": str(b.template_id), "name": b.template.name},
        **{k: getattr(b, k) for k in ("documents_total", "reading", "to_review", "approved", "rejected")},
    }  # fmt: skip


def batches():
    return work.progress(Batch.objects.select_related("template"))


class Batches(DocumentsView):
    roles = {"GET": WRITERS | READERS, "POST": WRITERS}

    def get(self, request):
        return Response(page(request, batches().order_by("-id"), describe_batch, "batches"))

    def post(self, request):
        data = self.check(BatchData)
        template = None
        if data["mode"] == Batch.Mode.EXTRACT:
            template = ExtractionTemplate.objects.filter(id=data["template_id"], active=True).first()
            if template is None:
                raise ApiError("template_required", "اختر قالباً للدفعة.")

        def make():
            row = Batch(name=data["name"], mode=data["mode"], template=template, created_by=self.actor.user)
            row.save()
            audit("batch.created", row, actor=self.actor)
            return describe_batch(batches().get(id=row.id))

        return once(request, make)


class OneBatch(DocumentsView):
    roles = WRITERS | READERS

    def get(self, request, batch_id):
        batch = batches().filter(id=batch_id).first()
        if batch is None:
            raise work.missing()
        rows = full(batch.documents.all()).order_by("number")
        body = page(request, rows, describe, "documents", key="number", down=False)
        return Response({"batch": describe_batch(batch), **body})


class CompleteBatch(DocumentsView):
    roles = WRITERS

    def post(self, request, batch_id):
        work.complete(self.actor, batch_id)
        return Response(describe_batch(batches().get(id=batch_id)))


def as_file(content: bytes, kind: str, name: str) -> HttpResponse:
    response = HttpResponse(content, content_type=kind)
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    response["Cache-Control"] = "no-store"
    return response


class ExportBatch(DocumentsView):
    roles = WRITERS | READERS

    def get(self, request, batch_id):
        batch = Batch.objects.filter(id=batch_id).first()
        kind = request.query_params.get("as_file", "xlsx")
        if batch is None or kind not in exports.BATCH:
            raise work.missing()
        make, content_type = exports.BATCH[kind]
        content = make(batch)
        audit("batch.exported", batch, actor=self.actor, data={"kind": kind})
        return as_file(content, content_type, f"batch-{str(batch.id)[-8:]}.{kind}")


class Lease(DocumentsView):
    """Take part of a batch to review, with or without a network."""

    roles = WRITERS

    def post(self, request, batch_id):
        count = request.data.get("count", 20)
        if not isinstance(count, int) or not 1 <= count <= work.MOST_LEASES:
            raise ApiError("invalid", f"اختر عدداً من 1 إلى {work.MOST_LEASES}.")
        if not Batch.objects.filter(id=batch_id).exists():
            raise work.missing()
        taken = work.lease(self.actor, batch_id=batch_id, count=count)
        rows = full(Document.objects.filter(record__in=taken)).order_by("number")
        return Response({"documents": [describe(d) for d in rows]})


class Release(DocumentsView):
    roles = WRITERS

    def post(self, request, batch_id):
        if not Batch.objects.filter(id=batch_id).exists():
            raise work.missing()
        return Response({"released": work.release(self.actor, batch_id)})


# ----------------------------------------------------------------- documents


class FileParser(BaseParser):
    media_type = "application/octet-stream"

    def parse(self, stream, media_type=None, parser_context=None):
        limit = files.LIMITS["PUBLIC_FILE_BYTES"]
        body = stream.read(limit + 1)
        if len(body) > limit:
            raise ApiError("too_large", "الملف أكبر من المسموح.", 413)
        return body


class Documents(DocumentsView):
    """A client system sends one file: it joins an open batch made for this key and template."""

    roles = {API}
    parser_classes = [FileParser]

    def post(self, request):
        ask = request.query_params
        template = None
        if re.fullmatch(UUID, ask.get("template_id", "")):
            template = ExtractionTemplate.objects.filter(id=ask["template_id"], active=True).first()
        if template is None:
            raise ApiError("template_required", "حدد القالب: template_id.")
        body = request.data if isinstance(request.data, bytes) else b""

        def make():
            content, kind = files.prepare(body, files.DOCUMENT)
            stored = files.store(content, kind, purpose=files.DOCUMENT)
            name = f"{self.actor.key.name}: {template.name}"[:120]
            row = Batch.objects.filter(name=name, template=template, status=Batch.Status.OPEN, created_by=None).first()
            if row is None:
                row = Batch(name=name, template=template)
                row.save()
                audit("batch.created", row, actor=self.actor)
            made = work.add_document(self.actor, row.id, [stored], external_ref=ask.get("external_ref", "")[:120])
            return {"id": str(made[0].id), "batch_id": str(row.id), "status": "reading"}

        return once(request, make)


class RecordsView(DocumentsView):
    """Approved records. A client system reads them only when the admin allowed its key to."""

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if self.actor.key and not self.actor.key.can_read_documents:
            raise ApiError("permission_denied", "هذا المفتاح لا يقرأ سجلات المستندات.", 403)


class OneDocument(RecordsView):
    roles = WRITERS | READERS | {API}

    def get(self, request, document_id):
        document = full(Document.objects.filter(id=document_id)).select_related("batch").first()
        if document is None:
            raise work.missing()
        if not self.actor.key:
            tokens = VerificationToken.objects.filter(record__document=document, revoked_at=None)
            template = document.batch.template_id
            return Response({
                "document": describe(document),
                "template_id": str(template) if template else None,
                "tokens": [{"id": str(t.id), "path": f"/verify/#{t.token}", "shown": t.shown} for t in tokens],
            })  # fmt: skip
        record = getattr(document, "record", None)
        body = {"id": str(document.id), "status": record.status if record else "reading"}
        if record and record.status == ExtractionRecord.Status.APPROVED:  # I8
            body["record"] = work.describe_approved(record)
        return Response(body)


class OpenDocument(DocumentsView):
    """Hold one record while it is on screen."""

    roles = WRITERS

    def post(self, request, document_id):
        record = ExtractionRecord.objects.filter(document=document_id).first()
        if record is None:
            raise work.missing()
        if record.status == ExtractionRecord.Status.NEEDS_REVIEW:
            work.lease(self.actor, record_id=record.id)
        return Response({"document": describe(full(Document.objects.filter(id=document_id)).get())})


class ExportDocument(DocumentsView):
    roles = WRITERS | READERS

    def get(self, request, document_id):
        document = Document.objects.select_related("batch").filter(id=document_id).first()
        kind = request.query_params.get("as_file", "docx")
        if document is None or kind not in exports.DOCUMENT or document.batch.mode != Batch.Mode.CONVERT:
            raise work.missing()
        make, content_type = exports.DOCUMENT[kind]
        content = make(document)
        audit("document.exported", document, actor=self.actor, data={"kind": kind})
        return as_file(content, content_type, f"document-{document.number}.{kind}")


# ------------------------------------------------------------------- archive


class Archive(RecordsView):
    """Approved records, by any word in them (WORK_ORDER 7.3)."""

    roles = WRITERS | READERS | {API}

    def get(self, request):
        ask = request.query_params
        rows = ExtractionRecord.objects.filter(status=ExtractionRecord.Status.APPROVED)
        for word in ask.get("q", "").split()[:6]:
            values = FieldValue.objects.filter(record=OuterRef("id"))
            found = Q(value__icontains=word) | Q(value__icontains=latin_digits(word))
            rows = rows.filter(Q(Exists(values.filter(found))) | Q(document__external_ref=word))
        if ref := ask.get("external_ref"):
            rows = rows.filter(document__external_ref=ref)
        if re.fullmatch(UUID, ask.get("template_id", "")):
            rows = rows.filter(document__batch__template=ask["template_id"])
        rows = rows.select_related("document__batch__template").prefetch_related("fields").order_by("-id")
        return Response(page(request, rows, self.describe, "records"))

    def describe(self, record: ExtractionRecord) -> dict:
        body = work.describe_approved(record)
        if self.actor.key:
            return body
        batch = record.document.batch
        shown = [{"label": v.label, "value": v.value[:120]} for v in record.fields.all() if v.type != "items"]
        return {"document_id": str(record.document_id), "number": record.document.number, "batch": batch.name,
                "template": batch.template and batch.template.name, "external_ref": body["external_ref"],
                "approved_at": body["approved_at"], "values": shown[:4]}  # fmt: skip


class Reference(RecordsView):
    roles = WRITERS | {API}

    def post(self, request, record_id):
        reference = str(request.data.get("external_ref", "")).strip()[:120]
        record = work.set_reference(self.actor, record_id, reference)
        return Response({"id": str(record.id), "external_ref": reference})


class Tokens(DocumentsView):
    roles = {Role.ADMIN, Role.FINANCE}

    def post(self, request, record_id):
        record = ExtractionRecord.objects.filter(id=record_id, status=ExtractionRecord.Status.APPROVED).first()
        if record is None:
            raise work.missing()
        shown = request.data.get("shown")
        keys = set(record.fields.exclude(type="items").values_list("key", flat=True))
        if not isinstance(shown, list) or not shown or not all(isinstance(k, str) for k in shown) or set(shown) - keys:
            raise ApiError("invalid", "اختر الحقول التي تظهر في صفحة التحقق.")

        def make():
            row = VerificationToken(record=record, token=secrets.token_urlsafe(24), shown=shown,
                                    created_by=self.actor.user)  # fmt: skip
            row.save()
            audit("token.created", row, actor=self.actor, data={"record": str(record.id), "shown": shown})
            # After "#": the browser never sends it as part of an address, so no server log keeps it.
            return {"id": str(row.id), "path": f"/verify/#{row.token}"}

        return once(request, make)


class RevokeToken(DocumentsView):
    roles = {Role.ADMIN, Role.FINANCE}

    def post(self, request, token_id):
        with transaction.atomic():
            row = VerificationToken.objects.select_for_update().filter(id=token_id, revoked_at=None).first()
            if row is None:
                raise work.missing()
            row.revoked_at = timezone.now()
            row.save(update_fields=["revoked_at"])
            audit("token.revoked", row, actor=self.actor)
        return Response({"id": str(row.id)})


class Verify(APIView):
    """Public. Reads the archive now, so a revoked token stops at once (WORK_ORDER 7.9)."""

    authentication_classes = permission_classes = ()
    parser_classes = [JSONParser]
    throttle_classes = [PublicReadThrottle]

    def post(self, request):
        token = enter_tenant(None)
        try:
            row = (
                VerificationToken.unscoped.select_related("tenant", "record__document")
                .filter(token=str(request.data.get("token", ""))[:64], revoked_at=None, tenant__active=True)
                .first()
            )
            if row is None or not has_feature(row.tenant_id, "documents"):
                raise ApiError("not_verified", "هذا الرمز غير موجود أو ألغته المؤسسة.", 404)
            enter_tenant(row.tenant_id)
            values = {v.key: v for v in row.record.fields.all()}
            shown = [{"label": values[k].label, "value": values[k].value} for k in row.shown if k in values]
            response = Response({"tenant": row.tenant.name, "fields": shown, "statement": VERIFIED})
            response["Cache-Control"] = "no-store"
            return response
        finally:
            leave_tenant(token)
