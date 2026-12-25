"""T0.5: download the public document sample with a fixed seed.

Files go to samples/public/<source>/ and are listed in samples/MANIFEST.json.
Only the chosen files are fetched, not whole datasets. No account is used.
"""

from __future__ import annotations

import hashlib
import http.client
import io
import json
import random
import struct
import sys
import urllib.parse
import urllib.request
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

SEED = 20261225
SAMPLES = Path(__file__).resolve().parents[2] / "samples"
PUBLIC = SAMPLES / "public"
LONG_EDGE = 2200  # ARCHITECTURE 4.6: what a phone would upload

KAGGLE = "https://www.kaggle.com/api/v1/datasets"
KAGGLE_SET = "humansintheloop/arabic-documents-ocr-dataset"
KAGGLE_CLASSES = {"Invoice": "invoice", "Receipt": "receipt",
                  "Official document": "official", "Administrative form": "form"}
MISRAJ = ("https://datasets-server.huggingface.co/rows?dataset=Misraj/Misraj-DocOCR"
          "&config=default&split=train&length=1&offset=")
MUHARAF = "https://zenodo.org/records/11492215/files/public_data_files.zip?download=1"

# Stand-in for the SUST thesis, whose site did not answer: a long English PDF with a text layer.
LONG_PDF = "https://arxiv.org/pdf/2612.03484"

LICENSES = {
    "long": "CC BY 4.0 (arXiv 2612.03484)",
    "kaggle": "CC0 1.0 (public domain)",
    "misraj": "Apache-2.0 (dataset card)",
    "muharaf": "CC BY-NC-SA, non-commercial: internal measurement only (R16)",
}


def fetch(url: str, headers: dict | None = None) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "python-urllib"} | (headers or {}))
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except (OSError, http.client.HTTPException):
            if attempt == 2:
                raise
    raise AssertionError


class RemoteFile(io.RawIOBase):
    """Read parts of a remote file, so one page does not cost a 3 GB download."""

    def __init__(self, url: str):
        self.url, self.pos = url, 0
        request = urllib.request.Request(url, headers={"Range": "bytes=0-0"})
        with urllib.request.urlopen(request, timeout=60) as response:
            if response.status != 206:
                raise OSError("server does not support partial downloads")
            self.size = int(response.headers["Content-Range"].split("/")[1])

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = {0: 0, 1: self.pos, 2: self.size}[whence] + offset
        return self.pos

    def readinto(self, buffer):
        if self.pos >= self.size or not len(buffer):
            return 0
        end = min(self.pos + len(buffer), self.size) - 1
        data = fetch(self.url, {"Range": f"bytes={self.pos}-{end}"})
        buffer[:len(data)] = data
        self.pos += len(data)
        return len(data)


