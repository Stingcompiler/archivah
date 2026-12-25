import pytest

from score_ocr import compare, distance, looped, overlap, plain


def test_plain_removes_form_not_letters():
    assert plain("**قُلْتُ :** كتـــاب") == "قلت كتاب"
    assert plain("<table><tr><td>المبلغ</td><td>١٬٢٣٤٫٥٠</td></tr></table>") == "المبلغ 1 234 50"
    assert plain("<BLOCK>title<LEVEL1>[1, 2, 3, 4]<FORK>Report") == "report"
    assert plain("<img>image here</img> نص") == plain("![](a.png) نص") == "نص"
    assert plain("مدرسة") != plain("مدرسه")


@pytest.mark.parametrize("a, b, d", [("", "abc", 3), ("kitten", "sitting", 3), ("abc", "abc", 0)])
def test_distance(a, b, d):
    assert distance(a, b) == distance(b, a) == d


def test_compare():
    same = compare("رقم ١٢٣ و 45", "رقم 123 و ٤٥")
    assert same["cer"] == same["wer"] == 0 and same["digits_found"] == same["digits_total"] == 2
    moved = compare("عمود اول عمود ثان", "عمود ثان عمود اول")
    assert moved["cer"] > 0 and moved["words"] == 1
    assert compare("رقم 123", "رقم 124")["digits_found"] == 0


def test_overlap_and_loops():
    assert overlap([], []) is None
    assert overlap(["a"], []) == 0
    assert looped("واحد اثنان ثلاثة اربعة خمسة ستة " * 10)
    assert not looped("نص عادي لا يتكرر فيه شيء من الكلمات المتتابعة ابدا")


def test_runaway_digit_is_a_loop():
    assert looped("المبلغ ٩٠" + "٠" * 40)
    assert not looped("رقم 1000000000 ........................ ____________________")
