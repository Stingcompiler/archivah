"""Payments over HTTP. The rules live in statements, matching and decisions."""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response

from core import files
from core.auth import API, FINANCE, READERS, WRITERS
from core.errors import ApiError
from core.idempotency import once
from core.journal import audit
from core.models import AuditEntry, FileObject, Role, tenant_settings
from core.paging import page
from core.tenant_view import TenantView
from core.text import latin_digits
from links.keys import KeyThrottle

from . import decisions, matching, readings, reports, statements
from .models import OPEN, Allocation, BankAccount, BankTransaction, ClaimReading, Payer, PaymentClaim, StatementImport
from .parsers import pdf, table

ENTRY = frozenset({Role.ENTRY})


def missing():
    return ApiError("not_found", "العنصر غير موجود.", 404)


class PaymentsView(TenantView):
    feature = "payments"
    throttle_classes = [KeyThrottle]

    def check(self, serializer, **options) -> dict:
        data = serializer(data=self.request.data, **options)
        data.is_valid(raise_exception=True)
        return data.validated_data


# ------------------------------------------------------------------ accounts


class AccountData(serializers.Serializer):
    bank = serializers.CharField(max_length=120)
    number = serializers.CharField(max_length=60)
    holder = serializers.CharField(max_length=200, allow_blank=True, default="")
    currency = serializers.RegexField(r"^[A-Z]{3}$", default="SDG")

    def validate_number(self, value):
        return latin_digits(value)


def describe_account(a: BankAccount) -> dict:
    return {"id": str(a.id), "bank": a.bank, "number": a.number, "holder": a.holder, "currency": a.currency,
            "active": a.active}  # fmt: skip


class Accounts(PaymentsView):
    roles = {"GET": READERS | ENTRY, "POST": {Role.ADMIN}}

    def get(self, request):
        return Response({"accounts": [describe_account(a) for a in BankAccount.objects.order_by("created_at")]})

    def post(self, request):
        data = self.check(AccountData)

        def work():
            row = BankAccount(**data)
            try:
                with transaction.atomic():
                    row.save()
            except IntegrityError:
                raise ApiError("account_exists", "هذا الحساب مضاف من قبل.", 409) from None
            audit("account.added", row, actor=self.actor)
            return describe_account(row)

        return once(request, work)


class AccountActive(PaymentsView):
    roles = {Role.ADMIN}

    def post(self, request, account_id):
        active = self.check(type("Data", (serializers.Serializer,), {"active": serializers.BooleanField()}))["active"]
        with transaction.atomic():
            row = BankAccount.objects.select_for_update().filter(id=account_id).first()
            if row is None:
                raise missing()
            row.active = active
            row.save(update_fields=["active"])
            audit("account.changed", row, actor=self.actor, data={"active": active})
        return Response(describe_account(row))


# ---------------------------------------------------------------- statements


def describe_import(i: StatementImport) -> dict:
    return {
        "id": str(i.id), "account": describe_account(i.account), "file_name": i.file_name, "status": i.status,
        "problem": i.problem, "warnings": i.warnings, "columns": i.columns, "period_from": i.period_from,
        "period_to": i.period_to, "opening_balance": i.opening_balance, "closing_balance": i.closing_balance,
        "rows_total": i.rows_total, "rows_new": i.rows_new, "claims_matched": i.claims_matched,
        "created_at": i.created_at,
        "voided": {"at": i.voided_at, "by": i.voided_by.name, "note": i.void_note} if i.voided_at else None,
    }  # fmt: skip


class StatementData(serializers.Serializer):
    account_id = serializers.UUIDField()
    file_id = serializers.UUIDField()
    file_name = serializers.CharField(max_length=200, allow_blank=True, default="")


class Statements(PaymentsView):
    roles = {"GET": READERS, "POST": FINANCE}

    def get(self, request):
        rows = StatementImport.objects.select_related("account", "voided_by").order_by("-id")
        return Response(page(request, rows, describe_import, "statements"))

    def post(self, request):
        data = self.check(StatementData)
        account = BankAccount.objects.filter(id=data["account_id"], active=True).first()
        file = FileObject.objects.filter(id=data["file_id"]).first()
        if account is None or file is None:
            raise missing()
        return once(request, lambda: describe_import(statements.start(self.actor, account, file, data["file_name"])))


