#!/usr/bin/env python3
"""Generate component drafts for one selected destination product PDF.

The default mode is non-destructive. It extracts text from one product-library
PDF and writes a reviewable JSON draft. ``--apply`` also updates the static H5
page data for the selected destination and copies the selected PDF into the
page's local asset directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable

from pdf_ocr import OcrError, recognize_pages, render_pages
from product_registry import (
    DEFAULT_IMAGE,
    destination_record,
    load_products,
)


ROOT = Path(__file__).resolve().parent.parent
PRODUCT_LIBRARY_DIR = ROOT / "productlibrary"
DESTINATIONS_DIR = ROOT / "product_data" / "destinations"
COMPONENTS_DIR = ROOT / "product_data" / "components"
DRAFTS_DIR = ROOT / "product_data" / "component_drafts"
IMAGE_OVERRIDES_PATH = ROOT / "product_data" / "component_image_overrides.json"
COMPONENT_SOURCES_DIR = ROOT / "product_data" / "component_sources"
DEMO_DIR = ROOT / "product_data" / "all_destinations_h5_demo"
DEMO_HTML = DEMO_DIR / "index.html"
COMPONENT_IMAGE_DIR = DEMO_DIR / "assets" / "components" / "pages"

PRODUCTS = {product["key"]: product for product in load_products()}

CATEGORY_LABELS = {
    "scenic_experience": "景区",
    "ticket": "门票",
    "bbq_camp": "营地 / 烧烤",
    "camp": "营地",
    "activity": "活动",
    "lodging": "住宿",
    "meal": "餐饮",
    "wellness": "温泉 / 康养",
    "transport": "交通",
    "guide": "导游",
    "insurance": "保险",
}

SECTION_CATEGORIES = {
    "营地": "camp",
    "酒店": "lodging",
    "民宿": "lodging",
    "餐厅": "meal",
    "餐饮": "meal",
    "温泉": "wellness",
    "交通": "transport",
    "导游": "guide",
    "保险": "insurance",
}

SCENIC_KEYWORDS = ("景区", "古镇", "公园", "乐园", "博物馆", "古村", "峡谷", "湿地")
ACTIVITY_KEYWORDS = ("皮划艇", "骑行", "游船", "漂流", "越野", "热气球", "滑雪", "滑板车", "露营")
LODGING_KEYWORDS = ("酒店", "民宿", "度假村", "美宿")
MEAL_KEYWORDS = ("餐厅", "饭店", "餐饮", "烧烤", "烤肉")
CAMP_KEYWORDS = ("营地", "露营基地")
WELLNESS_KEYWORDS = ("温泉", "汤泉", "SPA")

# 交通、导游和保险由 shared 组件统一提供。产品库 PDF 只生成目的地专属组件，
# 避免新增产品时重复创建这三类组件。
SHARED_COMPONENT_CATEGORIES = frozenset({"transport", "guide", "insurance"})


class GenerationError(Exception):
    """A generation failure that can be explained directly in the maintenance UI."""


@dataclass
class Candidate:
    name: str
    description: str
    category: str
    page: int
    confidence: str


def find_pdftotext() -> str | None:
    configured = shutil.which("pdftotext")
    if configured:
        return configured
    for candidate in (
        "/opt/homebrew/bin/pdftotext",
        "/usr/local/bin/pdftotext",
        "/Users/soochow/.cache/codex-runtimes/codex-primary-runtime/dependencies/native/poppler/poppler/bin/pdftotext",
        "/Users/soochow/.cache/codex-runtimes/codex-primary-runtime/dependencies/bin/override/pdftotext",
    ):
        if Path(candidate).exists():
            return candidate
    return None


def extract_pages(source_pdf: Path) -> list[str]:
    executable = find_pdftotext()
    if not executable:
        raise RuntimeError(
            "未找到 pdftotext。请安装 Poppler，或设置 PDFTOTEXT 环境变量后重试。"
        )
    result = subprocess.run(
        [executable, "-layout", str(source_pdf), "-"],
        check=True,
        capture_output=True,
    )
    text = result.stdout.decode("utf-8", errors="replace")
    pages = text.replace("\r", "").split("\f")
    # pdftotext adds one trailing split item after the final form feed.
    # Preserve a real image-only final PDF page when it has no extracted text.
    if pages and not pages[-1].strip():
        pages.pop()
    return pages


def load_reviewed_candidates(product_key: str, source_pdf: Path, page_count: int) -> list[Candidate]:
    """Use hand-checked page mappings only for the exact PDF they describe."""
    path = COMPONENT_SOURCES_DIR / f"{product_key}.json"
    if not path.is_file():
        return []
    source = json.loads(path.read_text(encoding="utf-8"))
    with source_pdf.open("rb") as pdf:
        if hashlib.file_digest(pdf, "sha256").hexdigest() != source["sha256"]:
            return []

    candidates = [Candidate(**item, confidence="high") for item in source["components"]]
    if any(not 1 <= item.page <= page_count for item in candidates):
        raise GenerationError("产品组件的来源页配置超出了 PDF 页数，请核对后重试。")
    return candidates


def clean_line(value: str) -> str:
    value = re.sub(r"\s+", " ", value).strip()
    value = value.strip("·•-—:：")
    return value


def is_section(line: str) -> str | None:
    compact = clean_line(line).replace(" ", "")
    for keyword, category in SECTION_CATEGORIES.items():
        if keyword in compact and (compact.endswith("介绍") or compact.endswith("推荐")):
            return category
    return None


def remove_heading_suffix(line: str) -> tuple[str, str]:
    match = re.search(r"[【\[]建议[^】\]]*[】\]]", line)
    if not match:
        return clean_line(line), ""
    prefix = line[: match.start()]
    name_match = re.search(r"([^\s。；:：，,]{2,40})\s*$", prefix)
    name = clean_line(name_match.group(1) if name_match else prefix)
    suffix = clean_line(line[match.end() :])
    return name, suffix


def looks_like_short_title(line: str) -> bool:
    if not 2 <= len(line) <= 36:
        return False
    if any(mark in line for mark in ("。", "，", "、", "；", "：", ":", "！", "？", "➡", "→", "➕", "+")):
        return False
    if line.startswith(("产品介绍", "季节建议", "Tips", "说明")):
        return False
    return any(keyword in line for keyword in SCENIC_KEYWORDS + ACTIVITY_KEYWORDS + LODGING_KEYWORDS + MEAL_KEYWORDS + CAMP_KEYWORDS + WELLNESS_KEYWORDS)


def infer_category(name: str, section: str | None, has_duration: bool) -> tuple[str, str]:
    compact = name.replace(" ", "")
    if section and section != "product":
        return section, "high"
    if any(keyword in compact for keyword in WELLNESS_KEYWORDS):
        return "wellness", "medium"
    if any(keyword in compact for keyword in LODGING_KEYWORDS):
        return "lodging", "medium"
    if any(keyword in compact for keyword in MEAL_KEYWORDS):
        return "meal", "medium"
    if any(keyword in compact for keyword in CAMP_KEYWORDS):
        return "camp", "medium"
    if has_duration or any(keyword in compact for keyword in SCENIC_KEYWORDS):
        return "scenic_experience", "medium"
    if any(keyword in compact for keyword in ACTIVITY_KEYWORDS):
        return "activity", "medium"
    return "scenic_experience", "low"


def append_text(lines: Iterable[str], limit: int = 600) -> str:
    value = clean_line(" ".join(lines))
    return value[:limit].rstrip()


def extract_candidates(pages: list[str]) -> list[Candidate]:
    candidates: list[Candidate] = []
    current_section: str | None = None
    last_candidate: Candidate | None = None
    has_seen_suggested_heading = False

    for page_number, page in enumerate(pages, 1):
        lines = [clean_line(line) for line in page.splitlines()]
        lines = [line for line in lines if line]
        index = 0
        while index < len(lines):
            line = lines[index]
            section = is_section(line)
            if section:
                current_section = section
                last_candidate = None
                index += 1
                continue
            if "产品介绍" in line:
                current_section = "product"
                last_candidate = None
                index += 1
                continue
            if re.search(r"(?:漂流|餐厅|酒店|景区|营地)介绍$", line):
                last_candidate = None
                index += 1
                continue

            suggestion_heading = bool(re.search(r"[【\[]建议[^】\]]*[】\]]", line))
            name, suffix = remove_heading_suffix(line)
            has_duration = bool(suffix)
            is_suggested_heading = suggestion_heading
            is_short_title = looks_like_short_title(line)
            allow_short_title = current_section in {"camp", "lodging", "meal", "wellness"} or has_seen_suggested_heading
            if is_suggested_heading or (is_short_title and allow_short_title):
                category, confidence = infer_category(name, current_section, has_duration)
                if len(name) >= 2 and not any(existing.name == name and existing.page == page_number for existing in candidates):
                    description_lines: list[str] = []
                    if suffix:
                        description_lines.append(suffix)
                    lookahead = index + 1
                    while lookahead < len(lines):
                        next_line = lines[lookahead]
                        if is_section(next_line) or re.search(r"[【\[]建议[^】\]]*[】\]]", next_line):
                            break
                        next_name, _ = remove_heading_suffix(next_line)
                        if looks_like_short_title(next_line) and next_name == next_line:
                            break
                        description_lines.append(next_line)
                        lookahead += 1
                    candidate = Candidate(
                        name=name,
                        description=append_text(description_lines),
                        category=category,
                        page=page_number,
                        confidence=confidence,
                    )
                    candidates.append(candidate)
                    last_candidate = candidate
                    has_seen_suggested_heading = has_seen_suggested_heading or is_suggested_heading
                    index = lookahead
                    continue

            if last_candidate and len(line) > 10:
                merged = append_text((last_candidate.description, line))
                last_candidate.description = merged
            index += 1

    return deduplicate_candidates(candidates)


def extract_ocr_candidates(scan_pages: dict[int, list[dict]]) -> list[Candidate]:
    """Pair a prominent short heading with nearby body text in the same column."""
    candidates = []
    introductory_headings = {"乐园简介", "景区简介"}
    index_headings = {"交通网络", "乐园五大分区", "五大精神建筑", "目录", "联系方式"}
    activity_words = ACTIVITY_KEYWORDS + ("运动", "晚会", "徒步", "攀岩", "射箭")
    for page, observations in sorted(scan_pages.items()):
        lines = sorted(observations, key=lambda line: (round(line["y"], 2), line["x"]))
        if any(line["text"].strip() in index_headings and line["y"] < 0.25 for line in lines):
            continue
        for line in lines:
            title = clean_line(line["text"])
            compact = re.sub(r"\s+", "", title)
            if not (2 <= len(compact) <= 26 and re.search(r"[\u3400-\u9fff]{2}", compact)):
                continue
            if compact in introductory_headings or any(mark in compact for mark in "。；，、！？："):
                continue
            suggested = bool(re.search(r"[【\[]建议[^】\]]*[】\]]", title))
            named_activity = looks_like_short_title(title)
            if line["y"] > 0.87 or (line["height"] > 0.16 and not named_activity and not suggested):
                continue
            body = []
            for row in lines:
                han_count = len(re.findall(r"[\u3400-\u9fff]", row["text"]))
                if row is line or han_count < 5:
                    continue
                below = line["y"] + max(line["height"] * 0.8, 0.018) <= row["y"] <= line["y"] + 0.67
                same_column = below and abs(row["x"] - line["x"]) <= 0.095
                centered_heading = below and 0.27 <= line["x"] <= 0.55 and han_count >= 22 and row["x"] < line["x"]
                side_by_side = (
                    -0.05 <= row["y"] - line["y"] <= 0.23 and row["x"] - line["x"] >= 0.13
                    and han_count >= 15 and line["height"] >= row["height"] * 1.5
                )
                if same_column or centered_heading or side_by_side:
                    body.append(row)
            if sum(len(row["text"]) for row in body) < 21:
                continue
            body_height = sorted(row["height"] for row in body)[len(body) // 2]
            if not suggested and not named_activity and line["height"] < body_height * 1.12:
                continue
            name, suffix = remove_heading_suffix(title)
            description = clean_line(suffix + "".join(row["text"].strip() for row in body))[:600]
            if any(word in name for word in CAMP_KEYWORDS):
                category = "bbq_camp"
            elif any(word in name for word in activity_words):
                category = "activity"
            elif "主题餐厅" in description and not named_activity:
                category = "meal"
            else:
                category, _ = infer_category(name, None, False)
            candidates.append(Candidate(name, description, category, page, "medium"))
            break
    return deduplicate_candidates(candidates)


def deduplicate_candidates(candidates: list[Candidate]) -> list[Candidate]:
    result: list[Candidate] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = re.sub(r"\s+", "", candidate.name)
        if key in seen:
            continue
        seen.add(key)
        result.append(candidate)
    return result


def stable_component_id(product_key: str, name: str, category: str) -> str:
    digest = hashlib.sha1(f"{product_key}|{category}|{name}".encode("utf-8")).hexdigest()[:10]
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "item"
    return f"comp_generated_{product_key}_{slug}_{digest}"


def relative_source_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path.resolve())


def load_image_overrides() -> dict[str, list[str]]:
    if not IMAGE_OVERRIDES_PATH.exists():
        return {}
    value = json.loads(IMAGE_OVERRIDES_PATH.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise RuntimeError(f"组件图片覆盖配置格式错误：{IMAGE_OVERRIDES_PATH}")
    return {
        str(component_id): [str(path) for path in paths]
        for component_id, paths in value.items()
        if isinstance(paths, list)
    }


def build_draft(
    product_key: str,
    source_pdf: Path,
    pages: list[str],
    candidates: list[Candidate],
    image_paths_by_page: dict[int, list[str]] | None = None,
    image_overrides: dict[str, list[str]] | None = None,
    *,
    generation_method: str = "pdftotext-heading-heuristic",
) -> dict:
    product = PRODUCTS[product_key]
    components = []
    for candidate in candidates:
        if candidate.category in SHARED_COMPONENT_CATEGORIES:
            continue
        component = {
            "id": stable_component_id(product_key, candidate.name, candidate.category),
            "name": candidate.name,
            "destination_id": product["destination_id"],
            "destination_ids": [product["destination_id"]],
            "category": candidate.category,
            "category_label": CATEGORY_LABELS.get(candidate.category, candidate.category),
            "description": candidate.description or "待人工补充产品说明。",
            "source_scope": "product_library",
            "source_pdf": relative_source_path(source_pdf),
            "source_pages": [candidate.page],
            "status": "draft",
            "relation_label": "产品库",
            "generation_method": generation_method,
            "needs_review": candidate.confidence != "high",
            "review_confidence": candidate.confidence,
            "combination": {
                "randomizable": True,
                "requires_confirmation": [],
                "incompatible_with": [],
                "notes": "生成草稿，发布前请人工确认名称、分类和描述。",
            },
        }
        override_images = (image_overrides or {}).get(component["id"], [])
        image_candidates = override_images or (image_paths_by_page or {}).get(candidate.page, [])
        if image_candidates:
            component["image_candidates"] = image_candidates
            component["image"] = image_candidates[0]
        components.append(component)
    return {
        "schema_version": "1.0",
        "generated_at": date.today().isoformat(),
        "product": {
            "key": product_key,
            "name": product["name"],
            "destination_id": product["destination_id"],
        },
        "source_pdf": relative_source_path(source_pdf),
        "source_page_count": len(pages),
        "generation_method": generation_method,
        "needs_review": True,
        "review_notes": [
            "生成结果是候选组件草稿，需要人工确认组件边界、分类和描述。",
            "项目来源内容不会自动并入产品库组件。",
        ],
        "components": components,
    }


def load_embedded_page_data() -> tuple[str, dict, re.Match[str]]:
    text = DEMO_HTML.read_text(encoding="utf-8")
    match = re.search(r"const data=(\{.*?\});\nconst cats=", text, re.S)
    if not match:
        raise RuntimeError(f"无法在 {DEMO_HTML} 中定位页面数据")
    return text, json.loads(match.group(1)), match


def write_embedded_page_data(text: str, data: dict, match: re.Match[str]) -> None:
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    updated = text[: match.start(1)] + raw + text[match.end(1) :]
    temporary = DEMO_HTML.with_suffix(".html.tmp")
    temporary.write_text(updated, encoding="utf-8")
    temporary.replace(DEMO_HTML)


def find_pdfimages() -> str | None:
    configured = shutil.which("pdfimages")
    if configured:
        return configured
    for candidate in (
        "/opt/homebrew/bin/pdfimages",
        "/usr/local/bin/pdfimages",
        "/Users/soochow/.cache/codex-runtimes/codex-primary-runtime/dependencies/native/poppler/poppler/bin/pdfimages",
    ):
        if Path(candidate).exists():
            return candidate
    return None


def extract_component_images(
    product_key: str, source_pdf: Path, page_count: int, *, version: str | None = None
) -> dict[int, list[str]]:
    """Save embedded images in PDF extraction order, numbered within each page."""
    executable = find_pdfimages()
    asset_dir = COMPONENT_IMAGE_DIR / product_key
    if version:
        asset_dir /= f"ocr-{version[:16]}"
    image_name = re.compile(r"page-(\d+)-(\d+)\.(?:jpg|png)")
    existing: dict[int, list[Path]] = {}
    for path in asset_dir.glob("page-*-*.*"):
        match = image_name.fullmatch(path.name)
        if match and 1 <= int(match[1]) <= page_count:
            existing.setdefault(int(match[1]), []).append(path)
    if not executable:
        for paths in existing.values():
            paths.sort(key=lambda path: int(path.stem.rsplit("-", 1)[1]))
        return {
            page: [path.relative_to(DEMO_DIR).as_posix() for path in paths]
            for page, paths in existing.items()
        }

    inventory = subprocess.run(
        [executable, "-list", str(source_pdf)], check=True, capture_output=True, text=True
    ).stdout
    # Transparency masks are reported as separate entries alongside their images.
    image_entries = re.findall(r"^\s*(\d+)\s+(\d+)\s+(?:image|stencil)\s", inventory, re.MULTILINE)
    image_keys = [(int(page), int(number)) for page, number in image_entries]
    if not image_keys:
        return {}

    image_paths_by_page: dict[int, list[str]] = {}
    with tempfile.TemporaryDirectory(prefix=f"component-images-{product_key}-") as temporary_dir:
        prefix = Path(temporary_dir) / "image"
        subprocess.run(
            [executable, "-j", "-png", "-p", str(source_pdf), str(prefix)],
            check=True,
            capture_output=True,
        )
        extracted = {}
        for path in prefix.parent.iterdir():
            match = re.fullmatch(r"image-(\d+)-(\d+)\.(jpg|png)", path.name)
            if match:
                extracted[int(match[1]), int(match[2])] = path

        if any(key not in extracted for key in image_keys):
            raise GenerationError("产品文件的部分图片未能提取，请检查文件后重试。")
        for page, image_number in image_keys:
            source_image = extracted[page, image_number]
            page_paths = image_paths_by_page.setdefault(page, [])
            target = asset_dir / f"page-{page:02d}-{len(page_paths) + 1:02d}{source_image.suffix}"
            copy_file_atomic(source_image, target)
            page_paths.append(target.relative_to(DEMO_DIR).as_posix())

    for page, page_paths in image_paths_by_page.items():
        current_paths = set(page_paths)
        for old_image in existing.get(page, []):
            if old_image.relative_to(DEMO_DIR).as_posix() not in current_paths:
                old_image.unlink(missing_ok=True)
    return image_paths_by_page


def find_pdftoppm() -> str | None:
    configured = shutil.which("pdftoppm")
    if configured:
        return configured
    candidate = "/Users/soochow/.cache/codex-runtimes/codex-primary-runtime/dependencies/bin/override/pdftoppm"
    return candidate if Path(candidate).exists() else None


def stage_ocr_covers(product_key: str, source_pdf: Path, candidates: list[Candidate], digest: str, pdftoppm: str) -> dict[int, list[str]]:
    """Store covers by PDF version so earlier components keep their original images."""
    pages = sorted({candidate.page for candidate in candidates if candidate.category not in SHARED_COMPONENT_CATEGORIES})
    folder = COMPONENT_IMAGE_DIR / product_key / f"ocr-{digest[:16]}"
    targets = {page: folder / f"page-{page:02d}.jpg" for page in pages}
    missing = [page for page, path in targets.items() if not path.is_file()]
    if missing:
        with tempfile.TemporaryDirectory(prefix="ocr-component-covers-") as work:
            images = render_pages(source_pdf, missing, pdftoppm, Path(work))
            for page, image in images.items():
                copy_file_atomic(image, targets[page])
    return {page: [path.relative_to(DEMO_DIR).as_posix()] for page, path in targets.items()}


def render_pdf_previews(product_key: str, source_pdf: Path) -> Path | None:
    executable = find_pdftoppm()
    if not executable:
        return None
    preview_dir = DEMO_DIR / "assets" / "pdf" / product_key
    preview_dir.mkdir(parents=True, exist_ok=True)
    for existing in preview_dir.glob("page-*.jpg"):
        existing.unlink()
    temporary_prefix = preview_dir / ".page"
    subprocess.run(
        [executable, "-jpeg", "-scale-to", "1400", str(source_pdf), str(temporary_prefix)],
        check=True,
        capture_output=True,
    )
    generated = sorted(preview_dir.glob(".page-*.jpg"))
    for index, page in enumerate(generated, 1):
        page.replace(preview_dir / f"page-{index:02d}.jpg")
    return preview_dir


def belongs_to_destination(component: dict, destination_id: str) -> bool:
    destination_ids = component.get("destination_ids")
    if destination_ids is None:
        destination_ids = [component.get("destination_id")]
    return destination_id in destination_ids


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def copy_file_atomic(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp-{os.getpid()}")
    try:
        shutil.copy2(source, temporary)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def materialize_product_pdf(product_key: str, source_pdf: Path) -> Path:
    pdf_name = PRODUCTS[product_key].get("pdf")
    if not pdf_name:
        raise RuntimeError("当前产品还没有配置 PDF 文件。请先在维护页上传 PDF。")
    target = PRODUCT_LIBRARY_DIR / pdf_name
    if source_pdf.resolve() != target.resolve():
        copy_file_atomic(source_pdf, target)
    return target


def apply_draft(product_key: str, source_pdf: Path, draft: dict) -> list[Path]:
    components = [
        component
        for component in draft.get("components", [])
        if component.get("category") not in SHARED_COMPONENT_CATEGORIES
    ]
    if not components:
        raise GenerationError("未从产品库 PDF 提取到目的地专属组件，已保留现有组件。")

    product = PRODUCTS[product_key]
    destination_id = product["destination_id"]
    canonical_pdf = materialize_product_pdf(product_key, source_pdf)
    text, data, match = load_embedded_page_data()

    component_dir = COMPONENTS_DIR / destination_id
    destination_file = DESTINATIONS_DIR / f"{destination_id}.json"
    destination_data = None
    if destination_file.exists():
        destination_data = json.loads(destination_file.read_text(encoding="utf-8"))
    if destination_data is None:
        destination_data = destination_record(product)

    append_only = draft.get("generation_method") == "pdf-ocr"
    old_ids = {
        item["id"]
        for item in data["components"]
        if belongs_to_destination(item, destination_id)
        and (
            item.get("source_scope") == "product_library"
            or item.get("category") in SHARED_COMPONENT_CATEGORIES
        )
    }
    if destination_data is not None:
        indexed_ids = set(destination_data.get("component_ids", []))
        old_ids.update(
            item["id"]
            for item in data["components"]
            if item["id"] in indexed_ids
            and (
                item.get("source_scope") == "product_library"
                or item.get("category") in SHARED_COMPONENT_CATEGORIES
            )
        )
    if component_dir.exists():
        for component_file in component_dir.glob("*.json"):
            try:
                existing_component = json.loads(component_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if (
                existing_component.get("source_scope") == "product_library"
                or existing_component.get("category") in SHARED_COMPONENT_CATEGORIES
            ) and existing_component.get("id"):
                old_ids.add(existing_component["id"])

    if append_only:
        old_ids.clear()
        existing_ids = {item["id"] for item in data["components"]}
        existing_names = {
            re.sub(r"\s+", "", item["name"]).casefold()
            for item in data["components"] if belongs_to_destination(item, destination_id)
        }
        components = [
            item for item in components
            if item["id"] not in existing_ids and re.sub(r"\s+", "", item["name"]).casefold() not in existing_names
        ]

    data["components"] = [item for item in data["components"] if item["id"] not in old_ids]

    active_components = []
    for component in components:
        active = dict(component)
        active["source_pdf"] = relative_source_path(canonical_pdf)
        active["status"] = "active"
        active["needs_review"] = bool(component.get("needs_review", True))
        data["components"].append(active)
        active_components.append(active)

    matching_destination = next(
        (destination for destination in data["destinations"] if destination["id"] == destination_id),
        None,
    )
    if matching_destination is None:
        matching_destination = destination_record(product)
        data["destinations"].append(matching_destination)
    component_images = list(matching_destination.get("image_candidates") or []) if append_only else []
    for component in active_components:
        for image_path in component.get("image_candidates", []):
            if image_path not in component_images:
                component_images.append(image_path)
    destination_image = (matching_destination.get("image") if append_only else None) or (
        component_images[0] if component_images else product.get("image") or DEFAULT_IMAGE
    )
    matching_destination.update(
        {
            "key": product_key,
            "name": product["name"],
            "description": product.get("description") or "",
            "pdf": canonical_pdf.name,
            "source_pdf": relative_source_path(canonical_pdf),
            "pages": draft["source_page_count"],
            "image": destination_image,
            "image_candidates": component_images or [destination_image],
            "count": sum(
                1
                for item in data["components"]
                if belongs_to_destination(item, destination_id) or "shared" in item.get("destination_ids", [])
            ),
        }
    )

    if destination_data is not None:
        destination_data.update(
            {
                "key": product_key,
                "name": product["name"],
                "description": product.get("description") or "",
                "pdf": canonical_pdf.name,
                "source_pdf": relative_source_path(canonical_pdf),
                "pages": draft["source_page_count"],
                "image": destination_image,
                "image_candidates": component_images or [destination_image],
                "count": matching_destination["count"],
            }
        )

    component_dir.mkdir(parents=True, exist_ok=True)
    stale_files = []
    for component_file in component_dir.glob("*.json"):
        try:
            existing_component = json.loads(component_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if existing_component.get("id") in old_ids:
            stale_files.append(component_file)
    for component_file in stale_files:
        component_file.unlink()
    for component in active_components:
        write_json(component_dir / f"{component['id']}.json", component)

    destination_data.update(
        {
            "key": product_key,
            "name": product["name"],
            "source_pdf": relative_source_path(canonical_pdf),
            "component_ids": [component["id"] for component in active_components]
            + [component_id for component_id in destination_data.get("component_ids", []) if component_id not in old_ids],
        }
    )
    write_json(destination_file, destination_data)

    local_pdf = DEMO_DIR / canonical_pdf.name
    if canonical_pdf.resolve() != local_pdf.resolve():
        copy_file_atomic(canonical_pdf, local_pdf)

    source_archive = ROOT / "product_data" / "source_text" / canonical_pdf.name
    if canonical_pdf.resolve() != source_archive.resolve():
        copy_file_atomic(canonical_pdf, source_archive)

    preview_dir = render_pdf_previews(product_key, canonical_pdf)
    write_embedded_page_data(text, data, match)
    changed = [component_dir, destination_file, local_pdf, source_archive, DEMO_HTML]
    if preview_dir is not None:
        changed.append(preview_dir)
    return changed


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="为指定产品库 PDF 生成组件草稿")
    parser.add_argument("--product", required=True, choices=sorted(PRODUCTS), help="产品 key，例如 moganshan")
    parser.add_argument("--source-pdf", type=Path, help="更新后的产品库 PDF，默认使用 productlibrary 中对应文件")
    parser.add_argument("--output", type=Path, help="组件草稿输出路径，默认写入 product_data/component_drafts/<product>.json")
    parser.add_argument("--apply", action="store_true", help="将该产品草稿写入对应组件目录并更新 H5 页面数据")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    product = PRODUCTS[args.product]
    source_pdf = args.source_pdf
    if source_pdf is None and product.get("pdf"):
        candidates = [PRODUCT_LIBRARY_DIR / product["pdf"], DEMO_DIR / product["pdf"]]
        source_pdf = next((candidate for candidate in candidates if candidate.exists()), candidates[0])
    if source_pdf is None or not source_pdf.expanduser().resolve().exists():
        raise SystemExit(f"产品库 PDF 不存在：{source_pdf}")
    source_pdf = source_pdf.expanduser().resolve()

    pages = extract_pages(source_pdf)
    scan_pages = [number for number, page in enumerate(pages, 1) if not page.strip()]
    candidates = extract_candidates(pages)
    generation_method = "pdftotext-heading-heuristic"
    pdftoppm = None
    digest = None
    if scan_pages:
        reviewed = load_reviewed_candidates(args.product, source_pdf, len(pages)) if len(scan_pages) == len(pages) else []
        if reviewed:
            candidates = reviewed
            generation_method = "reviewed-image-pdf"
        else:
            pdftoppm = find_pdftoppm()
            if not pdftoppm:
                raise GenerationError("这份 PDF 包含图片页面。请安装 Poppler 并将 pdftoppm 加入 PATH 后重试。")
            with source_pdf.open("rb") as pdf:
                digest = hashlib.file_digest(pdf, "sha256").hexdigest()
            recognized = recognize_pages(source_pdf, scan_pages, digest, pdftoppm)
            scanned_candidates = extract_ocr_candidates(recognized)
            if scanned_candidates or not candidates:
                candidates = deduplicate_candidates(candidates + scanned_candidates)
                generation_method = "pdf-ocr"

    if args.apply and not any(item.category not in SHARED_COMPONENT_CATEGORIES for item in candidates):
        raise GenerationError("未识别到可生成的项目标题，请检查 PDF 的清晰度和项目说明。已保留现有组件。")

    image_paths_by_page = None
    if args.apply:
        ocr_version = digest if generation_method == "pdf-ocr" else None
        image_paths_by_page = extract_component_images(args.product, source_pdf, len(pages), version=ocr_version)
        if ocr_version and pdftoppm:
            missing_covers = [candidate for candidate in candidates if candidate.page not in image_paths_by_page]
            image_paths_by_page.update(stage_ocr_covers(args.product, source_pdf, missing_covers, ocr_version, pdftoppm))
    image_overrides = load_image_overrides()
    draft = build_draft(
        args.product, source_pdf, pages, candidates, image_paths_by_page, image_overrides,
        generation_method=generation_method,
    )
    output = (args.output or DRAFTS_DIR / f"{args.product}.json").expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"产品：{product['name']}（{args.product}）")
    print(f"来源：{source_pdf}")
    print(f"页数：{len(pages)}")
    print(f"候选组件：{len(candidates)}")
    print(f"目的地专属组件：{len(draft['components'])}")
    print(f"草稿：{output}")

    if args.apply:
        changed = apply_draft(args.product, source_pdf, draft)
        print("已应用到：")
        for path in changed:
            print(f"  {path}")
    else:
        print("当前为草稿模式。确认结果后追加 --apply 才会更新页面数据。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (GenerationError, OcrError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(1) from None
    except subprocess.CalledProcessError as error:
        detail = error.stderr.decode("utf-8", errors="replace").strip()
        print(f"产品文件处理失败：{detail}", file=sys.stderr)
        raise SystemExit(error.returncode or 1)
