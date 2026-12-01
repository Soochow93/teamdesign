"""Create editable Word and matching PDF team-building itineraries."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from PIL import Image, ImageOps

BLUE = "5388EA"
PALE = "F9F7EE"
INK = "212733"
GRID = "D5D9E0"
FONT = "Heiti SC" if sys.platform == "darwin" else "Microsoft YaHei" if sys.platform == "win32" else "Noto Sans CJK SC"
FORMATS = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
CATEGORIES = {
    "transport": "交通", "scenic_experience": "景区", "ticket": "门票", "activity": "活动项目",
    "team_building_activity": "团建活动", "meal": "餐饮", "lodging": "住宿", "camp": "营地 / 烧烤",
    "bbq_camp": "营地 / 烧烤", "guide": "导游", "insurance": "保险", "wellness": "温泉 / 康养",
}


class ExportError(Exception):
    """A diagnostic suitable for the export status shown on the card."""


@dataclass
class ScheduleItem:
    day: int
    time: str
    title: str
    category: str
    description: str
    images: list[Path] = field(default_factory=list)


def text(value: object, limit: int = 500) -> str:
    if not isinstance(value, (str, int, float)):
        return ""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", str(value)).strip()[:limit]


def schedule(project: dict, data: dict, demo_dir: Path) -> list[ScheduleItem]:
    components = {c["id"]: c for c in data.get("components", [])}
    asset_root = (demo_dir / "assets").resolve()
    sources = project.get("items") or []
    if not isinstance(sources, list) or len(sources) > 100:
        raise ExportError("成品的行程项目需要是列表，最多支持 100 项。")
    day = 1
    entries = []
    for item in sources:
        if not isinstance(item, dict):
            raise ExportError("成品的行程项目格式有误。")
        component = components.get(text(item.get("component_id")), {})
        time = text(item.get("time"), 50)
        explicit_day = text(item.get("day"), 6)
        if explicit_day.isdecimal() and 1 <= int(explicit_day) <= 30:
            day = int(explicit_day)
        elif time.startswith("次日"):
            day = max(day, 2)
            time = time.removeprefix("次日").strip(" ：:")
        title = text(item.get("source_text"), 160) or text(component.get("name"), 160) or text(item.get("role"), 60) or "行程项目"
        category = text(item.get("category")) or text(component.get("category"))
        description = text(item.get("description"), 600) or text(component.get("description"), 600)
        image_paths = [component.get("image"), *(component.get("image_candidates") or [])]
        gallery = []
        for image in image_paths:
            if not isinstance(image, str) or not image.startswith("assets/"):
                continue
            path = (demo_dir / image).resolve()
            if path.is_relative_to(asset_root) and path.is_file() and path not in gallery:
                gallery.append(path)
            if len(gallery) == 6:
                break
        entries.append(ScheduleItem(day, time or "待确认", title, CATEGORIES.get(category, "行程项目"), description if description != title else "", gallery))
    return entries


def color_cell(cell, color: str) -> None:
    fill = OxmlElement("w:shd")
    fill.set(qn("w:fill"), color)
    cell._tc.get_or_add_tcPr().append(fill)


def keep_row(row, *, header: bool = False) -> None:
    properties = row._tr.get_or_add_trPr()
    properties.append(OxmlElement("w:cantSplit"))
    if header:
        properties.append(OxmlElement("w:tblHeader"))


def write(paragraph, value: str, *, size: float = 10.5, color: str = INK, bold: bool = False,
          center: bool = False, before: float = 0, after: float = 0, together: bool = False):
    fit = paragraph.paragraph_format
    fit.space_before = Pt(before)
    fit.space_after = Pt(after)
    fit.line_spacing = 1.22
    fit.keep_with_next = together
    if center:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run(value)
    run.font.name = FONT
    run.font.size = Pt(size)
    run.font.color.rgb = RGBColor.from_string(color)
    run.bold = bold
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), FONT)
    return paragraph


def table(document, widths: list[int], *, grid: bool = False):
    result = document.add_table(rows=0, cols=len(widths))
    result.autofit = False
    result.alignment = WD_TABLE_ALIGNMENT.CENTER
    for column, width in zip(result.columns, widths, strict=True):
        column.width = Mm(width)
    if grid:
        borders = OxmlElement("w:tblBorders")
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
            border = OxmlElement(f"w:{edge}")
            border.set(qn("w:val"), "single")
            border.set(qn("w:sz"), "4")
            border.set(qn("w:color"), GRID)
            borders.append(border)
        result._tbl.tblPr.append(borders)
    return result


def values_row(target, values: list[str], *, blue: bool = False, header: bool = False) -> None:
    row = target.add_row()
    keep_row(row, header=header)
    for index, (cell, value) in enumerate(zip(row.cells, values, strict=True)):
        if blue:
            color_cell(cell, BLUE)
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        write(cell.paragraphs[0], value, size=9, color="FFFFFF" if blue else INK, bold=blue or index == 0,
              center=blue or index > 1, before=3, after=3, together=header)


def banner(document, title: str, *, size: int = 13) -> None:
    one = table(document, [188])
    row = one.add_row()
    keep_row(row)
    cell = row.cells[0]
    color_cell(cell, BLUE)
    write(cell.paragraphs[0], title, size=size, color="FFFFFF", bold=True, center=True, before=5, after=5, together=True)


def add_quote(document, project: dict, destination: str, entries: list[ScheduleItem]) -> None:
    banner(document, f"团建定制报价表（{destination}）" if destination else "团建定制报价表", size=15)
    quote = table(document, [27, 101, 19, 18, 23], grid=True)
    for label, value in (("出行单位", project.get("organization")), ("出行日期", project.get("travel_date")), ("出行人数", project.get("participants"))):
        row = quote.add_row()
        keep_row(row)
        write(row.cells[0].paragraphs[0], label, bold=True, size=9, before=3, after=3)
        cell = row.cells[1].merge(row.cells[-1])
        write(cell.paragraphs[0], text(value, 85) if value and value != "团队项目" else "待确认", size=9, before=3, after=3)
    values_row(quote, ["项目", "内容", "单价", "数量", "总价"], blue=True)
    for item in entries:
        values_row(quote, [item.category, item.title, "—", "—", "—"])
    if not entries:
        values_row(quote, ["待补充", "行程及报价待确认", "—", "—", "—"])
    values_row(quote, ["总价", "", "", "", "待确认"], blue=True)
    values_row(quote, ["人均", "", "", "", "待确认"], blue=True)
    write(document.add_paragraph(), "单价、数量和金额待确认", size=9, color="525C68", before=5, after=13)


def image_tile(path: Path, *, panorama: bool) -> BytesIO | None:
    try:
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
            size = (1240, 540) if panorama else (660, 385)
            image.thumbnail(size, Image.Resampling.LANCZOS)
            output = BytesIO()
            image.save(output, format="JPEG", quality=85, optimize=True)
            output.seek(0)
            return output
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def add_gallery(document, paths: list[Path]) -> None:
    wide = len(paths) == 1
    images = [tile for path in paths if (tile := image_tile(path, panorama=wide)) is not None]
    if not images:
        return
    columns = 1 if wide else 3
    gallery = table(document, [188] if wide else [63, 62, 63], grid=True)
    cell_margins = OxmlElement("w:tblCellMar")
    for edge in ("left", "right"):
        margin = OxmlElement(f"w:{edge}")
        margin.set(qn("w:w"), str(Mm(3).twips))
        margin.set(qn("w:type"), "dxa")
        cell_margins.append(margin)
    gallery._tbl.tblPr.insert_element_before(cell_margins, "w:tblLook")
    for start in range(0, len(images), columns):
        row = gallery.add_row()
        keep_row(row)
        for cell, image in zip(row.cells, images[start:start + columns]):
            paragraph = cell.paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.space_before = Pt(3)
            paragraph.paragraph_format.space_after = Pt(3)
            with Image.open(image) as tile:
                # Use the narrowest column's inner width to keep the same inset on both sides.
                width = min(176 if wide else 56, (63 if wide else 36) * tile.width / tile.height)
            image.seek(0)
            paragraph.add_run().add_picture(image, width=Mm(width))


def add_itinerary(document, entries: list[ScheduleItem]) -> None:
    banner(document, "团建行程单")
    if not entries:
        write(document.add_paragraph(), "行程项目待补充", before=6)
        return
    multiple_days = len({item.day for item in entries}) > 1
    last_day = None
    for item in entries:
        if multiple_days and item.day != last_day:
            write(document.add_paragraph(), f"第 {item.day} 天", color=BLUE, size=14, bold=True, center=True,
                  before=12, after=4, together=True)
            last_day = item.day
        write(document.add_paragraph(), "", size=3, together=True)
        block = table(document, [26, 162])
        row = block.add_row()
        keep_row(row)
        time_cell, detail = row.cells
        color_cell(time_cell, BLUE)
        color_cell(detail, PALE)
        time_cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        time_label = re.sub(r"(\d{1,2}:\d\d)\s*[-–—]\s*", r"\1–\n", item.time, count=1)
        has_gallery = bool(item.images)
        write(time_cell.paragraphs[0], time_label, color="FFFFFF", size=10, bold=True, center=True,
              before=7, after=7, together=has_gallery)
        write(detail.paragraphs[0], item.title, size=11, bold=True, before=6, after=3, together=has_gallery)
        if item.description:
            write(detail.add_paragraph(), item.description, size=10, after=6, together=has_gallery)
        if has_gallery:
            write(document.add_paragraph(), "", size=3, together=True)
            add_gallery(document, item.images)


def find_soffice() -> str:
    bundled = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/bin/override/soffice"
    candidates = (
        os.environ.get("SOFFICE_PATH"), shutil.which("soffice"), shutil.which("libreoffice"),
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
        str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "LibreOffice/program/soffice.exe"),
        str(bundled),
    )
    for path in candidates:
        if path and Path(path).is_file():
            return path
    raise ExportError("导出 PDF 需要 LibreOffice，请安装或配置 SOFFICE_PATH 后重试。")


def pdf_environment(executable: str, work: Path) -> dict[str, str]:
    env = os.environ.copy()
    # The bundled macOS LibreOffice uses Fontconfig and does not discover system fonts by default.
    if sys.platform == "darwin" and "codex-runtimes" in Path(executable).parts and not env.get("FONTCONFIG_FILE"):
        config = work / "fonts.conf"
        config.write_text(
            '<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n'
            '<fontconfig><dir>/System/Library/Fonts</dir><dir>/System/Library/Fonts/Supplemental</dir>'
            '<dir>/Library/Fonts</dir><cachedir prefix="xdg">fontconfig</cachedir></fontconfig>',
            encoding="utf-8",
        )
        env["FONTCONFIG_FILE"] = str(config)
    return env


def export_project(project: dict, data: dict, demo_dir: Path, file_format: str) -> tuple[str, str, bytes]:
    if file_format not in FORMATS:
        raise ExportError("请选择 PDF 或 Word 格式。")
    title = text(project.get("name"), 100) or "团建行程方案"
    destination = next((text(d.get("name"), 55) for d in data.get("destinations", []) if d.get("id") == project.get("destination_id")), "")
    entries = schedule(project, data, demo_dir)
    document = Document()
    document.core_properties.title = title
    page = document.sections[0]
    page.page_width, page.page_height = Mm(210), Mm(297)
    page.left_margin = page.right_margin = Mm(11)
    page.top_margin, page.bottom_margin = Mm(13), Mm(14)
    write(document.add_paragraph(), title, size=30, bold=True, color=BLUE, center=True, after=16, together=True)
    description = text(project.get("description"), 600)
    if description:
        write(document.add_paragraph(), description, before=2, after=10, together=True)
    add_quote(document, project, destination, entries)
    add_itinerary(document, entries)

    filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", title).strip(" .-") or "团建行程方案"
    if file_format == "docx":
        buffer = BytesIO()
        document.save(buffer)
        return f"{filename}.docx", FORMATS[file_format], buffer.getvalue()
    with TemporaryDirectory(prefix="team-project-export-") as temporary:
        work = Path(temporary).resolve()
        source = work / "itinerary.docx"
        document.save(source)
        executable = find_soffice()
        try:
            subprocess.run(
                [executable, f"-env:UserInstallation={(work / 'profile').as_uri()}", "--headless", "--convert-to", "pdf",
                 "--outdir", str(work), str(source)],
                check=True, timeout=90, capture_output=True, env=pdf_environment(executable, work),
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise ExportError("PDF 转换失败，请检查 LibreOffice 是否可用。") from error
        pdf = source.with_suffix(".pdf")
        if not pdf.is_file():
            raise ExportError("PDF 转换未生成文件，请检查 LibreOffice 是否可用。")
        return f"{filename}.pdf", FORMATS[file_format], pdf.read_bytes()
