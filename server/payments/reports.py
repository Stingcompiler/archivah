"""Period reports (WORK_ORDER 6.6). The platform's own look, never a bank's (D19, R12)."""

from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from dataclasses import dataclass

from rest_framework import serializers

from core.errors import ApiError
from core.files import XLSX

from .models import PaymentClaim

# Fixed wording: do not change (R12, DESIGN_SYSTEM 9).
STATEMENT = "سجل مُعدّ من إشعارات رفعها المستخدم، وليس كشف حساب بنكي."
MAX_ROWS = 20_000


class Ask(serializers.Serializer):
    start = serializers.DateField()
    end = serializers.DateField()
    template = serializers.ChoiceField(["timeline", "daily", "payer"], default="timeline")
    account_id = serializers.UUIDField(required=False)
    as_file = serializers.ChoiceField(["xlsx", "csv", ""], default="")

    def validate(self, data):
        if data["end"] < data["start"]:
            raise serializers.ValidationError({"end": "before start"})
        return data


def state(claim: PaymentClaim) -> str:
    """Where the claim stands against the bank statement, in one phrase."""
    by_status = {
        "matched": "مطابق للكشف", "confirmed": "مطابق للكشف ومعتمد", "awaiting_statement": "لم يُرفع كشف",
        "submitted": "لم يُرفع كشف", "rejected": "مرفوض", "reversed": "ملغى",
    }  # fmt: skip
    by_reason = {
        "not_found": "غير موجود في الكشف", "suggestion": "غير موجود برقمه، ويوجد مبلغ مشابه",
        "amount_differs": "في الكشف بمبلغ مختلف", "duplicate": "رقم العملية مكرر",
        "several_rows": "رقم العملية في أكثر من حركة", "already_used": "الحركة مخصصة لمطالبة أخرى",
    }  # fmt: skip
    return by_status.get(claim.status) or by_reason.get(claim.reason, "قيد المراجعة")


def money(minor: int) -> str:
    return f"{minor // 100:,}.{minor % 100:02d}"


CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def safe(cell):
    """Text that Excel would run as a formula stays text. A control character would make a file it cannot open."""
    if not isinstance(cell, str):
        return cell
    cell = CONTROL.sub("", cell)
    return f"'{cell}" if cell[:1] in ("=", "+", "-", "@", "\t", "\r") else cell


@dataclass
class Table:
    title: str
    heads: list[str]
    rows: list[list]
    money_columns: tuple[int, ...]
    totals: list[dict]
    cut: bool

    def as_json(self) -> dict:
        return {"title": self.title, "statement": STATEMENT, "heads": self.heads, "rows": self.rows,
                "money_columns": self.money_columns, "totals": self.totals, "cut": self.cut}  # fmt: skip

    def as_file(self, kind: str) -> tuple[bytes, str]:
        return (self._xlsx(), XLSX) if kind == "xlsx" else (self._csv(), "text/csv; charset=utf-8")

    def _csv(self) -> bytes:
        out = io.StringIO()
        write = csv.writer(out).writerow
        write([self.title])
        write([STATEMENT])
        write([])
        write(self.heads)
        for row in self.rows:
            write([money(c) if i in self.money_columns else safe(c) for i, c in enumerate(row)])
        return out.getvalue().encode("utf-8-sig")  # so that Excel reads Arabic right

    def _xlsx(self) -> bytes:
        from openpyxl import Workbook
        from openpyxl.styles import Font
        from openpyxl.utils import get_column_letter

        book = Workbook()
        sheet = book.active
        sheet.title = "التقرير"
        sheet.sheet_view.rightToLeft = True
        sheet.append([self.title])
        sheet.append([STATEMENT])
        sheet.append([])
        sheet.append(self.heads)
        for cell in (sheet["A1"], *sheet[4]):
            cell.font = Font(bold=True)
        for row in self.rows:
            sheet.append([None if i in self.money_columns else safe(c) for i, c in enumerate(row)])
            for i in self.money_columns:
                cell = sheet.cell(sheet.max_row, i + 1, row[i] / 100)
                cell.number_format = "#,##0.00"
        for i, head in enumerate(self.heads):
            longest = max([len(str(head)), *(len(str(r[i])) for r in self.rows[:200])])
            sheet.column_dimensions[get_column_letter(i + 1)].width = min(40, longest + 4)
        sheet.freeze_panes = "A5"
        sheet.oddFooter.center.text = STATEMENT  # on every printed page
        out = io.BytesIO()
        book.save(out)
        return out.getvalue()


def build(tenant: str, *, start, end, template, account_id=None, as_file="") -> Table:
    rows = PaymentClaim.objects.select_related("payer").filter(paid_on__range=(start, end))
    if account_id:
        rows = rows.filter(account=account_id)
    claims = list(rows.order_by("paid_on", "number")[: MAX_ROWS + 1])
    cut, claims = len(claims) > MAX_ROWS, claims[:MAX_ROWS]
    if cut and as_file:  # a file is kept and passed on: its sums must be whole
        raise ApiError("too_many", f"في الفترة أكثر من {MAX_ROWS:,} مطالبة. اختر فترة أقصر ثم نزّل كل جزء.", 422)
    title = f"{tenant}: مطالبات السداد من {start} إلى {end}"
    totals = defaultdict(lambda: [0, 0])
    for c in claims:
        totals[(c.currency, state(c))][0] += 1
        totals[(c.currency, state(c))][1] += c.amount
    summary = [{"currency": k[0], "state": k[1], "count": n, "amount": a} for k, (n, a) in sorted(totals.items())]
    if template == "timeline":
        heads = "التاريخ|رقم المطالبة|الدافع|رقم الدافع|رقم العملية|المبلغ|العملة|الغرض|الحالة".split("|")
        table = [
            [c.paid_on.isoformat(), c.number, c.payer_name, c.payer.external_id if c.payer else "", c.reference,
             c.amount, c.currency, c.purpose, state(c)]
            for c in claims
        ]  # fmt: skip
        return Table(title, heads, table, (5,), summary, cut)
    groups = defaultdict(lambda: [0, 0, 0, 0])
    for c in claims:
        if c.status in ("rejected", "reversed"):
            continue
        key = c.paid_on.isoformat() if template == "daily" else (c.payer_name, c.payer.external_id if c.payer else "")
        line = groups[(key, c.currency)]
        proven = c.status == "confirmed"
        line[0] += 1
        line[1] += c.amount
        line[2] += proven
        line[3] += c.amount * proven
    after = ["عدد المطالبات", "مجموعها", "المعتمد منها", "مجموع المعتمد", "العملة"]
    if template == "daily":
        table = [[day, *line, currency] for (day, currency), line in sorted(groups.items())]
        return Table(title, ["اليوم", *after], table, (2, 4), summary, cut)
    table = [[*who, *line, currency] for (who, currency), line in sorted(groups.items())]
    return Table(title, ["الدافع", "رقم الدافع", *after], table, (3, 5), summary, cut)
