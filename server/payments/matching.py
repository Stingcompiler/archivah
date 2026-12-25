"""The matching rules (WORK_ORDER 6.4). They suggest; only an exact match may be confirmed without a person."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from django.db.models import Exists, F, OuterRef, Q, Sum
from django.db.models.functions import Coalesce

from core.events import emit
from core.invariants import halted
from core.journal import audit, lock, record_change
from core.models import tenant_settings

from .models import ENDED, OPEN, BankTransaction, PaymentClaim, StatementImport, StatementLine

S, R = PaymentClaim.Status, PaymentClaim.Reason


@dataclass(frozen=True)
class Outcome:
    status: str
    reason: str = ""
    candidate: BankTransaction | None = None


def standing():
    """Bank rows that a statement still vouches for. A row of a voided one comes back when another statement has it."""
    lines = StatementLine.objects.filter(transaction=OuterRef("pk"), statement__status=StatementImport.Status.IMPORTED)
    return BankTransaction.objects.filter(Exists(lines))


def with_free(rows=None):
    """Rows with `free`: what is left of each to give."""
    used = Sum("allocations__amount", filter=Q(allocations__reversed_at=None))
    return (standing() if rows is None else rows).annotate(free=F("credit") - Coalesce(used, 0))


def rows_for(claim: PaymentClaim):
    rows = with_free().filter(credit__gt=0, account__currency=claim.currency)
    return rows.filter(account=claim.account_id) if claim.account_id else rows


def near(claim: PaymentClaim, days: int):
    """Same amount, near the same day, and nothing of it given yet. A suggestion at most (R2)."""
    return rows_for(claim).filter(
        credit=claim.amount,
        free=F("credit"),
        date__range=(claim.paid_on - timedelta(days=days), claim.paid_on + timedelta(days=days)),
    )


def covered(claim: PaymentClaim) -> bool:
    found = StatementImport.objects.filter(
        status=StatementImport.Status.IMPORTED, account__currency=claim.currency,
        period_from__lte=claim.paid_on, period_to__gte=claim.paid_on,
    )  # fmt: skip
    return (found.filter(account=claim.account_id) if claim.account_id else found).exists()


def twins(row: BankTransaction):
    """The same movement under another account, when a file was brought in under both by mistake."""
    return with_free().filter(
        date=row.date, debit=row.debit, credit=row.credit, balance=row.balance, tokens__overlap=row.tokens
    ).exclude(account=row.account_id)  # fmt: skip


def untouched(claim: PaymentClaim) -> bool:
    """Neither the reference nor the bank row has a history. Money that was sent back, or a claim that was refused,
    is a reason for a person to look: the next claim with that reference is never confirmed by itself."""
    same = PaymentClaim.objects.filter(reference_key=claim.reference_key).exclude(id=claim.id)
    return not same.exists() and not claim.candidate.allocations.exists()


def judge(claim: PaymentClaim, days: int) -> Outcome:
    # In every account: one statement may have been brought in under two of them.
    others = PaymentClaim.objects.filter(reference_key=claim.reference_key, number__lt=claim.number)
    if others.exclude(status__in=ENDED).exists():
        return Outcome(S.NEEDS_REVIEW, R.DUPLICATE)
    rows = list(rows_for(claim).filter(tokens__contains=[claim.reference_key])[:5])
    exact = [r for r in rows if r.credit == claim.amount]
    if len(exact) == 1 and len(rows) == 1:
        row = exact[0]
        given = row.free != row.credit or twins(row).exclude(free=F("credit")).exists()
        return Outcome(S.NEEDS_REVIEW, R.ALREADY_USED, row) if given else Outcome(S.MATCHED, "", row)
    if len(rows) > 1:
        return Outcome(S.NEEDS_REVIEW, R.SEVERAL_ROWS)
    if rows:
        return Outcome(S.NEEDS_REVIEW, R.AMOUNT_DIFFERS, rows[0])
    # A row whose reference another claim gives is that claim's row, not a suggestion for this one.
    alike = [
        r for r in near(claim, days)[:20]
        if not PaymentClaim.objects.filter(reference_key__in=r.tokens).exclude(status__in=ENDED).exists()
    ]  # fmt: skip
    if len(alike) == 1:
        return Outcome(S.NEEDS_REVIEW, R.SUGGESTION, alike[0])
    return Outcome(S.NEEDS_REVIEW, R.NOT_FOUND) if covered(claim) else Outcome(S.AWAITING)


def scope(claim: PaymentClaim) -> str:
    return f"claims:{claim.created_by_id or 'none'}"


def log(claim: PaymentClaim, action: str, actor=None, **data) -> None:
    audit(action, claim, actor=actor, version=claim.version, data=data)
    record_change(claim, scope(claim))


def describe_event(claim: PaymentClaim) -> dict:
    """What a client system is told. No bank rows."""
    given = claim.allocations.filter(reversed_at=None).aggregate(s=Sum("amount"))["s"]
    return {
        "claim_id": str(claim.id),
        "number": claim.number,
        "external_id": claim.external_id,
        "payer_id": claim.payer.external_id if claim.payer else None,
        "reference": claim.reference,
        "amount": claim.amount,
        "confirmed_amount": given,
        "currency": claim.currency,
        "status": claim.status,
        "reason": claim.reason,
        "note": claim.decision_note,
    }


def review(claim: PaymentClaim, days: int, auto: bool) -> PaymentClaim:
    """Judge an open claim again. Call with the payments lock held."""
    found = judge(claim, days)
    if (claim.status, claim.reason, claim.candidate_id) == (
        found.status, found.reason, found.candidate and found.candidate.id,
    ):  # fmt: skip
        return claim
    before = claim.status
    claim.status, claim.reason, claim.candidate = found.status, found.reason, found.candidate
    claim.version += 1
    claim.save(update_fields=["status", "reason", "candidate", "version", "updated_at"])
    log(claim, f"claim.{found.status}", before=before, reason=found.reason)
    if found.status == S.NEEDS_REVIEW:
        emit("claim.needs_review", describe_event(claim))
    elif found.status == S.MATCHED and auto and untouched(claim):
        from .decisions import settle

        settle(None, claim, [(claim.candidate, claim.amount)], note="")
    return claim


def review_many(claims) -> int:
    """How many of them are matched now and were not before."""
    options, matched = tenant_settings(), 0
    auto = options.auto_confirm and not halted()
    lock("payments")
    for claim in claims.filter(status__in=OPEN).select_related("payer").order_by("number"):
        was = claim.status
        review(claim, options.match_window_days, auto)
        matched += was != S.MATCHED and claim.status in (S.MATCHED, S.CONFIRMED)
    return matched


def review_all() -> int:
    return review_many(PaymentClaim.objects.all())


def review_related(claim: PaymentClaim, rows) -> None:
    """After a decision: claims with the same reference, or that looked at the same bank rows."""
    review_many(
        PaymentClaim.objects.filter(
            Q(reference_key=claim.reference_key) | Q(candidate__in=[r.id for r in rows])
        ).exclude(id=claim.id)
    )
