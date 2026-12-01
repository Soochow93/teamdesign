"""Shared product registry and static H5 metadata synchronization helpers."""

from __future__ import annotations

import json
import re
from pathlib import Path


PRODUCT_DATA_DIR = Path(__file__).resolve().parent
ROOT = PRODUCT_DATA_DIR.parent
DEMO_DIR = PRODUCT_DATA_DIR / "all_destinations_h5_demo"
DEMO_HTML = DEMO_DIR / "index.html"
REGISTRY_PATH = PRODUCT_DATA_DIR / "product_registry.json"
DESTINATIONS_DIR = PRODUCT_DATA_DIR / "destinations"
PROJECTS_DIR = PRODUCT_DATA_DIR / "projects"
COMPONENTS_DIR = PRODUCT_DATA_DIR / "components"
RELATIONS_PATH = PRODUCT_DATA_DIR / "relations.json"

DEFAULT_PRODUCTS = [
    {
        "key": "anji",
        "name": "安吉",
        "destination_id": "dest_anji",
        "pdf": "安吉产品介绍.pdf",
        "image": "assets/components/pages/anji/page-01-01.jpg",
        "description": "竹海、草原、峡谷与户外乐园。",
        "region": "浙江省湖州市",
    },
    {
        "key": "qiandaohu",
        "name": "千岛湖",
        "destination_id": "dest_qiandaohu",
        "pdf": "千岛湖产品介绍.pdf",
        "image": "assets/components/pages/qiandaohu/page-01-01.jpg",
        "description": "湖区游船、漂流、营地与水上体验。",
        "region": "浙江省杭州市",
    },
    {
        "key": "tonglu",
        "name": "桐庐",
        "destination_id": "dest_tonglu",
        "pdf": "桐庐产品介绍.pdf",
        "image": "assets/components/pages/tonglu/page-01-01.jpg",
        "description": "山野乐园、漂流、古道与度假住宿。",
        "region": "浙江省杭州市",
    },
    {
        "key": "liyang",
        "name": "溧阳",
        "destination_id": "dest_liyang",
        "pdf": "溧阳产品介绍.pdf",
        "image": "assets/components/pages/liyang/page-01-01.jpg",
        "description": "天目湖、南山竹海、温泉与营地。",
        "region": "江苏省常州市",
    },
    {
        "key": "moganshan",
        "name": "莫干山",
        "destination_id": "dest_moganshan",
        "pdf": "莫干山产品介绍.pdf",
        "image": "assets/components/pages/moganshan/page-01-01.jpg",
        "description": "风景区、户外乐园、古镇与溪谷。",
        "region": "浙江省湖州市",
    },
]

KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
DEFAULT_IMAGE = "assets/hero-camping.jpg"


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _load_registry_document() -> dict:
    if not REGISTRY_PATH.exists():
        document = {"schema_version": "1.0", "products": DEFAULT_PRODUCTS}
        _write_json(REGISTRY_PATH, document)
        return document
    try:
        document = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise RuntimeError(f"产品登记表格式错误：{REGISTRY_PATH}") from error
    if not isinstance(document, dict) or not isinstance(document.get("products"), list):
        raise RuntimeError(f"产品登记表缺少 products 列表：{REGISTRY_PATH}")
    return document


def load_products() -> list[dict]:
    products = _load_registry_document()["products"]
    return [dict(product) for product in products]


def product_map() -> dict[str, dict]:
    return {product["key"]: product for product in load_products()}


def save_products(products: list[dict]) -> None:
    keys = [product["key"] for product in products]
    if len(keys) != len(set(keys)):
        raise ValueError("产品 key 不能重复。")
    _write_json(REGISTRY_PATH, {"schema_version": "1.0", "products": products})


def validate_product_key(value: str) -> str:
    key = value.strip().lower()
    if not KEY_PATTERN.fullmatch(key):
        raise ValueError("产品 key 只能使用小写字母、数字和下划线，且以字母开头。")
    return key


