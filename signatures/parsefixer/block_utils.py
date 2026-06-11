# -*- coding: utf-8 -*-
from __future__ import annotations

import copy
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

# MinerU2.5 Pro 2604 observed schema on the user's local run:
#   {"type": str, "bbox": [x1,y1,x2,y2] normalized to [0,1],
#    "angle": int, "content": str, optional "merge_prev": bool}
# We still keep a few aliases for compatibility, but the default path follows
# the observed MinerU schema.
CONTENT_KEYS = ("content", "text", "html", "latex", "markdown")
TYPE_KEYS = ("type", "category", "label", "block_type")
BBOX_KEYS = ("bbox", "box", "position", "poly", "points")

TITLE_TYPES = {"title"}
# Only actual table blocks should enter table repair. Captions/footnotes are
# preserved as text-like blocks; otherwise a caption could be incorrectly sent
# to the cropped table-to-HTML branch.
TABLE_TYPES = {"table", "table_body"}
TABLE_AUX_TYPES = {"table_caption", "table_footnote"}
FORMULA_TYPES = {"formula", "equation", "equation_block", "inline_formula", "interline_equation"}
INLINE_FORMULA_TYPES = {"inline_formula"}
TEXT_TYPES = {"text", "paragraph", "list", "list_item", "reference", "caption", "footnote", "page_footnote"}


def get_block_type(block: Dict[str, Any]) -> str:
    if not isinstance(block, dict):
        return ""
    for key in TYPE_KEYS:
        value = block.get(key)
        if value is not None:
            return str(value).strip().lower()
    return ""


def set_block_type(block: Dict[str, Any], new_type: str) -> None:
    for key in TYPE_KEYS:
        if key in block:
            block[key] = new_type
            return
    block["type"] = new_type


def get_content_key(block: Dict[str, Any]) -> str:
    if not isinstance(block, dict):
        return "content"
    for key in CONTENT_KEYS:
        if key in block:
            return key
    return "content"


def get_block_content(block: Dict[str, Any]) -> str:
    if not isinstance(block, dict):
        return ""
    key = get_content_key(block)
    value = block.get(key, "")
    if value is None:
        return ""
    return str(value)


def set_block_content(block: Dict[str, Any], content: str) -> None:
    key = get_content_key(block)
    block[key] = "" if content is None else str(content)


def sorted_block_indices(blocks: List[Dict[str, Any]]) -> List[int]:
    """Return block indices in MinerU reading order.

    In the observed MinerU2.5 Pro 2604 output, the root page result is already
    a list and there is no explicit order/reading_order field. Therefore, the
    safest behavior is to keep the original list order. Do not sort by bbox or
    by id/index, because those fields may not represent reading order.
    """
    return list(range(len(blocks)))


def extract_bbox(block: Dict[str, Any]) -> Optional[Tuple[float, float, float, float]]:
    """Extract bbox from common MinerU-like structures.

    Supports [x1,y1,x2,y2], [[x,y],...], or dicts with x/y/w/h.
    MinerU2.5 Pro 2604 uses normalized [0,1] coordinates. This function
    deliberately returns float coordinates; crop_utils decides whether to scale
    them by image width/height.
    """
    if not isinstance(block, dict):
        return None

    obj = None
    for key in BBOX_KEYS:
        if key in block:
            obj = block[key]
            break
    if obj is None:
        # Some nested layouts store coordinates under metadata/layout.
        for parent_key in ("layout", "metadata", "meta"):
            parent = block.get(parent_key)
            if isinstance(parent, dict):
                for key in BBOX_KEYS:
                    if key in parent:
                        obj = parent[key]
                        break
            if obj is not None:
                break
    if obj is None:
        return None

    try:
        if isinstance(obj, dict):
            if all(k in obj for k in ("x1", "y1", "x2", "y2")):
                return tuple(float(obj[k]) for k in ("x1", "y1", "x2", "y2"))  # type: ignore
            if all(k in obj for k in ("left", "top", "right", "bottom")):
                return tuple(float(obj[k]) for k in ("left", "top", "right", "bottom"))  # type: ignore
            if all(k in obj for k in ("x", "y", "w", "h")):
                x, y, w, h = [float(obj[k]) for k in ("x", "y", "w", "h")]
                return x, y, x + w, y + h
        if isinstance(obj, (list, tuple)):
            if len(obj) == 4 and all(isinstance(x, (int, float, str)) for x in obj):
                vals = [float(x) for x in obj]
                x1, y1, x2, y2 = vals
                # If the format is x,y,w,h, it is usually indicated by x2 < x1 or y2 < y1 only rarely.
                if x2 <= x1 or y2 <= y1:
                    return None
                return float(x1), float(y1), float(x2), float(y2)
            if len(obj) >= 4 and all(isinstance(p, (list, tuple)) and len(p) >= 2 for p in obj):
                xs = [float(p[0]) for p in obj]
                ys = [float(p[1]) for p in obj]
                return min(xs), min(ys), max(xs), max(ys)
    except Exception:
        return None
    return None


def make_markdown_heading(title_text: str) -> str:
    text = "" if title_text is None else str(title_text).strip()
    if not text:
        return ""
    text = re.sub(r"^\s*#{1,6}\s*", "", text).strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    text = " ".join(lines).strip()
    return f"# {text}" if text else ""


def add_heading_to_title_blocks(result_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not isinstance(result_list, list):
        return result_list
    new_result_list = copy.deepcopy(result_list)
    for block in new_result_list:
        if get_block_type(block) in TITLE_TYPES:
            heading = make_markdown_heading(get_block_content(block))
            if heading:
                set_block_content(block, heading)
    return new_result_list
