"""Reading engines behind one interface (D6, ARCHITECTURE 8.4). None is assumed to exist."""

from __future__ import annotations

import base64
import io
import json
import math
import re
import urllib.request
from dataclasses import dataclass
from typing import Protocol

from django.conf import settings
from PIL import Image

MAX_TOKENS = 4096
PROMPT = (
    "Transcribe the Arabic text in this image exactly as written. "
    "Include only the diacritics (tashkeel) that are visible in the image."
)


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


def stuck(text: str) -> bool:
    """The same digit, word or phrase over and over: phase 0 saw this in 1 phone picture of 10."""
    return bool(
        re.search(r"([^\s.\-_=ـ…·])\1{14,}", text)
        or re.search(r"(?:^|\s)(\S{2,}(?:\s+\S+){0,7}?)(?:\s+\1){5,}(?=\s|$)", text)
    )


class LlamaServerEngine:
    """A vision model served by llama.cpp's llama-server."""

    def __init__(self, url: str, name: str, external: bool = False):
        self.url, self.name, self.external = url.rstrip("/"), name, external

    def read(self, image: bytes) -> PageText:
        picture = Image.open(io.BytesIO(image)).convert("RGB")
        w, h = picture.size
        if max(w, h) <= 2 * min(w, h) and min(w, h) >= 450:  # the model card's rule for a whole page
            scale = math.sqrt(2_400_000 / (w * h))
            picture = picture.resize((round(w * scale), round(h * scale)), Image.Resampling.LANCZOS)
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
        with urllib.request.urlopen(request, timeout=300) as response:  # noqa: S310
            answer = json.load(response)["choices"][0]
        text = re.sub(r"<think>.*?</think>", "", answer["message"]["content"], flags=re.S).strip()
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