class StatementState(PaymentsView):
    roles = READERS

    def get(self, request, import_id):
        row = StatementImport.objects.select_related("account", "voided_by").filter(id=import_id).first()
        if row is None:
            raise missing()
        return Response(describe_import(row))


class StatementColumns(PaymentsView):
    roles = FINANCE

    def post(self, request, import_id):
        body = request.data if isinstance(request.data, dict) else {}
        if "date_order" in body:
            return Response(describe_import(statements.choose_date_order(self.actor, import_id, body["date_order"])))
        roles = body.get("roles")
        return Response(describe_import(statements.choose_columns(self.actor, import_id, roles)))


class VoidStatement(PaymentsView):
    roles = FINANCE

    def post(self, request, import_id):
        note = self.check(
            type("Data", (serializers.Serializer,), {"note": serializers.CharField(max_length=500, allow_blank=True)})
        )["note"].strip()
        return Response(describe_import(statements.void(self.actor, import_id, note)))


# -------------------------------------------------------------------- claims


def describe_claim(c: PaymentClaim) -> dict:
    """Safe for every role and for a device: nothing in it comes from a bank row (R13)."""
    return {
        "id": str(c.id), "number": c.number, "payer_id": c.payer.external_id if c.payer else c.payer_number,
        "payer_name": c.payer_name, "account_id": str(c.account_id) if c.account_id else None,
        "reference": c.reference, "amount": c.amount, "currency": c.currency, "paid_on": c.paid_on.isoformat(),
        "purpose": c.purpose, "external_id": c.external_id, "file_id": str(c.file_id) if c.file_id else None,
        "source": c.source, "status": c.status, "reason": c.reason, "note": c.decision_note, "version": c.version,
        "created_at": c.created_at.isoformat(), "updated_at": c.updated_at.isoformat(),
    }  # fmt: skip


def describe_row(t: BankTransaction) -> dict:
    return {"id": str(t.id), "account_id": str(t.account_id), "date": t.date, "description": t.description,
            "reference": t.reference, "credit": t.credit, "free": t.free}  # fmt: skip


class ClaimData(serializers.Serializer):
    payer_id = serializers.CharField(max_length=80, allow_blank=True, default="")
    payer_name = serializers.CharField(max_length=200, allow_blank=True, default="")
    account_id = serializers.UUIDField(allow_null=True, default=None)
    reference = serializers.CharField(max_length=80)
    amount = serializers.IntegerField(min_value=1, max_value=10**15)  # smallest unit (I7)
    currency = serializers.RegexField(r"^[A-Z]{3}$", default="SDG")
    paid_on = serializers.DateField()
    purpose = serializers.CharField(max_length=200, allow_blank=True, default="")
    external_id = serializers.CharField(max_length=80, allow_blank=True, default="")

    def validate_reference(self, value):
        if len(key := statements.reference_key(value)) < 4 or not any(c.isdigit() for c in key):
            raise serializers.ValidationError("reference")
        return value

    def validate_paid_on(self, value):
        if value > timezone.now().date() + timedelta(days=1):  # the payer's day may already have turned
            raise serializers.ValidationError("future")
        if value < timezone.now().date() - timedelta(days=5 * 366):
            raise serializers.ValidationError("too old")
        return value

    def validate(self, data):
        if not data["payer_id"] and not data["payer_name"]:
            raise serializers.ValidationError("payer")
        return data


def new_claim(data: dict, **more) -> PaymentClaim:
    """An unsaved claim. An unknown payer number is not an error here: the name says who it is."""
    payer = Payer.objects.filter(external_id=latin_digits(data["payer_id"]).strip(), active=True).first()
    account = None
    if data["account_id"]:
        account = BankAccount.objects.filter(id=data["account_id"], active=True).first()
        if account is None:
            raise ApiError("not_found", "الحساب البنكي غير موجود.", 404)
    return PaymentClaim(
        payer=payer if data["payer_id"] else None,
        payer_number="" if payer else latin_digits(data["payer_id"]).strip(),
        payer_name=payer.name if payer and data["payer_id"] else data["payer_name"] or data["payer_id"],
        account=account, reference=data["reference"], reference_key=statements.reference_key(data["reference"]),
        amount=data["amount"], currency=account.currency if account else data["currency"], paid_on=data["paid_on"],
        purpose=data["purpose"], external_id=data["external_id"], **more,
    )  # fmt: skip


