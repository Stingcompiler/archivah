"""T0.6: a local page for the owner to check ten pages by eye.

These pages have no reference text, so only a person can say who is right.
Writes samples/public/review.html. Nothing is uploaded.
"""

from __future__ import annotations

import html
import json
import random
import re
from pathlib import Path

from score_ocr import ENGINES, KINDS, reading

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
PER_KIND = {"invoice": 3, "receipt": 3, "official": 2, "form": 2}
NAMES = {"invoice": "فاتورة", "receipt": "إيصال", "official": "مستند رسمي", "form": "استمارة"}

STYLE = """
body{font:16px/1.6 system-ui,sans-serif;margin:16px;background:#F3F5F4;color:#14211F}
section{background:#fff;border:1px solid #D5DDDB;border-radius:8px;padding:16px;margin:0 0 24px}
.row{display:grid;grid-template-columns:minmax(280px,1fr) 2fr;gap:16px}
img{width:100%;position:sticky;top:8px}
.engines{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px}
pre{white-space:pre-wrap;font:14px/1.6 system-ui,sans-serif;background:#F7F9F8;padding:12px;margin:0;border-radius:6px}
h3{font-size:14px;margin:0 0 4px;direction:ltr;text-align:right}
@media(max-width:767px){.row{grid-template-columns:1fr}img{position:static}}
"""


def readable(text: str) -> str:
    text = re.sub(r"</t[dh]>", " | ", text)
    text = re.sub(r"</tr>|<br\s*/?>", "\n", text)
    text = re.sub(r"<BLOCK>.*?<FORK>|<[^>]+>", "", text)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(text)).strip()


def main() -> None:
    manifest = json.loads((SAMPLES / "MANIFEST.json").read_text(encoding="utf-8"))["files"]
    parts, number = [], 0
    for kind in KINDS:
        stems = [Path(e["file"]).stem for e in manifest if e["kind"] == kind]
        for stem in sorted(random.Random(f"review-{kind}").sample(stems, PER_KIND[kind])):
            number += 1
            blocks = "".join(
                f"<div><h3>{engine}</h3><pre dir='auto'>{html.escape(readable(read['text'])) or '(فارغ)'}</pre></div>"
                for engine in ENGINES if (read := reading(engine, "kaggle", stem)))
            parts.append(f"<section><h2>{number}. {NAMES[kind]} ({stem})</h2><div class='row'>"
                         f"<img src='kaggle/{stem}.jpg' alt='{NAMES[kind]} {stem}'>"
                         f"<div class='engines'>{blocks}</div></div></section>")
    page = ("<!doctype html><html lang='ar' dir='rtl'><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width'><title>فحص عشر صفحات</title>"
            f"<style>{STYLE}</style><h1>فحص عشر صفحات بالعين</h1>"
            "<p>لكل صفحة: أي محرك قرأ الأرقام والأسماء صحيحة؟ اكتب رقم الصفحة واسم المحرك الأفضل وما أخطأ فيه.</p>"
            + "".join(parts) + "</html>")
    out = SAMPLES / "public" / "review.html"
    out.write_text(page, encoding="utf-8")
    print(f"{number} pages: {out}")


if __name__ == "__main__":
    main()
