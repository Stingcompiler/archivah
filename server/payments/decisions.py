"""Confirm, split, reject, reverse. Decided here, on the server, by a person (R1, R14)."""

from __future__ import annotations

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from core.auth import Actor
from core.errors import ApiError
from core.events import emit
from core.invariants import halted
from core.journal import lock

from .matching import describe_event, judge, log, review_many, review_related, with_free
from .models import OPEN, Allocation, PaymentClaim

S = PaymentClaim.Status


def next_number() -> int:
    """Call with the payments lock held."""
    return (PaymentClaim.objects.aggregate(last=Max("number"))["last"] or 1000) + 1


def create(actor: Actor | None, claim: PaymentClaim) -> PaymentClaim:
    """Saves a new claim and judges it at once."""
    lock("payments")
    claim.number = next_number()
    claim.save(force_insert=True)
    log(claim, "claim.submitted", actor, source=claim.source)
    review_many(PaymentClaim.objects.filter(id=claim.id))
    claim.refresh_from_db()
    return claim


def _open(claim_id, version: int | None, allowed) -> PaymentClaim:
    lock("payments")
    claim = PaymentClaim.objects.select_for_update().filter(id=claim_id).first()
    if claim is None:
        raise ApiError("not_found", "العنصر غير موجود.", 404)
    if claim.status not in allowed or (version is not None and claim.version != version):
        raise ApiError("claim_changed", "تغيّرت المطالبة منذ فتحتها. راجعها من جديد.", 409)
    return claim


def _change(actor, claim: PaymentClaim, status: str, note: str, **data) -> None:
    before = claim.status
    claim.status, claim.reason, claim.decision_note = status, "", note
    claim.version += 1
    claim.save(update_fields=["status", "reason", "decision_note", "version", "updated_at"])
    log(claim, f"claim.{status}", actor, before=before, note=note, **data)


def settle(actor: Actor | None, claim: PaymentClaim, parts: list, note: str) -> None:
    for row, amount in parts:
        Allocation(transaction=row, claim=claim, amount=amount, created_by=actor and actor.user).save()
    _change(actor, claim, S.CONFIRMED, note, amount=sum(a for _, a in parts))
    emit("claim.confirmed", describe_event(claim))


def confirm(actor: Actor, claim_id, *, version=None, allocations=None, note="", accept_difference=False):
    """Without `allocations` it accepts the exact match the rules found."""
    if halted():
        raise ApiError("halted", "الاعتماد موقوف: وجد الفحص الدوري خللاً في البيانات. تواصل مع الدعم.", 503)
    with transaction.atomic():
        claim = _open(claim_id, version, OPEN)
        if allocations is None:
            if claim.status != S.MATCHED or judge(claim, 0).status != S.MATCHED:  # it may have changed since
                raise ApiError("choose_rows", "اختر الحركة البنكية التي تثبت هذا السداد.")
            allocations = [{"transaction_id": claim.candidate_id, "amount": claim.amount}]
        elif not note:
            raise ApiError("reason_required", "اكتب سبب القرار.")
        wanted = {a["transaction_id"]: a["amount"] for a in allocations}
        if len(wanted) != len(allocations) or not wanted:
            raise ApiError("invalid", "اختر كل حركة مرة واحدة.")
        rows = {r.id: r for r in with_free().select_related("account").filter(id__in=wanted, credit__gt=0)}
        if set(rows) != set(wanted):
            raise ApiError("not_found", "الحركة غير موجودة.", 404)
        for row_id, amount in wanted.items():
            if rows[row_id].account.currency != claim.currency:
                raise ApiError("currency_differs", "عملة الحركة غير عملة المطالبة.")  # D8
            if amount > rows[row_id].free:
                raise ApiError("not_enough", "المتبقي من هذه الحركة أقل من المبلغ المطلوب.", 409)
        if sum(wanted.values()) != claim.amount and not accept_difference:
            raise ApiError("sum_differs", "مجموع المخصص لا يساوي مبلغ المطالبة.", 409)
        settle(actor, claim, [(rows[i], wanted[i]) for i in sorted(wanted)], note)
        review_related(claim, rows.values())
    return claim


def reject(actor: Actor, claim_id, *, version=None, note=""):
    if not note:
        raise ApiError("reason_required", "اكتب سبب القرار.")
    with transaction.atomic():
        claim = _open(claim_id, version, OPEN)
        _change(actor, claim, S.REJECTED, note)
        emit("claim.rejected", describe_event(claim))
        review_related(claim, [claim.candidate] if claim.candidate_id else [])
    return claim


def reverse(actor: Actor, claim_id, *, version=None, note=""):
    if not note:
        raise ApiError("reason_required", "اكتب سبب القرار.")
    with transaction.atomic():
        claim = _open(claim_id, version, (S.CONFIRMED,))
        given = list(claim.allocations.select_related("transaction").filter(reversed_at=None))
        _change(actor, claim, S.REVERSED, note)
        for part in given:
            part.reversed_at = timezone.now()
            part.save(update_fields=["reversed_at"])
        emit("claim.reversed", describe_event(claim))
        review_related(claim, [p.transaction for p in given])
    return claim
