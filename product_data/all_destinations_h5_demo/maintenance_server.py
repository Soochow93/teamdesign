#!/usr/bin/env python3
"""Serve the maintenance H5 and manage products and generated components."""

from __future__ import annotations

import argparse
from email import policy
from email.parser import BytesParser
import json
import secrets
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, quote, unquote, urlsplit

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PRODUCT_DATA_DIR = PROJECT_ROOT / "product_data"
DEMO_DIR = Path(__file__).resolve().parent
PRODUCT_LIBRARY_DIR = PROJECT_ROOT / "productlibrary"
SOURCE_TEXT_DIR = PRODUCT_DATA_DIR / "source_text"
COMPONENTS_DIR = PRODUCT_DATA_DIR / "components"
PDF_PREVIEW_DIR = DEMO_DIR / "assets" / "pdf"
GENERATOR = PRODUCT_DATA_DIR / "generate_components.py"
MAX_JSON_BYTES = 32 * 1024
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_COVER_BYTES = 20 * 1024 * 1024
MAX_COMPONENT_IMAGES = 6
COMPONENT_EDIT_LOCK = Lock()
SUPPORTED_COVER_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
SUPPORTED_DOCUMENT_SUFFIXES = {".pdf", ".doc", ".docx"}
COMPONENT_CATEGORY_LABELS = {
    "scenic_experience": "景区",
    "ticket": "门票",
    "camp": "营地",
    "bbq_camp": "营地 / 烧烤",
    "team_building_activity": "团建活动",
    "activity": "活动",
    "lodging": "住宿",
    "meal": "餐饮",
    "transport": "交通",
    "guide": "导游",
    "insurance": "保险",
    "wellness": "温泉",
}

sys.path.insert(0, str(PRODUCT_DATA_DIR))
from product_registry import (  # noqa: E402
    DEFAULT_IMAGE,
    load_embedded_page_data,
    load_products,
    make_product,
    normalize_pdf_name,
    product_map,
    remove_product_metadata,
    save_products,
    create_component_metadata,
    create_project_metadata,
    remove_component_metadata,
    remove_project_metadata,
    sync_component_metadata,
    sync_product_metadata,
    sync_project_metadata,
    validate_product_key,
)


@dataclass
class UploadedFile:
    filename: str
    content: bytes
    field_name: str


class MaintenanceRequestHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DEMO_DIR), **kwargs)

    def end_headers(self) -> None:
        if self.command in {"GET", "HEAD"} and urlsplit(self.path).path in {"/", "/index.html"}:
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/api/products":
            self._send_json({"ok": True, "products": self._public_products()})
            return
        if path == "/api/projects":
            self._send_json({"ok": True, "projects": self._public_projects()})
            return
        if path == "/api/components":
            self._send_json({"ok": True, "components": self._public_components()})
            return
        pdf_prefix = "/api/product-pdf/"
        if path.startswith(pdf_prefix):
            self._handle_product_pdf(unquote(path[len(pdf_prefix) :]))
            return
        super().do_GET()

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if path == "/api/products":
            self._handle_create_product()
            return
        if path == "/api/generate-components":
            self._handle_generate_components()
            return
        if path == "/api/projects":
            self._handle_create_project()
            return
        if path == "/api/project-export":
            self._handle_project_export()
            return
        if path == "/api/components":
            self._handle_create_component()
            return
        self.send_error(404, "Not Found")

    def do_PUT(self) -> None:
        path = urlsplit(self.path).path
        prefix = "/api/products/"
        if path.startswith(prefix):
            self._handle_update_product(unquote(path[len(prefix) :]))
            return
        prefix = "/api/projects/"
        if path.startswith(prefix):
            self._handle_update_project(unquote(path[len(prefix) :]))
            return
        prefix = "/api/components/"
        if path.startswith(prefix):
            self._handle_update_component(unquote(path[len(prefix) :]))
            return
        self.send_error(404, "Not Found")

    def do_DELETE(self) -> None:
        path = urlsplit(self.path).path
        prefix = "/api/products/"
        if path.startswith(prefix):
            self._handle_delete_product(unquote(path[len(prefix) :]))
            return
        prefix = "/api/components/"
        if path.startswith(prefix):
            self._handle_delete_component(unquote(path[len(prefix) :]))
            return
        prefix = "/api/projects/"
        if path.startswith(prefix):
            self._handle_delete_project(unquote(path[len(prefix) :]))
            return
        self.send_error(404, "Not Found")

    def _handle_create_product(self) -> None:
        try:
            fields, upload = self._read_request()
            if upload is None:
                raise ValueError("新增产品时必须上传对应的 PDF 或 Word 文件。")
            key = validate_product_key(fields.get("key", ""))
            products = load_products()
            if key in {product["key"] for product in products}:
                raise ValueError("产品 key 已存在，请换一个。")
            name = fields.get("name", "")
            pdf_name = self._pdf_name_for_upload(upload)
            if pdf_name and any(item.get("pdf") == pdf_name for item in products):
                raise ValueError("该 PDF 文件名已被其他产品使用，请更换文件名。")
            product = make_product(
                key=key,
                name=name,
                description=fields.get("description", ""),
                pdf=pdf_name,
                image=fields.get("image") or DEFAULT_IMAGE,
                region=fields.get("region") or "目的地产品",
            )
            self._persist_uploaded_pdf(product, upload)
            products.append(product)
            save_products(products)
            sync_product_metadata(product)
            self._send_json({"ok": True, "product": product}, status=201)
        except (ValueError, RuntimeError) as error:
            self._send_json({"ok": False, "error": str(error)}, status=400)
        except OSError as error:
            self._send_json({"ok": False, "error": f"保存产品失败：{error}"}, status=500)

    def _handle_update_product(self, current_key: str) -> None:
        try:
            fields, upload = self._read_request()
            products = load_products()
            current = next((product for product in products if product["key"] == current_key), None)
            if current is None:
                raise ValueError("产品不存在。")
            new_key = validate_product_key(fields.get("new_key") or current_key)
            if new_key != current_key and any(product["key"] == new_key for product in products):
                raise ValueError("新的产品 key 已存在，请换一个。")
            if upload:
                pdf_name = current.get("pdf") or normalize_pdf_name(upload.filename)
                self._persist_uploaded_pdf({**current, "pdf": pdf_name}, upload)
            else:
                pdf_name = current.get("pdf")
            updated = make_product(
                key=new_key,
                name=fields.get("name", current["name"]),
                description=fields.get("description", current.get("description", "")),
                pdf=pdf_name,
                destination_id=current.get("destination_id"),
                image=current.get("image") or DEFAULT_IMAGE,
                region=fields.get("region", current.get("region", "目的地产品")),
            )
            products[products.index(current)] = updated
            save_products(products)
            sync_product_metadata(updated)
            self._send_json({"ok": True, "product": updated})
        except (ValueError, RuntimeError) as error:
            self._send_json({"ok": False, "error": str(error)}, status=400)
        except OSError as error:
            self._send_json({"ok": False, "error": f"保存产品失败：{error}"}, status=500)

    def _handle_create_component(self) -> None:
        try:
            fields, uploads = self._read_request_parts()
            name = fields.get("name", "").strip()
            if not name:
                raise ValueError("项目名称不能为空。")
            if len(name) > 120:
                raise ValueError("项目名称不能超过 120 个字符。")
            description = fields.get("description", "").strip()
            if len(description) > 1000:
                raise ValueError("项目描述不能超过 1000 个字符。")
            destination_id = fields.get("destination_id", "").strip()
            category = fields.get("category", "").strip()
            _text, data, _match = load_embedded_page_data()
            destination = next((item for item in data.get("destinations", []) if item.get("id") == destination_id), None)
            if destination is None:
                raise ValueError("请选择所属目的地。")
            if category not in COMPONENT_CATEGORY_LABELS:
                raise ValueError("请选择项目类型。")

            component_id = f"comp_manual_{destination.get('key', destination_id.removeprefix('dest_'))}_{secrets.token_hex(5)}"
            component = {
                "id": component_id,
                "name": name,
                "destination_id": destination_id,
                "destination_ids": [destination_id],
                "category": category,
                "category_label": COMPONENT_CATEGORY_LABELS[category],
                "description": description,
                "source_scope": "manual",
                "source_pdf": "",
                "source_pages": [],
                "status": "active",
                "relation_label": "人工维护",
                "combination": {
                    "randomizable": True,
                    "requires_confirmation": [],
                    "incompatible_with": [],
                    "notes": "",
                },
                "used_in_projects": [],
            }
            with COMPONENT_EDIT_LOCK:
                self._save_component(component, uploads, creating=True)
            self._send_json({"ok": True, "component": self._public_component(component)}, status=201)
        except (ValueError, RuntimeError) as error:
            self._send_json({"ok": False, "error": str(error)}, status=400)
        except OSError as error:
            self._send_json({"ok": False, "error": f"新增项目失败：{error}"}, status=500)

    def _handle_delete_component(self, component_id: str) -> None:
        try:
            with COMPONENT_EDIT_LOCK:
                component = remove_component_metadata(component_id)
                self._remove_component_uploads(component)
            self._send_json({"ok": True, "component": self._public_component(component)})
        except (ValueError, RuntimeError) as error:
            self._send_json({"ok": False, "error": str(error)}, status=400)
        except OSError as error:
            self._send_json({"ok": False, "error": f"删除项目失败：{error}"}, status=500)

    def _handle_update_component(self, component_id: str) -> None:
        try:
            fields, uploads = self._read_request_parts()
            name = fields.get("name", "").strip()
            if not name:
                raise ValueError("项目名称不能为空。")
            if len(name) > 120:
                raise ValueError("项目名称不能超过 120 个字符。")
            with COMPONENT_EDIT_LOCK:
                _text, data, _match = load_embedded_page_data()
                current = next((item for item in data.get("components", []) if item.get("id") == component_id), None)
                if current is None:
                    raise ValueError("项目不存在。")
                description = fields.get("description", current.get("description", "")).strip()
                if len(description) > 1000:
                    raise ValueError("项目描述不能超过 1000 个字符。")
                updated = {**current, "name": name, "description": description}
                self._save_component(updated, uploads)
                if uploads:
                    self._remove_component_uploads(current, retain=updated.get("image_candidates", ()))
            self._send_json({"ok": True, "component": self._public_component(updated)})
        except (ValueError, RuntimeError) as error:
            self._send_json({"ok": False, "error": str(error)}, status=400)
        except OSError as error:
            self._send_json({"ok": False, "error": f"保存项目失败：{error}"}, status=500)

    def _handle_project_export(self) -> None:
        try:
            from project_export import ExportError, export_project
        except ImportError:
            self._send_json({"ok": False, "error": "导出组件缺少依赖，请安装 requirements-export.txt 中的包。"}, status=503)
            return

        try:
            fields, _ = self._read_request()
            project_id = fields.get("project_id", "")
            _, page_data, _ = load_embedded_page_data()
            project = next((item for item in page_data.get("projects", []) if item.get("id") == project_id), None)
            if project is None and project_id.startswith("proj_generated_"):
                snapshot = json.loads(fields.get("project_snapshot") or "null")
                if isinstance(snapshot, dict) and snapshot.get("id") == project_id:
                    project = snapshot
            if project is None:
                self._send_json({"ok": False, "error": "找不到要导出的成品。"}, status=404)
                return
            filename, content_type, content = export_project(project, page_data, DEMO_DIR, fields.get("format", ""))
        except (ValueError, ExportError) as error:
            self._send_json({"ok": False, "error": str(error)}, status=400)
            return
        except OSError:
            self._send_json({"ok": False, "error": "暂时无法生成导出文件，请重试。"}, status=500)
            return

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(filename, safe='')}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def _handle_create_project(self) -> None:
        try:
            fields, upload = self._read_request()
            _text, data, _match = load_embedded_page_data()
            destination_id = fields.get("destination_id", "").strip()
            destination = next((item for item in data.get("destinations", []) if item.get("id") == destination_id), None)
            if destination is None:
                raise ValueError("请选择有效的目的地。")

            name = fields.get("name", "").strip()
            if not name:
                raise ValueError("项目名称不能为空。")
            if len(name) > 120:
                raise ValueError("项目名称不能超过 120 个字符。")
            description = fields.get("description", "").strip()
            if len(description) > 1000:
                raise ValueError("项目描述不能超过 1000 个字符。")

            project_id = f"proj_{destination.get('key', destination_id.removeprefix('dest_'))}_{secrets.token_hex(5)}"
            project = {
                "id": project_id,
                "name": name,
                "destination_id": destination_id,
                "participants": "团队项目",
                "duration_days": 1,
                "items": [],
                "coverage": {},
                "notes": [],
                "coverage_notes": {},
                "description": description,
            }
            if upload:
                project["image"] = self._persist_project_cover(project_id, None, upload)
            create_project_metadata(project)
            self._send_json({"ok": True, "project": {**project, "destination_name": destination.get("name", "")}}, status=201)
        except (ValueError, RuntimeError) as error:
            self._send_json({"ok": False, "error": str(error)}, status=400)
        except OSError as error:
            self._send_json({"ok": False, "error": f"新增项目失败：{error}"}, status=500)

    def _handle_update_project(self, project_id: str) -> None:
        try:
            fields, upload = self._read_request()
            _text, data, _match = load_embedded_page_data()
            projects = data.get("projects", [])
            current = next((project for project in projects if project.get("id") == project_id), None)
            if current is None:
                raise ValueError("项目不存在。")

            name = fields.get("name", "").strip()
            if not name:
                raise ValueError("项目名称不能为空。")
            if len(name) > 120:
                raise ValueError("项目名称不能超过 120 个字符。")
            description = fields.get("description", current.get("description", "")).strip()
            if len(description) > 1000:
                raise ValueError("项目描述不能超过 1000 个字符。")

            updated = dict(current)
            updated["name"] = name
            updated["description"] = description
            if upload:
                updated["image"] = self._persist_project_cover(project_id, current.get("image"), upload)
            sync_project_metadata(updated)
            self._send_json({"ok": True, "project": updated})
        except (ValueError, RuntimeError) as error:
            self._send_json({"ok": False, "error": str(error)}, status=400)
        except OSError as error:
            self._send_json({"ok": False, "error": f"保存项目失败：{error}"}, status=500)

    def _handle_delete_project(self, project_id: str) -> None:
        try:
            project = remove_project_metadata(project_id)
            self._send_json({"ok": True, "project": project})
        except (ValueError, RuntimeError) as error:
            self._send_json({"ok": False, "error": str(error)}, status=400)
        except OSError as error:
            self._send_json({"ok": False, "error": f"删除成品失败：{error}"}, status=500)

    def _handle_delete_product(self, key: str) -> None:
        try:
            products = load_products()
            product = next((item for item in products if item["key"] == key), None)
            if product is None:
                raise ValueError("产品不存在。")
            if len(products) <= 1:
                raise ValueError("至少保留一个产品。")
            remaining_products = [item for item in products if item["key"] != key]
            save_products(remaining_products)
            remove_product_metadata(product)
            self._remove_product_files(product, remaining_products)
            self._remove_product_components(product)
            self._send_json({"ok": True, "deleted": key})
        except (ValueError, RuntimeError) as error:
            self._send_json({"ok": False, "error": str(error)}, status=400)
        except OSError as error:
            self._send_json({"ok": False, "error": f"删除产品失败：{error}"}, status=500)

    def _handle_generate_components(self) -> None:
        try:
            fields, upload = self._read_request()
            product_key = fields.get("product", "")
            product = product_map().get(product_key)
            if product is None:
                raise ValueError("请选择有效的产品。")
            if upload:
                had_pdf = bool(product.get("pdf"))
                self._persist_uploaded_pdf(product, upload)
                if not had_pdf:
                    products = load_products()
                    for item in products:
                        if item["key"] == product_key:
                            item["pdf"] = product["pdf"]
                            product = item
                            break
                    save_products(products)
                    sync_product_metadata(product)
            if not product.get("pdf"):
                raise ValueError("当前产品还没有 PDF，请先上传产品介绍 PDF。")
            command = [sys.executable, str(GENERATOR), "--product", product_key, "--apply"]
            result = subprocess.run(
                command,
                cwd=PROJECT_ROOT,
                capture_output=True,
                text=True,
                timeout=600,
                check=False,
            )
            response = {
                "ok": result.returncode == 0,
                "product": product_key,
                "command": f"python3 product_data/generate_components.py --product {product_key} --apply",
                "stdout": result.stdout,
                "stderr": result.stderr,
            }
            self._send_json(response, status=200 if response["ok"] else 500)
        except (ValueError, RuntimeError) as error:
            self._send_json({"ok": False, "error": str(error)}, status=400)
        except subprocess.TimeoutExpired:
            self._send_json({"ok": False, "error": "生成组件超时，请检查 PDF 或终端日志。"}, status=504)
        except OSError as error:
            self._send_json({"ok": False, "error": f"无法执行生成脚本：{error}"}, status=500)

    def _persist_project_cover(self, project_id: str, current_image: str | None, upload: UploadedFile) -> str:
        suffix = Path(upload.filename).suffix.lower()
        if suffix not in SUPPORTED_COVER_SUFFIXES:
            raise ValueError("项目封面必须是 JPG、PNG 或 WebP 图片。")
        if len(upload.content) > MAX_COVER_BYTES:
            raise ValueError("项目封面不能超过 20 MB。")
        if not self._has_image_signature(suffix, upload.content):
            raise ValueError("上传的项目封面图片格式无效。")

        relative_path = f"assets/project-covers/{project_id}{suffix}"
        destination = DEMO_DIR / relative_path
        self._write_bytes(destination, upload.content)
        if current_image and current_image.startswith("assets/project-covers/") and current_image != relative_path:
            (DEMO_DIR / current_image).unlink(missing_ok=True)
        return relative_path

    @staticmethod
    def _has_image_signature(suffix: str, content: bytes) -> bool:
        if suffix in {".jpg", ".jpeg"}:
            return content.startswith(b"\xff\xd8\xff")
        if suffix == ".png":
            return content.startswith(b"\x89PNG\r\n\x1a\n")
        return suffix == ".webp" and content.startswith(b"RIFF") and content[8:12] == b"WEBP"

    def _read_request(self) -> tuple[dict[str, str], UploadedFile | None]:
        fields, uploads = self._read_request_parts()
        return fields, uploads[-1] if uploads else None

    def _read_request_parts(self) -> tuple[dict[str, str], list[UploadedFile]]:
        content_type = self.headers.get("Content-Type", "")
        content_length = int(self.headers.get("Content-Length", "0"))
        limit = MAX_UPLOAD_BYTES if content_type.startswith("multipart/form-data") else MAX_JSON_BYTES
        if not 0 <= content_length <= limit:
            raise ValueError("请求内容过大。")

        body = self.rfile.read(content_length)
        if content_type.startswith("multipart/form-data"):
            message = BytesParser(policy=policy.default).parsebytes(
                b"Content-Type: " + content_type.encode("utf-8") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body
            )
            fields: dict[str, str] = {}
            uploads = []
            for part in message.iter_parts():
                name = part.get_param("name", header="content-disposition")
                if not name:
                    continue
                filename = part.get_filename()
                content = part.get_payload(decode=True) or b""
                if filename:
                    uploads.append(UploadedFile(Path(filename).name, content, name))
                else:
                    fields[name] = content.decode(part.get_content_charset() or "utf-8")
            return fields, uploads

        if content_type.startswith("application/json"):
            payload = json.loads(body.decode("utf-8")) if body else {}
            if not isinstance(payload, dict):
                raise ValueError("请求内容必须是对象。")
            return {key: str(value) for key, value in payload.items()}, []
        values = parse_qs(body.decode("utf-8"), keep_blank_values=True)
        return {key: value[-1] for key, value in values.items()}, []

    def _persist_uploaded_pdf(self, product: dict, upload: UploadedFile | None) -> None:
        if upload is None:
            return
        pdf_name = product.get("pdf") or self._pdf_name_for_upload(upload)
        suffix = Path(upload.filename).suffix.lower()
        if suffix == ".pdf":
            if not upload.content.startswith(b"%PDF"):
                raise ValueError("上传文件必须是有效的 PDF。")
            pdf_content = upload.content
        else:
            pdf_content = self._convert_word_to_pdf(upload)
        product["pdf"] = pdf_name
        PRODUCT_LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
        self._write_bytes(PRODUCT_LIBRARY_DIR / pdf_name, pdf_content)
        self._write_bytes(DEMO_DIR / pdf_name, pdf_content)
        self._write_bytes(SOURCE_TEXT_DIR / pdf_name, pdf_content)

    @staticmethod
    def _pdf_name_for_upload(upload: UploadedFile) -> str:
        suffix = Path(upload.filename).suffix.lower()
        if suffix not in SUPPORTED_DOCUMENT_SUFFIXES:
            raise ValueError("上传文件必须是 PDF 或 Word 文件。")
        if suffix == ".pdf":
            return normalize_pdf_name(upload.filename)
        return normalize_pdf_name(f"{Path(upload.filename).stem}.pdf")

    @staticmethod
    def _convert_word_to_pdf(upload: UploadedFile) -> bytes:
        soffice = shutil.which("soffice")
        if not soffice:
            raise RuntimeError("当前环境未找到 Word 转 PDF 工具，暂时无法处理 Word 文件。")
        with tempfile.TemporaryDirectory(prefix="product-document-") as temp_dir:
            source_path = Path(temp_dir) / Path(upload.filename).name
            source_path.write_bytes(upload.content)
            result = subprocess.run(
                [soffice, "--headless", "--convert-to", "pdf", "--outdir", temp_dir, str(source_path)],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            converted_path = source_path.with_suffix(".pdf")
            if result.returncode != 0 or not converted_path.exists():
                detail = result.stderr.strip() or result.stdout.strip()
                raise RuntimeError(f"Word 转 PDF 失败{f'：{detail}' if detail else '。'}")
            pdf_content = converted_path.read_bytes()
        if not pdf_content.startswith(b"%PDF"):
            raise RuntimeError("Word 转换后未生成有效的 PDF。")
        return pdf_content

    @staticmethod
    def _write_bytes(path: Path, content: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.upload")
        try:
            temporary.write_bytes(content)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    def _remove_product_files(self, product: dict, remaining_products: list[dict]) -> None:
        preview_dir = PDF_PREVIEW_DIR / product["key"]
        if preview_dir.exists():
            shutil.rmtree(preview_dir)

    def _remove_product_components(self, product: dict) -> None:
        destination_id = product["destination_id"]
        if not COMPONENTS_DIR.exists():
            return
        for component_file in COMPONENTS_DIR.rglob("*.json"):
            try:
                component = json.loads(component_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            destination_ids = component.get("destination_ids")
            if destination_ids is None:
                destination_ids = [component.get("destination_id")]
            if destination_id in destination_ids:
                component_file.unlink()

    def _save_component(self, component: dict, uploads: list[UploadedFile], *, creating: bool = False) -> None:
        previous_gallery = component.get("image_candidates") or []
        if uploads:
            self._set_component_images(component, uploads)
            new_images = dict(component)
            if len(uploads) == 1 and uploads[0].field_name == "cover" and previous_gallery:
                component["image_candidates"] = previous_gallery
        try:
            save = create_component_metadata if creating else sync_component_metadata
            save(component)
        except (OSError, RuntimeError, ValueError):
            if uploads:
                self._remove_component_uploads(new_images)
            raise

    def _set_component_images(self, component: dict, uploads: list[UploadedFile]) -> None:
        if len(uploads) > MAX_COMPONENT_IMAGES:
            raise ValueError(f"项目组件最多上传 {MAX_COMPONENT_IMAGES} 张图片。")

        suffixes = []
        for upload in uploads:
            suffix = Path(upload.filename).suffix.lower()
            if suffix not in SUPPORTED_COVER_SUFFIXES:
                raise ValueError("项目图片必须是 JPG、JPEG、PNG 或 WebP 文件。")
            if not self._has_image_signature(suffix, upload.content):
                raise ValueError(f"图片格式无效：{upload.filename}")
            suffixes.append(suffix)

        cover_dir = DEMO_DIR / "assets" / "components" / "covers"
        version = secrets.token_hex(8)
        paths = [cover_dir / f"{component['id']}-{version}-{number}{suffix}"
                 for number, suffix in enumerate(suffixes, 1)]
        try:
            for path, upload in zip(paths, uploads, strict=True):
                self._write_bytes(path, upload.content)
        except OSError:
            self._remove_component_uploads({"id": component["id"], "image_candidates": [
                path.relative_to(DEMO_DIR).as_posix() for path in paths
            ]})
            raise

        image_paths = [path.relative_to(DEMO_DIR).as_posix() for path in paths]
        component.update(image=image_paths[0], image_candidates=image_paths)

    def _remove_component_uploads(self, component: dict, *, retain=()) -> None:
        relative_dir = Path("assets/components/covers")
        paths = {component.get("image"), *(component.get("image_candidates") or [])}
        for name in paths.difference(retain):
            if not isinstance(name, str):
                continue
            path = Path(name)
            if path.parent != relative_dir or not path.name.startswith(f"{component['id']}-"):
                continue
            try:
                (DEMO_DIR / path).unlink(missing_ok=True)
            except OSError as error:
                self.log_error("无法移除旧组件图片 %s：%s", name, error)

    @staticmethod
    def _public_component(component: dict) -> dict:
        return dict(component)

    def _public_components(self) -> list[dict]:
        _text, data, _match = load_embedded_page_data()
        destinations = {item.get("id"): item for item in data.get("destinations", [])}
        result = []
        for component in data.get("components", []):
            item = dict(component)
            destination_id = item.get("destination_id") or next(iter(item.get("destination_ids", [])), "")
            destination = destinations.get(destination_id, {})
            item["destination_name"] = destination.get("name", "")
            result.append(item)
        return result

    def _public_projects(self) -> list[dict]:
        _text, data, _match = load_embedded_page_data()
        destinations = {item.get("id"): item for item in data.get("destinations", [])}
        result = []
        for project in data.get("projects", []):
            item = dict(project)
            destination = destinations.get(project.get("destination_id"), {})
            item["destination_name"] = destination.get("name", "")
            result.append(item)
        return result

    def _public_products(self) -> list[dict]:
        result = []
        for product in load_products():
            item = dict(product)
            item["has_pdf"] = bool(product.get("pdf") and (PRODUCT_LIBRARY_DIR / product["pdf"]).exists())
            item["pdf_url"] = product.get("pdf")
            result.append(item)
        return result

    def _handle_product_pdf(self, pdf_name: str) -> None:
        if not pdf_name or Path(pdf_name).name != pdf_name:
            self.send_error(404, "PDF 不存在")
            return
        if not any(product.get("pdf") == pdf_name for product in load_products()):
            self.send_error(404, "PDF 不存在")
            return
        pdf_path = (PRODUCT_LIBRARY_DIR / pdf_name).resolve()
        try:
            pdf_path.relative_to(PRODUCT_LIBRARY_DIR.resolve())
        except ValueError:
            self.send_error(404, "PDF 不存在")
            return
        if not pdf_path.is_file():
            self.send_error(404, "PDF 不存在")
            return
        content = pdf_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Length", str(len(content)))
        self.send_header(
            "Content-Disposition",
            f"inline; filename*=UTF-8''{quote(pdf_name)}",
        )
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def _send_json(self, payload: dict, *, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:
        print(f"[{self.log_date_time_string()}] {format % args}")


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def main() -> int:
    parser = argparse.ArgumentParser(description="启动维护 H5 和产品维护接口")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=18007)
    args = parser.parse_args()

    server = ReusableThreadingHTTPServer((args.host, args.port), MaintenanceRequestHandler)
    print(f"维护 H5 已启动：http://127.0.0.1:{args.port}/index.html#maintenance")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n维护 H5 已停止。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
