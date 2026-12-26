"""Find the value written next to each label in what an engine read.

An engine may print a right-to-left row as "value label", even for some rows of
one page, or the whole page as one line. A value on the label's own line is the
only candidate. A label alone on its line takes the next line, or the previous
one if that order explains more of the page. A candidate that does not fit is
kept for the person to see, and is never replaced by another field's value.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Found:
    raw: str  # as the engine wrote it
    fits: bool  # it is a value of the right kind


def lines_of(text: str) -> list[str]:
    from payments.parsers.pdf import clean

    return clean(html.unescape(re.sub(r"<[^>]+>|\||\*|#", "\n", text))).split("\n")


def pattern(words: list[str]) -> str:
    """One label written as people write it: with or without hamza, "ة" or "ه", more or fewer spaces."""
    forms = []
    for word in sorted(words, key=len, reverse=True):
        safe = re.escape(word.strip())
        safe = re.sub(r"[ةه](?=\\ |$)", "[ةه]", safe)
        safe = re.sub(r"[اأإآ]", "[اأإآ]", safe)
        forms.append(re.sub(r"(\\ )+", r"\\s+", safe))
    return "|".join(forms)


def read(text: str, labels: dict[str, str], fits: Callable[[str, str], bool]) -> dict[str, Found | None]:
    """`labels` maps a field to its pattern. `fits(field, value)` says whether a value can be that field."""
    keys = {f"f{i}": k for i, k in enumerate(labels)}
    finder = re.compile("|".join(f"(?P<f{i}>{v})" for i, v in enumerate(labels.values())), re.I)
    lines: list[list[tuple[str, str]]] = []  # each line as (field or "", text) items
    for line in lines_of(text):
        items, cursor = [], 0
        for m in finder.finditer(line):
            items += [("", line[cursor : m.start()].strip(" :：")), (keys[m.lastgroup], m.group())]
            cursor = m.end()
        items.append(("", line[cursor:].strip(" :：")))
        if items := [item for item in items if item[1]]:
            lines.append(items)

    out: dict[str, Found | None] = dict.fromkeys(labels)

    def take(field: str, value: str) -> None:
        if out[field] is None or not out[field].fits:
            out[field] = Found(value, fits(field, value)) if out[field] is None or fits(field, value) else out[field]

    alone: list[tuple[int, str]] = []
    for n, items in enumerate(lines):
        if len(items) == 1:
            if items[0][0]:
                alone.append((n, items[0][0]))
            continue
        step = -1 if items[-1][0] else 1  # "value label" lines end with a label
        for i, (field, _) in enumerate(items):
            if field and 0 <= i + step < len(items) and not items[i + step][0]:
                take(field, items[i + step][1])

    def neighbour(n: int) -> str | None:
        return lines[n][0][1] if 0 <= n < len(lines) and len(lines[n]) == 1 and not lines[n][0][0] else None

    def explained(step: int) -> int:
        return sum(fits(k, v) for n, k in alone if (v := neighbour(n + step)))

    step = 1 if explained(1) >= explained(-1) else -1
    for n, field in alone:
        if (out[field] is None or not out[field].fits) and (value := neighbour(n + step) or neighbour(n - step)):
            take(field, value)
    return out
