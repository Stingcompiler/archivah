"""Finding approved records by the words in them, however they are spelled.

A letter says more than its four fields hold, so its whole text is searched too. That text is what the engine read and
nobody checked it: it helps a person find the paper, and it never leaves the platform (I8).
"""

from __future__ import annotations

import re

from django.db.models import Exists, OuterRef, Q

from .models import ExtractionRecord, FieldValue, Page

WHOLE_TEXT = "letter"  # the ready type whose text is searched
MOST_WORDS, LONGEST_WORD = 6, 60
AROUND = 45  # letters shown on each side of a word that was found

_MARKS = "\u064b-\u065f\u0640"  # vowel marks and the stretching line
_SAME = ["اأإآٱ", "هة", "يى", *(f"{n}{chr(0x660 + n)}{chr(0x6F0 + n)}" for n in range(10))]
_ANY = {letter: f"[{same}]" for same in _SAME for letter in same}


def pattern(word: str) -> str:
    """The word in any spelling, as an expression that PostgreSQL and Python both read."""
    letters = re.sub(f"[{_MARKS}]", "", word)[:LONGEST_WORD]
    return f"[{_MARKS}]*".join(_ANY.get(c) or re.escape(c) for c in letters)


def words(text: str) -> list[str]:
    return [w for w in text.replace("\0", " ").split() if pattern(w)][:MOST_WORDS]


def matching(rows, asked: list[str], *, whole_text: bool):
    """The records that have every word, each in a value or, for a letter, anywhere in its text."""
    for word in asked:
        written = pattern(word)
        found = Q(Exists(FieldValue.objects.filter(record=OuterRef("id"), value__iregex=written)))
        if whole_text:
            letters = Page.objects.filter(document=OuterRef("document"), document__template__ready=WHOLE_TEXT)
            found |= Q(Exists(letters.filter(text__iregex=written)))
        rows = rows.filter(found | Q(document__external_ref=word))
    return rows


def found_in_text(record: ExtractionRecord, asked: list[str]) -> dict | None:
    """Where the first word that no value has is written, so that a person sees why the letter was found."""
    document = record.document
    if not document.template or document.template.ready != WHOLE_TEXT:
        return None
    values = [v.value for v in record.fields.all()]
    for word in asked:
        written = pattern(word)
        if word == document.external_ref or any(re.search(written, v, re.IGNORECASE) for v in values):
            continue
        for page in document.pages.all():
            if at := re.search(rf"\S*{written}\S*", page.text, re.IGNORECASE):  # whole words, as on the paper
                before, after = page.text[: at.start()], page.text[at.end() :]
                return {"page": page.number, "before": _end(before), "word": at.group(), "after": _start(after)}
    return None


def _start(text: str) -> str:
    """The first words of it on one line, cut between two words."""
    line = re.sub(r"\s+", " ", text[: AROUND * 2])
    return line if len(line) <= AROUND else line[:AROUND].rsplit(" ", 1)[0] + "…"


def _end(text: str) -> str:
    return _start(text[::-1])[::-1]