def save_page(data: bytes, path: Path) -> dict:
    """Store the page as a phone would upload it: upright, at most LONG_EDGE."""
    if data[:4] == b"PK\x03\x04":  # Kaggle wraps some single files in a zip
        with zipfile.ZipFile(io.BytesIO(data)) as wrapped:
            data = wrapped.read(wrapped.namelist()[0])
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    original = image.size
    image.thumbnail((LONG_EDGE, LONG_EDGE), Image.Resampling.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, "JPEG", quality=90)
    return {"file": str(path.relative_to(SAMPLES)), "original_size": original, "size": image.size,
            "sha256_source": hashlib.sha256(data).hexdigest(),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def degrade(source: Path, target: Path, rng: random.Random) -> dict:
    """Imitate a poor phone photo: tilt, uneven light, blur, low resolution."""
    image = Image.open(source).convert("RGB")
    angle = rng.choice((-1, 1)) * rng.uniform(2, 4)
    image = image.rotate(angle, expand=True, fillcolor=(120, 115, 108), resample=Image.Resampling.BICUBIC)
    shade = Image.linear_gradient("L").rotate(rng.choice((0, 90, 180, 270))).resize(image.size)
    shade = shade.point(lambda v: 130 + v * 125 // 255)
    dark = Image.composite(image, Image.new("RGB", image.size, (40, 38, 34)), shade)
    scale = 1100 / max(dark.size)
    if scale < 1:
        dark = dark.resize([round(v * scale) for v in dark.size], Image.Resampling.BILINEAR)
    dark = dark.filter(ImageFilter.GaussianBlur(0.8))
    target.parent.mkdir(parents=True, exist_ok=True)
    dark.save(target, "JPEG", quality=45)
    return {"file": str(target.relative_to(SAMPLES)), "size": dark.size, "angle": round(angle, 2),
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}


def kaggle_files() -> list[str]:
    names, token = [], ""
    while True:
        url = f"{KAGGLE}/list/{KAGGLE_SET}?pageSize=200"
        page = json.loads(fetch(url + (f"&pageToken={urllib.parse.quote(token)}" if token else "")))
        names += [f["name"] for f in page["datasetFiles"]]
        token = page.get("nextPageToken") or page.get("nextPageTokenNullable") or ""
        if not token:
            return sorted(names)


def kaggle(per_class: int = 10) -> list[dict]:
    names = kaggle_files()
    chosen = []
    for folder, kind in KAGGLE_CLASSES.items():
        images = [n for n in names if f"/{folder}/img/" in n]
        chosen += [(kind, i, n) for i, n in enumerate(random.Random(f"{SEED}-{kind}").sample(images, per_class), 1)]

    def one(item):
        kind, i, name = item
        url = f"{KAGGLE}/download/{KAGGLE_SET}/{urllib.parse.quote(name, safe='')}"
        entry = save_page(fetch(url), PUBLIC / "kaggle" / f"{kind}-{i:02d}.jpg")
        return {"source": "kaggle", "kind": kind, "origin": name, "reference": None} | entry

    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(one, chosen))


def misraj(count: int = 15, total: int = 400) -> list[dict]:
    rng = random.Random(f"{SEED}-misraj")
    offsets = rng.sample(range(total), count)

    def one(item):
        i, offset = item
        row = json.loads(fetch(MISRAJ + str(offset)))["rows"][0]["row"]
        page = PUBLIC / "misraj" / f"page-{i:02d}.jpg"
        entry = save_page(fetch(row["image"]["src"]), page)
        text = page.with_suffix(".md")
        text.write_text(row["markdown"], encoding="utf-8")
        return {"source": "misraj", "kind": "layout", "origin": row["uuid"],
                "reference": str(text.relative_to(SAMPLES))} | entry

    with ThreadPoolExecutor(6) as pool:
        entries = list(pool.map(one, enumerate(offsets, 1)))
    for e in entries:
        source = SAMPLES / e["file"]
        e["degraded"] = degrade(source, PUBLIC / "misraj-degraded" / source.name,
                                random.Random(f"{SEED}-{source.name}"))
    return entries


def read_member(url: str, info: zipfile.ZipInfo) -> bytes:
    """One request for one file of a remote zip."""
    start = info.header_offset
    size = 30 + len(info.filename.encode()) + 4096 + info.compress_size
    blob = fetch(url, {"Range": f"bytes={start}-{start + size - 1}"})
    name_len, extra_len = struct.unpack("<HH", blob[26:30])
    body = blob[30 + name_len + extra_len:][:info.compress_size]
    data = body if info.compress_type == zipfile.ZIP_STORED else zlib.decompress(body, -15)
    if zlib.crc32(data) != info.CRC:
        raise OSError(f"damaged download: {info.filename}")
    return data


def muharaf(count: int = 15) -> list[dict]:
    with zipfile.ZipFile(io.BufferedReader(RemoteFile(MUHARAF), 1 << 20)) as archive:
        infos = {i.filename: i for i in archive.infolist() if "__MACOSX" not in i.filename}
    pages = sorted(n for n in infos if n.lower().endswith((".jpg", ".jpeg", ".png", ".tif", ".tiff")))
    chosen = random.Random(f"{SEED}-muharaf").sample(pages, count)

    def one(item):
        i, name = item
        path = PUBLIC / "muharaf" / f"hand-{i:02d}.jpg"
        entry = save_page(read_member(MUHARAF, infos[name]), path)
        stem = name.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        labels = [n for n in infos if n != name and n.rsplit("/", 1)[-1].startswith(stem + ".")
                  or n.rsplit("/", 1)[-1].startswith(stem + "_annotate")]
        kept = []
        for label in labels:
            target = path.with_name(f"{path.stem}.{label.rsplit('.', 1)[-1]}")
            target.write_bytes(read_member(MUHARAF, infos[label]))
            kept.append(str(target.relative_to(SAMPLES)))
        return {"source": "muharaf", "kind": "handwriting", "origin": name, "labels": labels,
                "reference": next((k for k in kept if k.endswith(".xml")), None)} | entry

    with ThreadPoolExecutor(5) as pool:
        return list(pool.map(one, enumerate(chosen, 1)))


def long_document() -> list[dict]:
    import pdfplumber
    import pypdfium2
    data = fetch(LONG_PDF)
    # pdfplumber glues words together in this file; pdfium keeps the spaces.
    texts = [p.get_textpage().get_text_range() for p in pypdfium2.PdfDocument(data)]
    out = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for i, page in enumerate(pdf.pages, 1):
            path = PUBLIC / "long" / f"page-{i:02d}.jpg"
            buffer = io.BytesIO()
            page.to_image(resolution=200).original.convert("RGB").save(buffer, "PNG")
            entry = save_page(buffer.getvalue(), path)
            text = path.with_suffix(".txt")
            text.write_text(texts[i - 1], encoding="utf-8")
            out.append({"source": "long", "kind": "long-english", "origin": f"{LONG_PDF}#page={i}",
                        "reference": str(text.relative_to(SAMPLES))} | entry)
    return out


def main() -> int:
    entries, failed = [], {}
    with ThreadPoolExecutor(4) as pool:
        jobs = {name: pool.submit(fn) for name, fn in
                (("kaggle", kaggle), ("misraj", misraj), ("muharaf", muharaf),
                 ("long", long_document))}
        for name, job in jobs.items():
            try:
                found = job.result()
                entries += found
                print(f"{name}: {len(found)}")
            except Exception as exc:  # one source must not hide the others
                failed[name] = repr(exc)
                print(f"{name}: FAILED {exc!r}", file=sys.stderr)
    manifest = {"seed": SEED, "licenses": LICENSES, "failed": failed, "files": entries}
    (SAMPLES / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
