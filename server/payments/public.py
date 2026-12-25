"""The page where a payer enters a payment, without an account (D17, ARCHITECTURE 5.5)."""

from django.conf import settings
from django.core import signing
from rest_framework import serializers
from rest_framework.parsers import BaseParser
from rest_framework.response import Response
from rest_framework.views import APIView

from core import files
from core.errors import ApiError
from core.idempotency import once
from core.models import FileObject, TenantSettings, has_feature
from core.public import PublicReadThrottle, PublicWriteThrottle
from core.tenancy import enter_tenant, leave_tenant
from core.text import latin_digits

from . import api, decisions, readings
from .models import BankAccount, ClaimReading, Payer, PaymentClaim

_TICKET = signing.TimestampSigner(salt="payer-ticket")


class PictureParser(BaseParser):
    media_type = "application/octet-stream"

    def parse(self, stream, media_type=None, parser_context=None):
        limit = settings.ARCHIVAH["PUBLIC_FILE_BYTES"]
        body = stream.read(limit + 1)
        if len(body) > limit:
            raise ApiError("too_large", "الصورة أكبر من المسموح.", 413)
        return body


class PublicView(APIView):
    """Works inside the organisation whose page it is, and only while the page is open."""

    authentication_classes = permission_classes = ()
    throttle_classes = [PublicWriteThrottle]

    def dispatch(self, request, *args, **kwargs):
        token = enter_tenant(None)
        try:
            return super().dispatch(request, *args, **kwargs)
        finally:
            leave_tenant(token)

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        row = TenantSettings.unscoped.select_related("tenant").filter(page_slug=kwargs["slug"], page_open=True).first()
        if row is None or not row.tenant.active or not has_feature(row.tenant_id, "payments"):
            raise ApiError("page_closed", "هذه الصفحة غير متاحة. تواصل مع المؤسسة.", 404)
        self.options, self.tenant = row, row.tenant
        enter_tenant(row.tenant_id)

    def payer(self) -> Payer:
        """The ticket proves that this visitor gave a real payer number to this page."""
        try:
            tenant, payer_id = _TICKET.unsign(
                self.request.headers.get("Payer-Ticket", ""), max_age=settings.ARCHIVAH["PUBLIC_TICKET_SECONDS"]
            ).split(":")
        except signing.BadSignature:
            raise ApiError("ticket_ended", "اكتب رقمك من جديد.", 401) from None
        payer = Payer.objects.filter(id=payer_id, active=True).first() if tenant == str(self.tenant.id) else None
        if payer is None:
            raise ApiError("ticket_ended", "اكتب رقمك من جديد.", 401)
        return payer


class Page(PublicView):
    throttle_classes = [PublicReadThrottle]

    def get(self, request, slug):
        accounts = BankAccount.objects.filter(active=True).order_by("created_at")
        return Response(
            {
                "name": self.tenant.name,
                "note": self.options.page_note,
                "accounts": [api.describe_account(a) for a in accounts],
                "reading": readings.available(),
            }
        )


class Check(PublicView):
    """Says only whether the number is known. The name is not given to whoever guesses a number."""

    def post(self, request, slug):
        body = request.data if isinstance(request.data, dict) else {}
        number = latin_digits(str(body.get("payer_id", ""))).replace("\0", "").strip()[:80]
        payer = Payer.objects.filter(external_id=number, active=True).first() if number else None
        if payer is None:
            raise ApiError("unknown_payer", "هذا الرقم غير مسجل لدى المؤسسة. راجعه أو تواصل معها.", 404)
        return Response({"ticket": _TICKET.sign(f"{self.tenant.id}:{payer.id}")})


class Picture(PublicView):
    parser_classes = [PictureParser]

    def post(self, request, slug):
        self.payer()
        body = request.data if isinstance(request.data, bytes) else b""
        content, kind = files.prepare(body, "")
        if kind == "application/pdf":
            raise ApiError("unreadable_file", "الملف ليس صورة.", 422)
        stored = files.store(content, kind)
        body = readings.describe(readings.ask(stored))
        return Response(body | {"file": signing.dumps(str(stored.id), salt="pic")}, 201)


class PictureReading(PublicView):
    throttle_classes = [PublicReadThrottle]

    def get(self, request, slug, reading_id):
        self.payer()
        row = ClaimReading.objects.select_related("file").filter(id=reading_id, file__created_by=None).first()
        if row is None:
            raise api.missing()
        return Response(readings.describe(row))


class PublicClaim(serializers.Serializer):
    account_id = serializers.UUIDField()
    reference = serializers.CharField(max_length=80)
    amount = serializers.IntegerField(min_value=1, max_value=10**15)
    paid_on = serializers.DateField()
    purpose = serializers.CharField(max_length=200, allow_blank=True, default="")
    file = serializers.CharField(max_length=300, allow_blank=True, default="")

    validate_reference = api.ClaimData.validate_reference
    validate_paid_on = api.ClaimData.validate_paid_on


class Send(PublicView):
    def post(self, request, slug):
        payer = self.payer()
        parsed = PublicClaim(data=request.data)
        parsed.is_valid(raise_exception=True)
        data, file = dict(parsed.validated_data), None
        if token := data.pop("file"):
            try:
                file = FileObject.objects.filter(id=signing.loads(token, salt="pic")).first()
            except signing.BadSignature:
                raise ApiError("invalid", "أعد إرفاق الصورة.") from None

        def work():
            full = data | {"payer_id": payer.external_id, "payer_name": "", "external_id": "", "currency": "SDG"}
            claim = decisions.create(None, api.new_claim(full, file=file, source=PaymentClaim.Source.PAGE))
            return {"number": claim.number}

        return once(request, work, space="page:")
