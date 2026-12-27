"""Reading engines behind one interface (D6, ARCHITECTURE 8.4). None is assumed to exist."""

from __future__ import annotations

import base64
import html
import io
import json
import math
import re
import urllib.request
from dataclasses import dataclass
from typing import Protocol

from django.conf import settings
from PIL import Image

from core.watch import note_reading

MAX_TOKENS = 4096
WAIT = 600  # seconds. A full page on a server without a graphics card takes minutes
CARD = 2_400_000  # the model card's size for a whole page
MEASURED_FROM = 20  # shorter texts say little about the speed
NARROW = 640  # a long screenshot made narrower than this loses its small letters
# Asked only to transcribe, the engine writes a page as one line, and nothing tells where a value ends.
PROMPT = "Convert this page to markdown. Transcribe the Arabic text exactly as written and keep tables and line breaks."


class Unreadable(Exception):
    """The engine got stuck or ran out of room. Nothing of such a reading is kept (phase 0 report)."""


@dataclass(frozen=True)
class PageText:
    text: str
    score: float | None = None  # most engines give none that can be trusted (ARCHITECTURE 8.5)


class OcrEngine(Protocol):
    name: str
    external: bool  # the page leaves this server (R6)

    def read(self, image: bytes) -> PageText: ...


def tidy(text: str) -> str:
    """The engine's markdown as people write: its lines, and each row of a table as "cell | cell"."""
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)  # where it saw a picture

    def cells(row: re.Match) -> str:
        found = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row[1], re.S | re.I)
        return "\n" + " | ".join(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip() for c in found) + "\n"

    text = re.sub(r"<tr[^>]*>(.*?)</tr>", cells, text, flags=re.S | re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = html.unescape(re.sub(r"</?[a-z][^<>]*>", "", text, flags=re.I))
    lines = []
    for line in text.split("\n"):
        line = re.sub(r"^\s*#{1,6}\s+", "", line).replace("**", "").strip()
        if re.fullmatch(r"\|.*\|", line):
            line = line.strip("| ") if set(line) - set("|-: ") else ""
        if line and line.lower() != "image here":  # its words for a stamp or a logo
            lines.append(line)
    return "\n".join(lines)


def stuck(text: str) -> bool:
    """The same digit, word or phrase over and over: phase 0 saw this in 1 phone picture of 10."""
    return bool(
        re.search(r"([^\s.\-_=ـ…·])\1{14,}", text)
        or re.search(r"(?:^|\s)(\S{2,}(?:\s+\S+){0,7}?)(?:\s+\1){5,}(?=\s|$)", text)
    )


def sized(picture: Image.Image, pixels: int) -> Image.Image:
    """At the card's size a whole page is made larger or smaller to it, and other shapes stay as they are.
    Below it, every picture is only made smaller."""
    w, h = picture.size
    scale = math.sqrt(pixels / (w * h))
    if pixels < CARD:
        scale = min(1.0, max(scale, NARROW / min(w, h)))
    elif max(w, h) > 2 * min(w, h) or min(w, h) < 450:
        scale = 1.0
    return picture if scale == 1 else picture.resize((round(w * scale), round(h * scale)), Image.Resampling.LANCZOS)


class LlamaServerEngine:
    """A vision model served by llama.cpp's llama-server."""

    def __init__(self, url: str, name: str, external: bool = False):
        self.url, self.name, self.external = url.rstrip("/"), name, external

    def read(self, image: bytes) -> PageText:
        picture = sized(Image.open(io.BytesIO(image)).convert("RGB"), settings.ARCHIVAH["OCR_PIXELS"])
        buffer = io.BytesIO()
        picture.save(buffer, "PNG")
        data = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
        body = {
            "temperature": 0,
            "max_tokens": MAX_TOKENS,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [
                {
                    "role": "user",
                    "content": [{"type": "image_url", "image_url": {"url": data}}, {"type": "text", "text": PROMPT}],
                }
            ],
        }
        request = urllib.request.Request(  # noqa: S310  (the address is the operator's own setting)
            f"{self.url}/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=WAIT) as response:  # noqa: S310
                said = json.load(response)
        except TimeoutError:
            note_reading(self.name, 0.0)
            raise
        timings = said.get("timings") or {}  # llama-server's own. Other servers may give none
        if timings.get("predicted_n", 0) >= MEASURED_FROM:
            note_reading(self.name, timings["predicted_per_second"])
        answer = said["choices"][0]
        text = tidy(re.sub(r"<think>.*?</think>", "", answer["message"]["content"], flags=re.S))
        if answer["finish_reason"] == "length" or stuck(text):
            raise Unreadable
        return PageText(text)


def engines(external_allowed: bool) -> list[OcrEngine]:
    """First and second engine, those this organisation may use."""
    limits = settings.ARCHIVAH
    found: list[OcrEngine] = []
    for url, name in ((limits["OCR_URL"], limits["OCR_NAME"]), (limits["OCR_SECOND_URL"], limits["OCR_SECOND_NAME"])):
        if url:
            found.append(LlamaServerEngine(url, name, limits["OCR_EXTERNAL"]))
    return [e for e in found if external_allowed or not e.external]
