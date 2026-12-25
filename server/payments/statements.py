"""Bringing a statement in: read, check the balances, add only what is new (WORK_ORDER 6.3)."""

from __future__ import annotations

import io
import re
from collections import Counter, defaultdict
from datetime import timedelta
from typing import Protocol

from django.db import transaction
from django.utils import timezone

from core import files, jobs
from core.auth import Actor
from core.errors import ApiError
from core.journal import audit, lock
from core.models import FileObject

from .models import Allocation, BankAccount, BankTransaction, StatementImport, StatementLine
from .parsers import pdf, table


class StatementParser(Protocol):
    def __call__(self, content: bytes, account: BankAccount, order: str) -> pdf.Statement: ...


# By file type. A bank whose file the general readers cannot read gets its own reader here.
PARSERS: dict[str, StatementParser] = {
    "application/pdf": lambda content, account, order: pdf.read_statement(io.BytesIO(content), order),
    files.XLSX: lambda content, account, order: table.read(content, account.column_map, order),
    "text/csv": lambda content, account, order: table.read(content, account.column_map, order),
}


def reference_key(text: str) -> str:
    """R8 and Q5: Latin digits, no spaces, nothing else changed."""
    return re.sub(r"\s", "", pdf.clean(text))


def tokens(reference: str, description: str) -> list[str]:
    """Everything in the row that could be a reference. Shorter numbers would match by accident."""
    found = {reference_key(reference)[:80]}
    for text in (reference, description):
        text = pdf.clean(text)
        # As written, with line wraps closed, and with spaces inside a number closed.
        for form in (text, text.replace("\n", ""), re.sub(r"(?<=\d)\s+(?=\d)", "", text)):
            found |= {w for w in re.findall(r"[A-Za-z0-9]+", form) if sum(c.isdigit() for c in w) >= 6 and len(w) <= 80}
    return sorted(found - {""})


def start(actor: Actor, account: BankAccount, file: FileObject, name: str) -> StatementImport:
    if file.purpose != files.TABLE:
        raise ApiError("not_a_statement", "ارفع الملف من شاشة الكشوف.")
    row = StatementImport(account=account, file=file, file_name=name[:200], created_by=actor.user)
    row.save()
    audit("statement.uploaded", row, actor=actor)
    jobs.enqueue("statement.import", row.id)
    return row


def choose_columns(actor: Actor, import_id, roles) -> StatementImport:
    with transaction.atomic():
        row = StatementImport.objects.select_for_update().filter(id=import_id).first()
        if row is None or row.status != StatementImport.Status.NEEDS_COLUMNS or "header" not in row.columns:
            raise ApiError("not_found", "العنصر غير موجود.", 404)
        if not table.valid_columns(roles) or len(roles) != len(row.columns["header"]):
            raise ApiError("bad_columns", "حدد عمود التاريخ والرصيد، ومعهما المدين والدائن أو المبلغ، كلاً مرة واحدة.")
        account = BankAccount.objects.select_for_update().get(id=row.account_id)
        account.column_map = {**account.column_map, table.signature(row.columns["header"]): roles}
        account.save(update_fields=["column_map"])
        row.status, row.columns = StatementImport.Status.UPLOADED, None
        row.save(update_fields=["status", "columns"])
        audit("statement.columns_chosen", row, actor=actor)
        jobs.enqueue("statement.import", row.id)
    return row


def choose_date_order(actor: Actor, import_id, order) -> StatementImport:
    """The dates could be read two ways, and a person said which. Remembered for this account and type of file."""
    with transaction.atomic():
        row = StatementImport.objects.select_for_update().select_related("file").filter(id=import_id).first()
        if row is None or row.status != StatementImport.Status.NEEDS_COLUMNS or "dates" not in row.columns:
            raise ApiError("not_found", "العنصر غير موجود.", 404)
        if order not in ("day", "month"):
            raise ApiError("invalid", "اختر القراءة الصحيحة للتاريخ.")
        account = BankAccount.objects.select_for_update().get(id=row.account_id)
        account.date_orders = {**account.date_orders, row.file.content_type: order}
        account.save(update_fields=["date_orders"])
        row.status, row.columns = StatementImport.Status.UPLOADED, None
        row.save(update_fields=["status", "columns"])
        audit("statement.dates_chosen", row, actor=actor, data={"order": order})
        jobs.enqueue("statement.import", row.id)
    return row