LISTS = {
    "review": Q(status="needs_review"),
    "matched": Q(status="matched"),
    "awaiting": Q(status="awaiting_statement"),
    "confirmed": Q(status="confirmed"),
    "ended": Q(status__in=("rejected", "reversed")),
}


class Claims(PaymentsView):
    roles = {"GET": READERS | ENTRY | {API}, "POST": {API}}  # people send theirs through the sync

    def visible(self):
        rows = PaymentClaim.objects.select_related("payer")
        if self.actor.role == Role.ENTRY:
            rows = rows.filter(created_by=self.actor.user)
        return rows

    def get(self, request):
        ask, rows = request.query_params, self.visible()
        if q := latin_digits(ask.get("q", "")).strip():
            key = statements.reference_key(q)
            rows = rows.filter(
                Q(reference_key__startswith=key) | Q(payer_name__icontains=q) | Q(payer__external_id=q)
                | Q(payer_number=q)
                | (Q(number=int(q)) if q.isdigit() and len(q) < 9 else Q())
            )  # fmt: skip
        counted = rows
        if ask.get("list") in LISTS:
            rows = rows.filter(LISTS[ask["list"]])
        if ask.get("reason") in PaymentClaim.Reason.values:
            rows = rows.filter(reason=ask["reason"])
        if external := ask.get("external_id"):
            rows = rows.filter(external_id=external)
        body = page(request, rows.order_by("-number"), describe_claim, "claims", key="number")
        if not ask.get("cursor"):
            body["counts"] = counted.aggregate(**{name: Count("id", filter=q) for name, q in LISTS.items()})
            body["reasons"] = dict(
                counted.filter(LISTS["review"]).values_list("reason").annotate(n=Count("id")).order_by()
            )
        return Response(body)

    def post(self, request):
        data = self.check(ClaimData)

        def work():
            claim = new_claim(data, source=PaymentClaim.Source.API)
            return describe_claim(decisions.create(self.actor, claim))

        return once(request, work)


class Claim(PaymentsView):
    roles = READERS | ENTRY | {API}

    def get(self, request, claim_id):
        claim = Claims.visible(self).filter(id=claim_id).first()
        if claim is None:
            raise missing()
        body = {"claim": describe_claim(claim)}
        if self.actor.role in (API, Role.ENTRY):
            return Response(body)
        days = tenant_settings().match_window_days
        rows = matching.rows_for(claim).filter(free__gt=0)
        rows = rows.filter(
            Q(tokens__contains=[claim.reference_key]) | Q(id=claim.candidate_id)
            | Q(id__in=matching.near(claim, max(days, 7)).values("id"))
        )  # fmt: skip
        same = PaymentClaim.objects.select_related("payer").filter(reference_key=claim.reference_key)
        reading = ClaimReading.objects.filter(file=claim.file_id, status="done").first() if claim.file_id else None
        given = Allocation.objects.filter(claim=claim).order_by("id")
        taken = {
            t.id: t
            for t in matching.with_free(BankTransaction.objects.filter(id__in=[g.transaction_id for g in given]))
        }
        history = AuditEntry.objects.select_related("actor").filter(entity_type="paymentclaim", entity_id=claim.id)
        body |= {
            "candidates": [
                describe_row(t) | {"by": "reference" if claim.reference_key in t.tokens else "amount_and_date"}
                for t in rows.order_by("date", "id")[:20]
            ],
            "same_reference": [describe_claim(c) for c in same.exclude(id=claim.id)[:10]],
            "allocations": [
                {"amount": g.amount, "reversed": g.reversed_at is not None,
                 "row": describe_row(taken[g.transaction_id])}
                for g in given
            ],
            "reading": reading and readings.describe(reading),
            "history": [
                {"action": h.action, "at": h.at, "by": h.actor and h.actor.name, "note": h.data.get("note", "")}
                for h in history.order_by("at")
            ],
        }  # fmt: skip
        return Response(body)


class AllocationData(serializers.Serializer):
    transaction_id = serializers.UUIDField()
    amount = serializers.IntegerField(min_value=1, max_value=10**15)


