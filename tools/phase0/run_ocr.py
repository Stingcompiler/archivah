"""T0.6: read the public sample with one engine, locally.

Writes samples/public/out/<engine>/<set>/<page>.json. Pages already read are
skipped, so an interrupted run continues. Run one engine at a time: two at once
would spoil the time and memory figures.

    uv run python run_ocr.py nuqta-0.8b
    uv run python run_ocr.py nuqta-4b
    uv run --python 3.12 --no-project --with paddlepaddle==3.3.1 \
        --with "paddleocr[doc-parser]==3.8.0" python run_ocr.py paddle-1.8
    uv run --python 3.12 --no-project --with mlx-vlm==0.8.6 \
        python run_ocr.py unlimited-2 --sets long

llama-server (llama.cpp) must be on PATH for the first three.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import math
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from PIL import Image

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
PUBLIC, MODELS = SAMPLES / "public", SAMPLES / "models"
SETS = ("misraj", "misraj-degraded", "kaggle", "muharaf", "long")
MAX_TOKENS = 4096
NUQTA_PROMPT = ("Transcribe the Arabic text in this image exactly as written. "
                "Include only the diacritics (tashkeel) that are visible in the image.")


def footprint_mb(pid: int) -> float:
    """Physical memory of a process, GPU buffers included (macOS)."""
    text = subprocess.run(["footprint", str(pid)], capture_output=True, text=True).stdout
    m = re.search(r"Footprint:\s*([\d.]+)\s*(KB|MB|GB)", text)
    return float(m[1]) * {"KB": 1 / 1024, "MB": 1, "GB": 1024}[m[2]] if m else 0.0


class LlamaServer:
    def __init__(self, model: str, mmproj: str, port: int, *extra: str):
        self.url = f"http://127.0.0.1:{port}"
        self.process = subprocess.Popen(
            ["llama-server", "-m", str(MODELS / model), "--mmproj", str(MODELS / mmproj),
             "--host", "127.0.0.1", "--port", str(port), "--temp", "0", "-np", "1", "--load-mode", "none",
             "--cache-ram", "0", *extra],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(240):
            if self.process.poll() is not None:
                raise RuntimeError("llama-server stopped while loading")
            try:
                with urllib.request.urlopen(self.url + "/health", timeout=2) as r:
                    if r.status == 200:
                        return
            except OSError:
                time.sleep(0.5)
        self.close()
        raise RuntimeError("llama-server did not become ready")

    def close(self):
        self.process.terminate()
        self.process.wait(20)


class Nuqta:
    def __init__(self, size: str):
        quant = {"0.8b": "Q8_0", "4b": "Q4_K_M"}[size]
        self.server = LlamaServer(f"nuqta-ocr-{size}-{quant}.gguf", f"nuqta-ocr-{size}-mmproj-f16.gguf",
                                  8191, "-c", "12288", "--image-max-tokens", "4096", "--jinja")

    def read(self, path: Path) -> dict:
        image = Image.open(path).convert("RGB")
        w, h = image.size
        if max(w, h) <= 2 * min(w, h) and min(w, h) >= 450:  # the model card's page rule
            scale = math.sqrt(2_400_000 / (w * h))
            image = image.resize((round(w * scale), round(h * scale)), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
        body = {
            "temperature": 0, "max_tokens": MAX_TOKENS,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {
                    "url": "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()}},
                {"type": "text", "text": NUQTA_PROMPT}]}]}
        request = urllib.request.Request(self.server.url + "/v1/chat/completions",
                                         json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=900) as response:
            answer = json.load(response)
        text = re.sub(r"<think>.*?</think>", "", answer["choices"][0]["message"]["content"], flags=re.S)
        return {"text": text.strip(), "tokens": answer["usage"]["completion_tokens"],
                "cut": answer["choices"][0]["finish_reason"] == "length"}

    def memory(self) -> float:
        return footprint_mb(self.server.process.pid)

    def close(self):
        self.server.close()


class Paddle:
    """The full pipeline: layout detection here, recognition in llama-server."""

    def __init__(self):
        import os
        self.pid = os.getpid()
        self.server = LlamaServer("PaddleOCR-VL-1.8-GGUF.gguf", "PaddleOCR-VL-1.8-GGUF-mmproj.gguf",
                                  8192, "-c", "8192")
        from paddleocr import PaddleOCRVL
        self.pipeline = PaddleOCRVL(pipeline_version="v1.8", vl_rec_backend="llama-cpp-server",
                                    vl_rec_server_url=self.server.url + "/v1",
                                    vl_rec_max_concurrency=1, use_layout_deform=True,
                                    # keep headers and footers: invoice numbers live there
                                    markdown_ignore_labels=[])

    def read(self, path: Path) -> dict:
        parts = [r.markdown["markdown_texts"] for r in self.pipeline.predict(str(path))]
        return {"text": "\n".join(parts).strip(), "tokens": None, "cut": False}

    def memory(self) -> float:
        return footprint_mb(self.server.process.pid) + footprint_mb(self.pid)

    def close(self):
        self.server.close()


class Unlimited:
    def __init__(self):
        from mlx_vlm import load
        self.model, self.processor = load(str(MODELS / "unlimited-ocr-2"))

    def read(self, path: Path) -> dict:
        from mlx_vlm import generate
        from mlx_vlm.prompt_utils import apply_chat_template
        prompt = apply_chat_template(self.processor, self.model.config, "Multi page parsing.", num_images=1)
        out = generate(self.model, self.processor, prompt, image=[str(path)],
                       max_tokens=MAX_TOKENS, temperature=0.0, verbose=False)
        text = re.sub(r"</?PAGE>|<BLOCK>.*?<FORK>", "\n", out.text)
        return {"text": text.strip(), "raw": out.text, "tokens": out.generation_tokens,
                "cut": out.generation_tokens >= MAX_TOKENS}

    def memory(self) -> float:
        import mlx.core as mx
        return mx.get_peak_memory() / 2**20

    def close(self):
        pass


ENGINES = {"nuqta-0.8b": lambda: Nuqta("0.8b"), "nuqta-4b": lambda: Nuqta("4b"),
           "paddle-1.8": Paddle, "unlimited-2": Unlimited}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("engine", choices=ENGINES)
    ap.add_argument("--sets", nargs="+", default=list(SETS[:4]), choices=SETS)
    ap.add_argument("--limit", type=int, help="pages per set")
    args = ap.parse_args()

    todo = []
    for name in args.sets:
        for page in sorted((PUBLIC / name).glob("*.jpg"))[:args.limit]:
            out = PUBLIC / "out" / args.engine / name / f"{page.stem}.json"
            if not out.exists():
                todo.append((page, out))
    if not todo:
        print("nothing to do")
        return 0

    started = time.time()
    engine = ENGINES[args.engine]()
    print(f"{args.engine}: loaded in {time.time() - started:.0f}s, {len(todo)} pages", flush=True)
    try:
        for page, out in todo:
            t = time.time()
            try:
                result = engine.read(page)
            except Exception as exc:  # a failed page is a result, and is counted
                result = {"text": "", "tokens": None, "cut": False, "error": repr(exc)[:300]}
            result |= {"seconds": round(time.time() - t, 2), "memory_mb": round(engine.memory())}
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"{out.parent.name}/{page.stem} {result['seconds']}s {result['memory_mb']}MB "
                  f"chars={len(result['text'])}{' CUT' if result['cut'] else ''}"
                  f"{' ' + result['error'] if 'error' in result else ''}", flush=True)
    finally:
        engine.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
