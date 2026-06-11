# -*- coding: utf-8 -*-
from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple


def get_page_number(path: Path) -> Optional[int]:
    m = re.search(r"page[_-]?(\d+)", path.stem, flags=re.IGNORECASE)
    return int(m.group(1)) if m else None


def sort_key_by_page(path: Path):
    page_num = get_page_number(path)
    if page_num is None:
        return (1, path.name)
    return (0, page_num, path.name)


def collect_doc_dirs(image_root: Path) -> List[Path]:
    image_root = Path(image_root).resolve()
    if not image_root.exists():
        raise FileNotFoundError(f"image_root does not exist: {image_root}")
    return sorted([p for p in image_root.iterdir() if p.is_dir()], key=lambda p: p.name)


def collect_images_for_doc(doc_img_dir: Path, supported_exts: Iterable[str]) -> List[Path]:
    exts = {x.lower() for x in supported_exts}
    images = [p for p in Path(doc_img_dir).iterdir() if p.is_file() and p.suffix.lower() in exts]
    return sorted(images, key=sort_key_by_page)


def collect_all_images(image_root: Path, supported_exts: Iterable[str]) -> List[Path]:
    image_root = Path(image_root).resolve()
    exts = {x.lower() for x in supported_exts}
    images: List[Path] = []
    for root, _, files in os.walk(image_root):
        for file in files:
            p = Path(root) / file
            if p.suffix.lower() in exts:
                images.append(p.resolve())
    return sorted(images, key=lambda p: (p.parent.name, sort_key_by_page(p)))


def image_to_rel_path(image_path: Path, image_root: Path) -> Path:
    return Path(image_path).resolve().relative_to(Path(image_root).resolve())


def rel_image_to_md_rel(rel_path: Path) -> Path:
    return Path(rel_path).with_suffix(".md")


def rel_image_to_json_rel(rel_path: Path) -> Path:
    return Path(rel_path).with_suffix(".json")


def read_text(path: Path) -> str:
    raw = Path(path).read_bytes()
    for enc in ("utf-8", "utf-8-sig", "gb18030", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", errors="replace")


def write_text(path: Path, text: str, final_newline: bool = True) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "" if text is None else str(text)
    if text and final_newline and not text.endswith("\n"):
        text += "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def write_json(path: Path, obj) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")


def append_jsonl(path: Path, obj) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def load_json(path: Path):
    return json.loads(read_text(path))


def image_to_data_url(image_path: Path) -> str:
    image_path = Path(image_path)
    mime_type, _ = mimetypes.guess_type(str(image_path))
    if mime_type is None:
        ext = image_path.suffix.lower()
        if ext in {".jpg", ".jpeg"}:
            mime_type = "image/jpeg"
        elif ext == ".png":
            mime_type = "image/png"
        elif ext == ".webp":
            mime_type = "image/webp"
        elif ext in {".tif", ".tiff"}:
            mime_type = "image/tiff"
        elif ext == ".bmp":
            mime_type = "image/bmp"
        else:
            mime_type = "application/octet-stream"
    b64 = base64.b64encode(image_path.read_bytes()).decode("utf-8")
    return f"data:{mime_type};base64,{b64}"