class DecisionData(serializers.Serializer):
    version = serializers.IntegerField(min_value=1)
    note = serializers.CharField(max_length=500, allow_blank=True, default="")
    allocations = AllocationData(many=True, required=False)
    accept_difference = serializers.BooleanField(default=False)


class Decide(PaymentsView):
    roles = FINANCE

    def post(self, request, claim_id, action):
        data = self.check(DecisionData)
        version, note = data["version"], data["note"]
        if action == "confirm":
            claim = decisions.confirm(self.actor, claim_id, version=version, allocations=data.get("allocations"),
                                      note=note, accept_difference=data["accept_difference"])  # fmt: skip
        else:
            claim = {"reject": decisions.reject, "reverse": decisions.reverse}[action](
                self.actor, claim_id, version=version, note=note
            )
        return Response({"claim": describe_claim(claim)})


class ConfirmMany(PaymentsView):
    """Accept many exact matches at once. Each stands alone: one that changed meanwhile stops no other."""

    roles = FINANCE

    def post(self, request):
        ids = self.check(
            type("Data", (serializers.Serializer,),
                 {"ids": serializers.ListField(child=serializers.UUIDField(), max_length=200, allow_empty=False)})
        )["ids"]  # fmt: skip
        done, left = [], []
        for claim_id in dict.fromkeys(ids):
            try:
                decisions.confirm(self.actor, claim_id)
                done.append(str(claim_id))
            except ApiError as why:
                left.append({"id": str(claim_id), "code": why.code, "message_ar": why.message_ar})
        return Response({"confirmed": done, "left": left})


# -------------------------------------------------------------- transactions


class Transactions(PaymentsView):
    roles = FINANCE | {Role.REVIEWER, API}

    def get(self, request):
        if self.actor.key and not self.actor.key.can_read_transactions:
            raise ApiError("permission_denied", "هذا المفتاح لا يقرأ حركات الكشف.", 403)
        ask, rows = request.query_params, matching.with_free().filter(credit__gt=0)
        if ask.get("unclaimed") == "true":
            limit = timezone.now().date() - timedelta(days=tenant_settings().unclaimed_after_days)
            wanted = PaymentClaim.objects.filter(status__in=OPEN).exclude(candidate=None).values("candidate")
            rows = rows.filter(free=F("credit"), date__lte=limit).exclude(id__in=wanted)
        if ask.get("free") == "true":
            rows = rows.filter(free__gt=0)
        if q := latin_digits(ask.get("q", "")).strip():
            amount = None
            try:
                amount = pdf.parse_money(q)[0]
            except ValueError:
                pass
            rows = rows.filter(
                Q(tokens__contains=[statements.reference_key(q)]) | Q(description__icontains=q)
                | (Q(credit=amount) if amount else Q())
            )  # fmt: skip
        return Response(page(request, rows.order_by("-date", "-id"), describe_row, "transactions", key=("date", "id")))


# -------------------------------------------------------------------- payers


class PayerData(serializers.Serializer):
    external_id = serializers.CharField(max_length=80)
    name = serializers.CharField(max_length=200)
    phone = serializers.CharField(max_length=30, allow_blank=True, default="")

    def validate_external_id(self, value):
        return latin_digits(value).strip()


def save_payers(actor, rows: list[dict]) -> dict:
    """Adds the new ones and updates the known ones by their number. Removes nobody."""
    with transaction.atomic():
        known = set(
            Payer.objects.filter(external_id__in=[r["external_id"] for r in rows]).values_list("external_id", flat=True)
        )
        Payer.objects.bulk_create(
            [Payer(tenant_id=actor.tenant.id, **r) for r in rows], batch_size=1000, update_conflicts=True,
            unique_fields=["tenant", "external_id"], update_fields=["name", "phone"],
        )  # fmt: skip
        audit("payers.saved", actor.tenant, actor=actor, data={"rows": len(rows)})
    return {"added": len(rows) - len(known), "updated": len(known)}


