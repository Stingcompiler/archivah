from __future__ import annotations

import uuid

from django.conf import settings
from django.db import DatabaseError, transaction

from core import events
from core.auth import Actor
from core.errors import ApiError
from core.journal import audit
from core.models import Tenant
from core.tenancy import current_tenant_id, tenant_context
from payments import api as payments
from payments import decisions
from payments.models import BankAccount, PaymentClaim

from .models import CreditLedger, TopUp

K = CreditLedger.Kind
MARK = "topup:"


def balance() -> int:
    return CreditLedger.objects.order_by("-position").values_list("balance", flat=True).first() or 0


def add(kind: str, units: int, about=None) -> CreditLedger:
    row = CreditLedger(kind=kind, units=units, about=about)
    row.save(force_insert=True)
    audit(f"credit.{kind}", row, data={"units": units})
    return row


def spend(units: int, about) -> None:
    """Call inside the transaction that adds the document: both happen or neither."""
    try:
        with transaction.atomic():
            add(K.SPENT, -units, about)
    except DatabaseError as why:
        if "ledger_never_negative" not in str(why):
            raise
        raise ApiError("no_credit", f"رصيدك {balance()} صفحة، والمستند {units}. اشحن رصيدك أولاً.", 402) from why


def platform() -> uuid.UUID | None:
    """The organisation whose bank account receives top-ups, once the owner has set it and a price (G3)."""
    try:
        return uuid.UUID(settings.ARCHIVAH["PLATFORM_TENANT"]) if settings.ARCHIVAH["UNIT_PRICE_MINOR"] > 0 else None
    except ValueError:
        return None


def accounts() -> list[dict]:
    if not (home := platform()):
        return []
    with tenant_context(home):
        return [payments.describe_account(a) for a in BankAccount.objects.filter(active=True).order_by("created_at")]


def top_up(actor: Actor, data: dict) -> TopUp:
    """A claim in the platform's organisation. Matching it with the platform's statement adds the units."""
    if not (home := platform()):
        raise ApiError("topup_closed", "شحن الرصيد غير متاح الآن.", 409)
    person = actor.tenant
    full = data | {"payer_id": "", "payer_name": person.name, "purpose": "شحن رصيد", "currency": "SDG",
                   "external_id": f"{MARK}{person.id}"}  # fmt: skip
    with transaction.atomic():
        with tenant_context(home):
            claim = payments.new_claim(full, source=PaymentClaim.Source.API)
            claim = decisions.create(None, claim)
        row = TopUp(claim_id=claim.id, number=claim.number, reference=claim.reference, amount=claim.amount,
                    unit_price=settings.ARCHIVAH["UNIT_PRICE_MINOR"])  # fmt: skip
        row.save()
        audit("topup.sent", row, actor=actor)
        if claim.status == PaymentClaim.Status.CONFIRMED:  # confirmed before the row existed
            _settle(row, claim.amount)
    return row


def _settle(row: TopUp, amount: int) -> None:
    row.status = TopUp.Status.CREDITED
    row.save(update_fields=["status"])
    if units := amount // row.unit_price:
        add(K.TOPUP, units, row.id)


def on_claim(name: str, data: dict) -> None:
    """The platform's staff confirmed, rejected or reversed a top-up's claim."""
    if not data.get("external_id", "").startswith(MARK) or current_tenant_id() != platform():
        return
    person = Tenant.objects.filter(id=data["external_id"].removeprefix(MARK), kind=Tenant.Kind.INDIVIDUAL).first()
    if person is None:
        return
    with tenant_context(person.id):
        row = TopUp.objects.select_for_update().filter(claim_id=data["claim_id"]).first()
        if row is None:
            return
        if name == "claim.confirmed" and row.status == TopUp.Status.WAITING:
            _settle(row, data["confirmed_amount"])
        elif name == "claim.rejected" and row.status == TopUp.Status.WAITING:
            row.status = TopUp.Status.REJECTED
            row.save(update_fields=["status"])
            audit("topup.rejected", row)
        elif name == "claim.reversed" and row.status == TopUp.Status.CREDITED:
            row.status = TopUp.Status.REVERSED
            row.save(update_fields=["status"])
            audit("topup.reversed", row)
            given = CreditLedger.objects.filter(kind=K.TOPUP, about=row.id).first()
            # What was already used cannot be taken back: the balance stops at zero.
            if given and (units := min(given.units, balance())):
                add(K.REVERSED, -units, row.id)


events.listeners.append(on_claim)