def void(actor: Actor, import_id, note: str) -> StatementImport:
    """For a file brought in under the wrong account. Nothing is deleted (R3, I3): its rows stop being proof, unless
    another statement has them too. A row that proved a payment holds the statement until a person undoes that."""
    from . import matching

    if not note:
        raise ApiError("reason_required", "اكتب سبب القرار.")
    with transaction.atomic():
        lock("payments")
        row = StatementImport.objects.select_for_update().filter(id=import_id).first()
        if row is None:
            raise ApiError("not_found", "العنصر غير موجود.", 404)
        if row.status != StatementImport.Status.IMPORTED:
            raise ApiError("statement_changed", "تغيّرت حالة الكشف منذ فتحته. افتحه من جديد.", 409)
        row.status, row.void_note = StatementImport.Status.VOIDED, note
        row.voided_at, row.voided_by = timezone.now(), actor.user
        row.save(update_fields=["status", "void_note", "voided_at", "voided_by"])
        held = (
            Allocation.objects.filter(
                reversed_at=None, transaction__in=StatementLine.objects.filter(statement=row).values("transaction")
            )
            .exclude(transaction__in=matching.standing())
            .values_list("claim__number", flat=True)
        )
        if numbers := sorted(set(held)):
            shown = "، ".join(map(str, numbers[:5])) + (f"، و {len(numbers) - 5} غيرها" if len(numbers) > 5 else "")
            raise ApiError(
                "statement_used", f"اعتُمدت بحركات هذا الكشف مطالبات: {shown}. ألغِ اعتمادها أولاً ثم أبطل الكشف.", 409
            )
        audit("statement.voided", row, actor=actor, data={"note": note})
        matching.review_all()
    return row


def _ask(row: StatementImport, columns: dict) -> None:
    # These few cells are shown on screen while a person chooses. They leave with the choice.
    row.columns, row.status = columns, StatementImport.Status.NEEDS_COLUMNS
    with transaction.atomic():
        row.save(update_fields=["columns", "status"])
        audit("statement.question", row)


def _learn_order(row: StatementImport, proved: str) -> None:
    """A date past the 12th settles it for the next file. Two files that disagree settle nothing."""
    account, kind = BankAccount.objects.select_for_update().get(id=row.account_id), row.file.content_type
    if proved in ("day", "month") and account.date_orders.get(kind) != proved:
        if kind in account.date_orders:
            del account.date_orders[kind]
        else:
            account.date_orders[kind] = proved
        account.save(update_fields=["date_orders"])


def _reject(row: StatementImport, problem: str) -> None:
    row.status, row.problem = StatementImport.Status.REJECTED, problem
    row.save(update_fields=["status", "problem"])
    audit("statement.rejected", row)


def _failed(import_id, code: str) -> None:
    with transaction.atomic():
        _reject(StatementImport.objects.get(id=import_id), "تعذّرت قراءة الملف. أعد تنزيل الكشف من البنك ثم ارفعه.")


