from datetime import date

import pytest

from read_receipts import fields

RIGHT = {"reference": "49154761875", "amount": 18_552_00, "date": date(2026, 11, 18)}


@pytest.mark.parametrize("text", [
    "إشعار تحويل\nرقم العملية ٤٩١٥٤٧٦١٨٧٥\nالمبلغ ١٨٬٥٥٢٫٠٠\nالتاريخ ١٨/١١/٢٠٢٦\nمن دافع 02",
    "رقم العملية\n49154761875\nالمبلغ\n18,552.00 ج.س\nالتاريخ\n18 نوفمبر 2026\nمن\nدافع 02",
    "49154761875 رقم العملية\n18,552.00 المبلغ\n18/11/2026 التاريخ",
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
