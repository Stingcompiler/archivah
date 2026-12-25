from datetime import date

import pytest

from read_receipts import fields

RIGHT = {"reference": "49154761875", "amount": 18_552_00, "date": date(2026, 11, 18)}


@pytest.mark.parametrize("text", [
    "إشعار تحويل\nرقم العملية ٤٩١٥٤٧٦١٨٧٥\nالمبلغ ١٨٬٥٥٢٫٠٠\nالتاريخ ١٨/١١/٢٠٢٦\nمن دافع 02",
    "رقم العملية\n49154761875\nالمبلغ\n18,552.00 ج.س\nالتاريخ\n18 نوفمبر 2026\nمن\nدافع 02",
    "49154761875 رقم العملية\n18,552.00 المبلغ\n18/11/2026 التاريخ",
    "49154761875\nرقم العملية\n18,552.00\nالمبلغ\n18/11/2026\nالتاريخ",
    "49154761875 رقم العملية\n\n18,552.00\n\nالمبلغ\n\nالتاريخ 18 نوفمبر 2026\n\nدافع 02 من",
    "إشعار تحويل رقم العملية ٤٩١٥٤٧٦١٨٧٥ المبلغ ١٨،٥٥٢٫٠٠ التاريخ ١٨/١١/٢٠٢٦ من دافع 02 الحالة ناجحة",
    "Transaction ID 49154761875 Amount 18,552.00 Date 18-Nov-2026 From Payer 02",
    "<table><tr><td>رقم العملية</td><td>49154761875</td></tr><tr><td>المبلغ</td><td>18,552.00</td></tr>"
    "<tr><td>التاريخ</td><td>18/11/2026</td></tr></table>",
])
def test_layouts(text):
    assert fields(text) == RIGHT


def test_nothing_is_guessed():
    assert fields("49154761875\n18,552.00") == {"reference": None, "amount": None, "date": None}
    assert fields("رقم العملية\n1234")["reference"] is None
    assert fields("المبلغ 1.234,56")["amount"] is None


@pytest.mark.parametrize("amount", ["١٨،٥٥٢،٠٠", "١٨،٥٥٢,٠٠", "18,552,00", "18 552 00"])
def test_unclear_amount_is_empty_not_wrong(amount):
    """A decimal mark read as a comma once became 1,855,200.00, or took the reference."""
    for gap, end in ((" ", "\n"), ("\n", "\n"), (" ", " ")):
        got = fields(f"إشعار{end}رقم العملية{gap}49154761875{end}المبلغ{gap}{amount}{end}التاريخ{gap}18/11/2026")
        assert got == RIGHT | {"amount": None}
