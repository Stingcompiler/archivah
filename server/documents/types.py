"""What kind of paper is this? Suggested from its words, by rules a person can follow. The person decides."""

from __future__ import annotations

from core.models import has_feature
from core.tenancy import current_tenant_id
from payments.parsers.pdf import fold

from . import letters, processing
from .models import ExtractionTemplate, TemplateField
from .ready import READY, with_new_words

TITLE_LINES, TITLE_LETTERS = 6, 120  # a paper says what it is at its top. An engine may write it all as one line
ENOUGH = 3  # its title and one field, or three fields


def owned() -> set[str]:
    """Ready types the organisation has a copy of. One that the admin closed counts too: it is not offered again."""
    return set(ExtractionTemplate.objects.exclude(ready="").values_list("ready", flat=True))


def on_offer(key: str) -> bool:
    return "feature" not in READY[key] or has_feature(current_tenant_id(), READY[key]["feature"])


def adopt(key: str, actor=None) -> ExtractionTemplate:
    """The organisation's own copy of a ready type, made the first time a paper of that type comes."""
    from . import work

    work.lock("templates")
    mine = ExtractionTemplate.objects.filter(ready=key, active=True).order_by("-id").first()
    return mine or work.save_template(actor, READY[key]["name"], [dict(f) for f in READY[key]["fields"]], ready=key)


def candidates() -> list[tuple[str, object, list[TemplateField]]]:
    """(name, the template or a ready type's key, its fields). Of several copies of a ready type, the newest."""
    rows = ExtractionTemplate.objects.filter(active=True).prefetch_related("fields").order_by("id")
    mine = {t.ready or t.id: t for t in rows}
    out = [
        (t.name, t, with_new_words(t, [f for f in t.fields.all() if f.template_version == t.version]))
        for t in mine.values()
    ]
    have = owned()
    for key, t in READY.items():
        if key not in have and on_offer(key):
            out.append((t["name"], key, [TemplateField(position=i, **f) for i, f in enumerate(t["fields"], 1)]))
    return out


def score(texts: list[str], name: str, kind, wanted: list[TemplateField]) -> int:
    tops = ["\n".join(fold_lines(text)[:TITLE_LINES])[:TITLE_LETTERS] for text in texts]
    ready = kind if isinstance(kind, str) else getattr(kind, "ready", "")
    read = [processing.read_fields(text, wanted, ready) for text in texts]
    found = {key for page in read for key, (raw, fit, guess) in page.items() if raw and fit and not guess}
    titled = any(fold(name) in top for name in [name, *titles(kind)] for top in tops)
    return 2 * titled + len(found) + (max(map(letters.signs, texts), default=0) if ready == "letter" else 0)


def titles(kind) -> list[str]:
    """What else a ready type is called at the top of its papers."""
    return READY.get(kind if isinstance(kind, str) else kind.ready, {}).get("titles", [])


def fold_lines(text: str) -> list[str]:
    from reading.labels import lines_of

    return [line for line in (fold(x) for x in lines_of(text)) if line]


def suggest(texts: list[str], actor=None) -> ExtractionTemplate | None:
    """The type that explains the paper best. None when nothing does, or when two explain it equally well."""
    if not any(texts):
        return None
    scores = [(score(texts, name, kind, wanted), i, kind) for i, (name, kind, wanted) in enumerate(candidates())]
    ranked = sorted(scores, key=lambda r: (-r[0], r[1]))
    if not ranked or ranked[0][0] < ENOUGH or (len(ranked) > 1 and ranked[1][0] == ranked[0][0]):
        return None
    best = ranked[0][2]
    return adopt(best, actor) if isinstance(best, str) else best