@jobs.job("statement.import", delays=(5, 30), failed=_failed)
def bring_in(import_id) -> None:
    from . import matching

    row = StatementImport.objects.select_related("account", "file").get(id=import_id)
    if row.status != StatementImport.Status.UPLOADED:
        return  # done by an earlier try
    order = row.account.date_orders.get(row.file.content_type, "")
    try:
        st = PARSERS[row.file.content_type](files.read(row.file), row.account, order)
    except table.NeedsColumns as found:
        return _ask(row, {"header": found.header, "sample": found.sample})
    except table.BadTable as why:
        return _reject(row, str(why))
    if not st.ok:
        problem = "؛ ".join(st.problems[:3])
        if st.breaks:
            problem = f"الرصيد في الصف {st.breaks[0]} لا يطابق ما قبله" + (
                f"، ومعه {len(st.breaks) - 1} صف آخر" if len(st.breaks) > 1 else ""
            )
        # Every page scanned is the usual case, so it says what to do about it.
        if st.pages and len(st.pages_without_text) == st.pages:
            problem = "الملف صور ممسوحة بلا نص. نزّل الكشف من تطبيق البنك أو موقعه بصيغة PDF أو Excel"
        return _reject(row, f"الكشف مرفوض: {problem}.")
    if st.date_order == "either" and not order:
        return _ask(row, {"dates": st.unsure_dates[:5]})
    if st.period[1] > timezone.now().date() + timedelta(days=1):
        return _reject(row, f"الكشف مرفوض: فيه حركة بتاريخ {st.period[1]}، وهو في المستقبل.")

    ordered = st.rows[::-1] if st.newest_first else st.rows
    with transaction.atomic():
        lock("payments")
        _learn_order(row, st.date_order)
        lines, new, seen, unlike = [], [], Counter(), 0
        first = min(r.date for r in ordered)
        have = {
            (t.date, t.debit, t.credit, t.balance, t.occurrence): t
            for t in BankTransaction.objects.filter(account=row.account, date__gte=first)
        }
        for r in ordered:
            same = (r.date, r.debit, r.credit, r.balance)
            seen[same] += 1
            marks = tokens(r.reference, f"{r.description}\n{r.other}")
            if known := have.get((*same, seen[same])):
                # What is kept is never replaced. But another reference may mean an edited file or the wrong account.
                unlike += bool(marks and known.tokens and not set(marks) & set(known.tokens))
            else:
                known = BankTransaction(
                    tenant_id=row.tenant_id, account=row.account, date=r.date, debit=r.debit, credit=r.credit,
                    balance=r.balance, occurrence=seen[same], description=pdf.clean(r.description),
                    reference=pdf.clean(r.reference), tokens=marks,
                )  # fmt: skip
                new.append(known)
            lines.append(known)
        elsewhere = defaultdict(list)
        for t in matching.standing().exclude(account=row.account).filter(date__range=st.period):
            elsewhere[t.date, t.debit, t.credit, t.balance].append(set(t.tokens))
        twice = sum(
            any(set(t.tokens) & marks for marks in elsewhere.get((t.date, t.debit, t.credit, t.balance), ()))
            for t in new
        )
        BankTransaction.objects.bulk_create(new, batch_size=1000)
        StatementLine.objects.bulk_create(
            [
                StatementLine(tenant_id=row.tenant_id, statement=row, position=i, transaction=t)
                for i, t in enumerate(lines, 1)
            ],
            batch_size=1000,
        )
        row.status = StatementImport.Status.IMPORTED
        row.warnings = st.warnings + (
            [f"حركات تساوي حركات سابقة في التاريخ والمبلغ والرصيد وتخالفها في رقم العملية، فلم تُضف: {unlike}. "
             "تأكد من الملف والحساب"] if unlike else []
        ) + (
            [f"حركات موجودة بنفسها في حساب آخر: {twice}. يبدو أن الكشف رُفع لحسابين. لا تُعتمد الحركة الواحدة مرتين، "
             "وما يخصها ينتظر قرارك"] if twice else []
        )  # fmt: skip
        row.period_from, row.period_to = st.period
        row.opening_balance = ordered[0].balance - ordered[0].credit + ordered[0].debit
        row.closing_balance = ordered[-1].balance
        row.rows_total, row.rows_new = len(lines), len(new)
        row.save()  # first: what this statement covers decides between "not found" and "not yet"
        row.claims_matched = matching.review_all()
        row.save(update_fields=["claims_matched"])
        audit("statement.imported", row, data={"rows": len(lines), "new": len(new)})