class Payers(PaymentsView):
    roles = {"GET": READERS | ENTRY, "POST": {Role.ADMIN, Role.FINANCE, API}}

    def get(self, request):
        rows = Payer.objects.filter(active=True)
        if q := latin_digits(request.query_params.get("q", "")).strip():
            rows = rows.filter(Q(external_id__startswith=q) | Q(name__icontains=q))
        describe = lambda p: {"id": str(p.id), "external_id": p.external_id, "name": p.name, "phone": p.phone}  # noqa: E731
        body = page(request, rows.order_by("external_id"), describe, "payers", key="external_id", down=False)
        return Response(body | {"total": Payer.objects.filter(active=True).count()})

    def post(self, request):
        rows = request.data.get("payers") if isinstance(request.data, dict) else None
        data = PayerData(data=rows, many=True, max_length=1000, allow_empty=False)
        data.is_valid(raise_exception=True)
        if len({r["external_id"] for r in data.validated_data}) != len(data.validated_data):
            raise ApiError("repeated", "رقم دافع مكرر في القائمة.")
        return once(request, lambda: save_payers(self.actor, data.validated_data))


PAYER_WORDS = {
    "external_id": ("الرقم الجامعي", "رقم الطالب", "رقم الدافع", "الرقم", "رقم", "المعرف", "الكود", "id", "number",
                    "student id", "code"),
    "name": ("اسم الطالب", "الاسم الكامل", "اسم الدافع", "الاسم", "اسم", "name", "full name", "student name"),
    "phone": ("رقم الهاتف", "الهاتف", "هاتف", "الجوال", "الموبايل", "phone", "mobile"),
}  # fmt: skip


class ImportPayers(PaymentsView):
    roles = FINANCE

    def post(self, request):
        file = FileObject.objects.filter(id=request.data.get("file_id"), purpose=files.TABLE).first()
        if file is None or file.content_type == "application/pdf":
            raise ApiError("not_a_list", "ارفع القائمة بصيغة Excel أو CSV.")
        try:
            rows = table.rows_of(files.read(file))
        except table.BadTable as why:
            raise ApiError("bad_table", str(why)) from why
        plain = lambda t: pdf._fold(t)  # noqa: E731
        words = {role: {plain(w) for w in names} for role, names in PAYER_WORDS.items()}
        for start, row in enumerate(rows[:20]):  # noqa: B007
            at = {role: i for role, names in words.items() for i, c in enumerate(row) if plain(c) in names}
            if "external_id" in at and "name" in at and at["external_id"] != at["name"]:
                break
        else:
            raise ApiError("no_header", "لم يُعثر على عمودي الرقم والاسم. اكتب في أول صف: الرقم، الاسم، الهاتف.")
        good, bad = {}, []
        for line, row in enumerate(rows[start + 1 :], start + 2):
            if not any(row):
                continue
            data = PayerData(data={role: row[i] for role, i in at.items()})
            if data.is_valid():
                good[data.validated_data["external_id"]] = dict(data.validated_data)
            else:
                bad.append(line)
        if not good:
            raise ApiError("empty", "لا توجد أسماء في الملف.")
        saved = once(request, lambda: save_payers(self.actor, list(good.values())))
        saved.data["skipped_lines"] = bad[:20]
        return saved


# ------------------------------------------------------- readings and reports


class Readings(PaymentsView):
    """Read a receipt picture. The answer fills the form; the person checks it (R15)."""

    roles = WRITERS

    def post(self, request):
        key = str(request.data.get("capture_id", ""))
        file = files.upload_by_key(self.actor, key)
        if file is None:
            raise missing()
        return Response(readings.describe(readings.ask(file)), 201)


class Reading(PaymentsView):
    roles = WRITERS

    def get(self, request, reading_id):
        row = ClaimReading.objects.select_related("file").filter(id=reading_id).first()
        if row is None or not files.visible(self.actor, row.file):
            raise missing()
        return Response(readings.describe(row))


class Report(PaymentsView):
    roles = READERS

    def get(self, request):
        ask = reports.Ask(data=request.query_params)
        ask.is_valid(raise_exception=True)
        report = reports.build(self.actor.tenant.name, **ask.validated_data)
        if (kind := ask.validated_data["as_file"]) == "":
            return Response(report.as_json())
        content, content_type = report.as_file(kind)
        audit("report.exported", self.actor.tenant, actor=self.actor, data={"kind": kind})
        response = HttpResponse(content, content_type=content_type)
        name = f"archivah-{ask.validated_data['start']}-{ask.validated_data['end']}.{kind}"
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        response["Cache-Control"] = "no-store"
        return response
