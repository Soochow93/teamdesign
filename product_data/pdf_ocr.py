"""Local, page-aware OCR for image-based product PDFs."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VISION_SCRIPT = Path(__file__).parent / "ocr" / "recognize_text.swift"
CACHE_DIR = ROOT / ".runtime" / "pdf-ocr-v1"


class OcrError(Exception):
    pass


def render_pages(pdf: Path, pages: list[int], pdftoppm: str, output_dir: Path) -> dict[int, Path]:
    """Render only the selected pages, batching adjacent pages into one command."""
    images = {}
    for _, group in groupby(enumerate(sorted(set(pages))), key=lambda pair: pair[1] - pair[0]):
        batch = [page for _, page in group]
        prefix = output_dir / f"batch-{batch[0]}"
        try:
            subprocess.run(
                [pdftoppm, "-f", str(batch[0]), "-l", str(batch[-1]), "-jpeg", "-scale-to", "1900", str(pdf), str(prefix)],
                capture_output=True, check=True, timeout=90,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise OcrError("PDF 页面渲染失败或超时，请检查原文件后重试。") from error
        for image in output_dir.glob(f"{prefix.name}-*.jpg"):
            images[int(image.stem.rsplit("-", 1)[1])] = image
    if set(images) != set(pages):
        raise OcrError("部分 PDF 页面无法渲染，请检查原文件后重试。")
    return images


def recognize_with_vision(images: list[Path], swift: str) -> list[list[dict]]:
    module_cache = CACHE_DIR / "swift-modules"
    module_cache.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [swift, "-module-cache-path", str(module_cache), str(VISION_SCRIPT), *map(str, images)],
        capture_output=True, text=True, encoding="utf-8", check=True, timeout=420,
    )
    return [json.loads(line) for line in result.stdout.splitlines()]


def recognize_tesseract_page(image: Path, executable: str, languages: str) -> list[dict]:
    result = subprocess.run(
        [executable, str(image), "stdout", "-l", languages, "--psm", "3", "tsv"],
        capture_output=True, text=True, encoding="utf-8", check=True, timeout=35,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},
    )
    rows = list(csv.DictReader(io.StringIO(result.stdout), delimiter="\t"))
    if not rows:
        return []
    width, height = int(rows[0]["width"]), int(rows[0]["height"])
    words = [row for row in rows if row["level"] == "5" and row["text"].strip()]
    lines = []
    for _, group in groupby(words, key=lambda row: (row["block_num"], row["par_num"], row["line_num"])):
        line = list(group)
        text = " ".join(word["text"] for word in line)
        text = re.sub(r"(?<=[\u3400-\u9fff]) (?=[\u3400-\u9fff])", "", text)
        lines.append({
            "text": text,
            "x": min(int(word["left"]) for word in line) / width,
            "y": min(int(word["top"]) for word in line) / height,
            "height": max(int(word["height"]) for word in line) / height,
        })
    return lines


def recognize_images(images: list[Path]) -> list[list[dict]]:
    swift = shutil.which("swift") if sys.platform == "darwin" else None
    if swift:
        try:
            result = recognize_with_vision(images, swift)
            if len(result) == len(images):
                return result
        except (OSError, subprocess.SubprocessError, ValueError):
            pass

    tesseract = shutil.which("tesseract")
    if not tesseract:
        raise OcrError("本机 OCR 不可用。请启用 macOS 的 Swift 工具链，或安装 Tesseract 并配置中文语言包。")
    result = subprocess.run([tesseract, "--list-langs"], capture_output=True, text=True, check=True, timeout=10)
    installed = set(result.stdout.splitlines())
    languages = [lang for lang in ("chi_sim", "chi_tra", "eng") if lang in installed]
    if not installed.intersection({"chi_sim", "chi_tra"}):
        raise OcrError("Tesseract 缺少中文语言包。请安装 chi_sim 或 chi_tra 后重试。")
    with ThreadPoolExecutor(max_workers=min(3, len(images))) as pool:
        return list(pool.map(lambda image: recognize_tesseract_page(image, tesseract, "+".join(languages)), images))


def recognize_pages(pdf: Path, pages: list[int], digest: str, pdftoppm: str) -> dict[int, list[dict]]:
    cache_file = CACHE_DIR / f"{digest}.json"
    try:
        cached = json.loads(cache_file.read_text(encoding="utf-8"))
        if set(cached) == {str(page) for page in pages}:
            return {int(page): lines for page, lines in cached.items()}
    except (OSError, ValueError):
        pass

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pdf-ocr-", dir=CACHE_DIR) as work:
        directory = Path(work)
        try:
            images = render_pages(pdf, pages, pdftoppm, directory)
            lines = recognize_images([images[page] for page in pages])
        except (OSError, subprocess.SubprocessError) as error:
            raise OcrError("PDF 图片文字识别失败或超时，请检查文件清晰度和本机 OCR 工具。") from error
        result = dict(zip(pages, lines, strict=True))
        temporary = directory / "result.json"
        temporary.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        temporary.replace(cache_file)
    return result
