import re

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as PasswordProblem
from django.db import IntegrityError, transaction
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from core.errors import ApiError
from core.idempotency import once
from core.journal import audit
from core.models import FeatureGrant, Membership, Role, Tenant, User
from core.tenancy import tenant_context
from core.tenant_view import TenantView
from core.text import login_name
from payments.api import ClaimData

from . import credit, purge
from .models import CreditLedger, TopUp


class SignUpThrottle(AnonRateThrottle):
    scope = "signup"


class SignUpData(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    phone = serializers.CharField(max_length=30)
    password = serializers.CharField(max_length=200, trim_whitespace=False)

    def validate_phone(self, value):
        value = login_name(value)
        if not re.fullmatch(r"\+?\d{9,15}", value):
            raise ApiError("bad_phone", "اكتب رقم هاتف صحيحاً.")
        return value


class SignUp(APIView):
    """Closed until gate G3 (ARCHIVAH_SELF_SIGNUP). The number is not checked by a message."""

    authentication_classes = permission_classes = ()
    throttle_classes = [SignUpThrottle]

    def post(self, request):
        if not settings.ARCHIVAH["SELF_SIGNUP"]:
            raise ApiError("signup_closed", "التسجيل الذاتي غير متاح الآن.", 403)
        parsed = SignUpData(data=request.data)
        parsed.is_valid(raise_exception=True)
        data = parsed.validated_data
        try:
            validate_password(data["password"])
        except PasswordProblem:
            raise ApiError("weak_password", "اختر كلمة مرور من 10 أحرف على الأقل، وليست شائعة.") from None
        try:
            with transaction.atomic():
                user = User.objects.create_user(data["phone"], data["password"], data["name"])
                home = Tenant.objects.create(name=data["name"], kind=Tenant.Kind.INDIVIDUAL)
                with tenant_context(home.id):
                    member = Membership(user=user, role=Role.ADMIN)
                    member.save()
                    FeatureGrant(key="documents").save()
                    audit("member.added", member, data={"role": Role.ADMIN})
                    if free := settings.ARCHIVAH["FREE_UNITS"]:
                        credit.add(CreditLedger.Kind.FREE, free)
        except IntegrityError:
            raise ApiError("phone_taken", "لهذا الرقم حساب من قبل. سجّل الدخول.", 409) from None
        return Response({"login": user.login}, 201)


class PersonView(TenantView):
    """Only for one person's account. For an organisation these addresses do not exist."""

    roles = {Role.ADMIN}

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if self.actor.tenant.kind != Tenant.Kind.INDIVIDUAL:
            raise ApiError("not_found", "العنصر غير موجود.", 404)


class Credit(PersonView):
    def get(self, request):
        return Response(
            {
                "balance": credit.balance(),
                "unit_price": settings.ARCHIVAH["UNIT_PRICE_MINOR"],
                "keep_days": settings.ARCHIVAH["INDIVIDUAL_KEEP_DAYS"],
                "accounts": credit.accounts(),
                "topups": [
                    {"number": t.number, "reference": t.reference, "amount": t.amount, "status": t.status,
                     "at": t.created_at}
                    for t in TopUp.objects.order_by("-created_at")[:20]
                ],
                "entries": [
                    {"kind": e.kind, "units": e.units, "balance": e.balance, "at": e.at}
                    for e in CreditLedger.objects.order_by("-position")[:50]
                ],
            }
        )  # fmt: skip


class TopUpData(serializers.Serializer):
    account_id = serializers.UUIDField()
    reference = serializers.CharField(max_length=80)
    amount = serializers.IntegerField(min_value=1, max_value=10**15)
    paid_on = serializers.DateField()

    validate_reference = ClaimData.validate_reference
    validate_paid_on = ClaimData.validate_paid_on


class TopUps(PersonView):
    def post(self, request):
        parsed = TopUpData(data=request.data)
        parsed.is_valid(raise_exception=True)

        def work():
            row = credit.top_up(self.actor, dict(parsed.validated_data))
            return {"number": row.number, "status": row.status}

        return once(request, work)


class Purge(PersonView):
    def post(self, request, document_id):
        purge.purge(document_id, self.actor)
        return Response({"id": str(document_id)})
