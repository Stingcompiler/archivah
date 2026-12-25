"""Claims entered on a device, with or without a network (ARCHITECTURE 4.4)."""

from core import files
from core.auth import WRITERS, Actor
from core.models import has_feature
from core.sync import EntityKind, Op, Rejected, registry

from . import api, decisions, readings
from .matching import scope
from .models import PaymentClaim

registry.kinds["paymentclaim"] = EntityKind(
    find=lambda claim_id: PaymentClaim.objects.select_related("payer").filter(id=claim_id).first(),
    serialize=api.describe_claim,
    scope=scope,
)
registry.scopes["claims:mine"] = lambda actor: f"claims:{actor.user.id}"


class ClaimPayload(api.ClaimData):
    capture_id = api.serializers.UUIDField(allow_null=True, default=None)


@registry.op("claim.create", "paymentclaim")
def create(actor: Actor, op: Op):
    if actor.role not in WRITERS or not has_feature(actor.tenant.id, "payments"):
        raise Rejected("permission_denied", "لا تسمح صلاحيتك بهذا الفعل.")
    parsed = ClaimPayload(data=op.payload)
    if not parsed.is_valid():
        names = {"reference": "رقم العملية", "amount": "المبلغ", "paid_on": "التاريخ"}
        wrong = "، ".join(v for k, v in names.items() if k in parsed.errors) or "اسم الدافع"
        raise Rejected("invalid_payload", f"راجع هذه الحقول ثم أعد الإدخال: {wrong}.")
    data = parsed.validated_data
    if PaymentClaim.unscoped.filter(id=op.entity_id).exists():
        raise Rejected("id_taken", "المعرّف مستخدم من قبل.")
    file = None
    if data["capture_id"]:
        file = files.upload_by_key(actor, data["capture_id"])
        if file is None:
            raise Rejected("picture_missing", "لم تصل صورة الإشعار. أعد إدخال المطالبة.")
    try:
        claim = api.new_claim(
            data, id=op.entity_id, file=file, source=PaymentClaim.Source.STAFF, created_by=actor.user,
            created_at_device=op.created_at_device,
        )  # fmt: skip
    except api.ApiError as why:
        raise Rejected(why.code, why.message_ar) from why
    claim = decisions.create(actor, claim)
    if file:
        readings.ask(file)  # for whoever reviews it: what the picture says beside what was typed
    return claim
