"""Finding approved records by the words in them, however they are spelled.

A paper says more than its fields hold, so its whole text is searched too. That text is what the engine read and nobody
checked it: it helps a person find the paper, and it never leaves the platform (I8). What is printed on every paper of
a type, such as the names of its fields, is not looked for there: it would find them all.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from django.db.models import Exists, OuterRef, Q

from payments.parsers.pdf import fold

from .models import ExtractionRecord, FieldValue, Page, TemplateField
from .ready import ENDS, KNOWN_LABELS, READY

PROSE = "letter"  # the ready type that is sentences: every word in it says something
MOST_WORDS, LONGEST_WORD = 6, 60
AROUND = 45  # letters shown on each side of a word that was found

_MARKS = "\u064b-\u065f\u0640"  # vowel marks and the stretching line
_SAME = ["اأإآٱ", "هة", "يى", *(f"{n}{chr(0x660 + n)}{chr(0x6F0 + n)}" for n in range(10))]
_ANY = {letter: f"[{same}]" for same in _SAME for letter in same}


def pattern(word: str) -> str:
    """The word in any spelling, as an expression that PostgreSQL and Python both read."""
    letters = re.sub(f"[{_MARKS}]", "", word)[:LONGEST_WORD]
    return f"[{_MARKS}]*".join(_ANY.get(c) or re.escape(c) for c in letters)


@dataclass(frozen=True)
class Word:
    text: str
    pattern: str
    printed: bool  # on papers of every type
    printed_on: frozenset  # the types that have it in the name of a field

    def told_by(self, template) -> bool:
        """Does this word in the text of such a paper say anything about it?"""
        if template is None:  # its text is its value, and a person checked it
            return False
        return template.ready == PROSE or not (self.printed or template.id in self.printed_on)


def _parts(names) -> set[str]:
    return {part for name in names for part in fold(name).split()}


PRINTED = _parts([*KNOWN_LABELS, *ENDS, *(n for t in READY.values() for n in (t["name"], *t.get("titles", [])))])


def words(asked: str, *, whole_text: bool) -> list[Word]:
    found = [w for w in asked.replace("\0", " ").split() if pattern(w)][:MOST_WORDS]
    labels: dict = {}
    if found and whole_text:
        fields = TemplateField.objects.values_list("template_id", "template__name", "label", "words")
        for template, name, label, others in fields:
            labels.setdefault(template, set()).update((name, label, *others))
        labels = {template: _parts(names) for template, names in labels.items()}
    return [
        Word(w, pattern(w), fold(w) in PRINTED, frozenset(t for t, names in labels.items() if fold(w) in names))
        for w in found
    ]


def matching(rows, asked: list[Word], *, whole_text: bool):
    """The records that have every word, each in a value or in the text of the paper."""
    for word in asked:
        found = Q(Exists(FieldValue.objects.filter(record=OuterRef("id"), value__iregex=word.pattern)))
        if whole_text:
            prose = Q(document__template__ready=PROSE)
            typed = Q(document__template__isnull=False) & ~Q(document__template__in=word.printed_on)
            pages = Page.objects.filter(prose if word.printed else prose | typed, document=OuterRef("document"))
            found |= Q(Exists(pages.filter(text__iregex=word.pattern)))
        rows = rows.filter(found | Q(document__external_ref=word.text))
    return rows


def found_in_text(record: ExtractionRecord, asked: list[Word]) -> dict | None:
    """Where the first word that no value has is written, so that a person sees why the paper was found."""
    document = record.document
    values = [v.value for v in record.fields.all()]
    for word in asked:
        if (
            not word.told_by(document.template)
            or word.text == document.external_ref
            or any(re.search(word.pattern, v, re.IGNORECASE) for v in values)
        ):
            continue
        for page in document.pages.all():
            if at := re.search(rf"\S*{word.pattern}\S*", page.text, re.IGNORECASE):  # whole words, as on the paper
                before, after = page.text[: at.start()], page.text[at.end() :]
                return {"page": page.number, "before": _end(before), "word": at.group(), "after": _start(after)}
    return None


def _start(text: str) -> str:
    """The first words of it on one line, cut between two words."""
    line = re.sub(r"\s+", " ", text[: AROUND * 2])
    return line if len(line) <= AROUND else line[:AROUND].rsplit(" ", 1)[0] + "…"


def _end(text: str) -> str:
    return _start(text[::-1])[::-1]