def normalize_pdf_name(value: str) -> str:
    name = Path(value.strip()).name
    if not name or name in {".", ".."} or not name.lower().endswith(".pdf"):
        raise ValueError("产品 PDF 必须是 .pdf 文件。")
    if len(name) > 180:
        raise ValueError("产品 PDF 文件名过长。")
    return name


def make_product(*, key: str, name: str, description: str, pdf: str | None = None, destination_id: str | None = None, image: str | None = None, region: str | None = None) -> dict:
    key = validate_product_key(key)
    name = name.strip()
    if not name:
        raise ValueError("产品名称不能为空。")
    if len(name) > 80:
        raise ValueError("产品名称不能超过 80 个字符。")
    description = description.strip()
    if len(description) > 300:
        raise ValueError("产品描述不能超过 300 个字符。")
    return {
        "key": key,
        "name": name,
        "destination_id": destination_id or f"dest_{key}",
        "pdf": normalize_pdf_name(pdf) if pdf else None,
        "image": image or DEFAULT_IMAGE,
        "description": description,
        "region": (region or "目的地产品").strip(),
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


def destination_record(product: dict, existing: dict | None = None) -> dict:
    record = dict(existing or {})
    record.update(
        {
            "id": product["destination_id"],
            "key": product["key"],
            "name": product["name"],
            "region": product.get("region") or "目的地产品",
            "description": product.get("description") or "",
            "pdf": product.get("pdf"),
            "source_pdf": f"productlibrary/{product['pdf']}" if product.get("pdf") else None,
            "image": product.get("image") or DEFAULT_IMAGE,
        }
    )
    record.setdefault("seasonality", {})
    record.setdefault("notes", [])
    record.setdefault("component_ids", [])
    record.setdefault("project_ids", [])
    record.setdefault("image_candidates", [record["image"]])
    if record["image"] not in record["image_candidates"]:
        record["image_candidates"] = [record["image"], *record["image_candidates"]]
    if not product.get("pdf"):
        record.pop("pages", None)
    return record


def destination_component_count(data: dict, destination_id: str) -> int:
    return sum(
        1
        for component in data.get("components", [])
        if destination_id in component.get("destination_ids", [])
        or component.get("destination_id") == destination_id
        or "shared" in component.get("destination_ids", [])
    )


def refresh_destination_counts(data: dict) -> None:
    for destination in data.get("destinations", []):
        destination["count"] = destination_component_count(data, destination["id"])


def refresh_destination_project_counts(data: dict) -> None:
    project_counts: dict[str, int] = {}
    for project in data.get("projects", []):
        destination_id = project.get("destination_id")
        if destination_id:
            project_counts[destination_id] = project_counts.get(destination_id, 0) + 1
    for destination in data.get("destinations", []):
        destination["projects"] = project_counts.get(destination.get("id"), 0)


def sync_product_metadata(product: dict) -> None:
    text, data, match = load_embedded_page_data()
    destinations = data.setdefault("destinations", [])
    existing = next((item for item in destinations if item.get("id") == product["destination_id"]), None)
    record = destination_record(product, existing)
    record["count"] = destination_component_count(data, product["destination_id"])
    if existing is None:
        destinations.append(record)
    else:
        existing.clear()
        existing.update(record)
    refresh_destination_counts(data)
    write_embedded_page_data(text, data, match)

    destination_file = DESTINATIONS_DIR / f"{product['destination_id']}.json"
    existing_file_data = {}
    if destination_file.exists():
        try:
            existing_file_data = json.loads(destination_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing_file_data = {}
    destination_record_data = destination_record(product, existing_file_data)
    destination_record_data["count"] = destination_component_count(data, product["destination_id"])
    _write_json(destination_file, destination_record_data)


def create_project_metadata(project: dict) -> None:
    project_id = str(project.get("id", "")).strip()
    if not project_id:
        raise ValueError("项目 ID 不能为空。")

    text, data, match = load_embedded_page_data()
    projects = data.setdefault("projects", [])
    if any(item.get("id") == project_id for item in projects):
        raise ValueError("项目 ID 已存在。")
    projects.append(dict(project))
    refresh_destination_project_counts(data)
    write_embedded_page_data(text, data, match)
    _write_json(PROJECTS_DIR / f"{project_id}.json", project)


def sync_project_metadata(project: dict) -> None:
    project_id = str(project.get("id", "")).strip()
    if not project_id:
        raise ValueError("项目 ID 不能为空。")

    text, data, match = load_embedded_page_data()
    projects = data.setdefault("projects", [])
    existing = next((item for item in projects if item.get("id") == project_id), None)
    if existing is None:
        raise ValueError("项目不存在。")

    existing.clear()
    existing.update(project)
    write_embedded_page_data(text, data, match)
    _write_json(PROJECTS_DIR / f"{project_id}.json", project)


def remove_project_metadata(project_id: str) -> dict:
    project_id = str(project_id).strip()
    if not project_id:
        raise ValueError("项目 ID 不能为空。")

    text, data, match = load_embedded_page_data()
    projects = data.setdefault("projects", [])
    current = next((item for item in projects if item.get("id") == project_id), None)
    if current is None:
        raise ValueError("成品不存在。")

    data["projects"] = [item for item in projects if item.get("id") != project_id]
    refresh_destination_project_counts(data)
    write_embedded_page_data(text, data, match)

    project_file = PROJECTS_DIR / f"{project_id}.json"
    project_file.unlink(missing_ok=True)
    image = current.get("image", "")
    if image.startswith("assets/project-covers/"):
        cover_path = DEMO_DIR / image
        if cover_path.exists():
            cover_path.unlink()

    relation_path = RELATIONS_PATH
    if relation_path.exists():
        try:
            relations = json.loads(relation_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            relations = {}
        if isinstance(relations, dict):
            relations["nodes"] = [node for node in relations.get("nodes", []) if node.get("id") != project_id]
            relations["edges"] = [
                edge for edge in relations.get("edges", [])
                if all(edge.get(key) != project_id for key in ("source", "target", "from", "to"))
            ]
            _write_json(relation_path, relations)

    for destination in data.get("destinations", []):
        destination_file = DESTINATIONS_DIR / f"{destination.get('id')}.json"
        if destination_file.exists():
            try:
                destination_data = json.loads(destination_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                destination_data = {}
            destination_data["projects"] = destination.get("projects", 0)
            _write_json(destination_file, destination_data)
    return dict(current)


def _component_file(component_id: str) -> Path | None:
    if not COMPONENTS_DIR.exists():
        return None
    for path in COMPONENTS_DIR.rglob("*.json"):
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if value.get("id") == component_id:
            return path
    return None


def _write_component_and_page(path: Path, component: dict, text: str, data: dict, match: re.Match[str]) -> None:
    previous = path.read_bytes() if path.exists() else None
    _write_json(path, component)
    try:
        write_embedded_page_data(text, data, match)
    except OSError:
        if previous is None:
            path.unlink(missing_ok=True)
        else:
            temporary = path.with_suffix(".restore.tmp")
            temporary.write_bytes(previous)
            temporary.replace(path)
        raise


def create_component_metadata(component: dict) -> None:
    component_id = str(component.get("id", "")).strip()
    if not component_id:
        raise ValueError("项目组件 ID 不能为空。")

    text, data, match = load_embedded_page_data()
    components = data.setdefault("components", [])
    if any(item.get("id") == component_id for item in components):
        raise ValueError("项目组件 ID 已存在。")
    components.append(dict(component))
    refresh_destination_counts(data)
    path = COMPONENTS_DIR / "project_only" / f"{component_id}.json"
    _write_component_and_page(path, component, text, data, match)


def sync_component_metadata(component: dict) -> None:
    component_id = str(component.get("id", "")).strip()
    if not component_id:
        raise ValueError("项目组件 ID 不能为空。")

    text, data, match = load_embedded_page_data()
    components = data.setdefault("components", [])
    existing = next((item for item in components if item.get("id") == component_id), None)
    if existing is None:
        raise ValueError("项目组件不存在。")

    existing.clear()
    existing.update(component)
    path = _component_file(component_id) or (COMPONENTS_DIR / "project_only" / f"{component_id}.json")
    _write_component_and_page(path, component, text, data, match)


def remove_component_metadata(component_id: str) -> dict:
    component_id = str(component_id).strip()
    if not component_id:
        raise ValueError("项目组件 ID 不能为空。")

    text, data, match = load_embedded_page_data()
    components = data.setdefault("components", [])
    current = next((item for item in components if item.get("id") == component_id), None)
    if current is None:
        raise ValueError("项目不存在。")

    data["components"] = [item for item in components if item.get("id") != component_id]
    for project in data.get("projects", []):
        items = project.get("items") or []
        project["items"] = [item for item in items if item.get("component_id") != component_id]
        _write_json(PROJECTS_DIR / f"{project.get('id')}.json", project)
    refresh_destination_counts(data)
    write_embedded_page_data(text, data, match)

    relation_path = RELATIONS_PATH
    if relation_path.exists():
        try:
            relations = json.loads(relation_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            relations = {}
        if isinstance(relations, dict):
            relations["nodes"] = [node for node in relations.get("nodes", []) if node.get("id") != component_id]
            relations["edges"] = [
                edge for edge in relations.get("edges", [])
                if all(edge.get(key) != component_id for key in ("source", "target", "from", "to"))
            ]
            _write_json(relation_path, relations)

    path = _component_file(component_id)
    if path and path.exists():
        path.unlink()
    for destination in data.get("destinations", []):
        destination_file = DESTINATIONS_DIR / f"{destination.get('id')}.json"
        if destination_file.exists():
            try:
                destination_data = json.loads(destination_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                destination_data = {}
            destination_data["count"] = destination_component_count(data, destination.get("id"))
            _write_json(destination_file, destination_data)
    return dict(current)


def remove_product_metadata(product: dict) -> None:
    text, data, match = load_embedded_page_data()
    destination_id = product["destination_id"]
    projects = data.get("projects", [])
    project_ids = {
        item.get("id")
        for item in projects
        if item.get("destination_id") == destination_id
    }
    component_ids = {
        item.get("id")
        for item in data.get("components", [])
        if destination_id in item.get("destination_ids", [])
        or item.get("destination_id") == destination_id
    }
    removed_ids = {destination_id, *project_ids, *component_ids}

    data["destinations"] = [
        item for item in data.get("destinations", []) if item.get("id") != destination_id
    ]
    data["projects"] = [
        item for item in projects if item.get("destination_id") != destination_id
    ]
    data["components"] = [
        item for item in data.get("components", []) if item.get("id") not in component_ids
    ]
    refresh_destination_counts(data)
    write_embedded_page_data(text, data, match)

    destination_file = DESTINATIONS_DIR / f"{destination_id}.json"
    destination_file.unlink(missing_ok=True)
    for project_file in PROJECTS_DIR.glob("*.json"):
        try:
            project = json.loads(project_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if project.get("destination_id") == destination_id:
            project_file.unlink(missing_ok=True)

    if RELATIONS_PATH.exists():
        try:
            relations = json.loads(RELATIONS_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise RuntimeError(f"关系数据格式错误：{RELATIONS_PATH}") from error
        relations["nodes"] = [
            node for node in relations.get("nodes", []) if node.get("id") not in removed_ids
        ]
        relations["edges"] = [
            edge
            for edge in relations.get("edges", [])
            if edge.get("from") not in removed_ids and edge.get("to") not in removed_ids
        ]
        _write_json(RELATIONS_PATH, relations)
