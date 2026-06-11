# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
from collections.abc import Mapping
from typing import Any, Dict, List, Optional


def make_json_safe(obj: Any) -> Any:
    """
    Convert MinerU custom structs / dataclasses / dict-like objects
    into plain JSON-serializable Python objects.

    This avoids dataclasses.asdict() reconstructing MinerU ContentBlock
    or ContentList and causing ContentBlock.__init__(...) errors.
    """
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj

    if isinstance(obj, Path):
        return str(obj)

    # Dataclass instance: manually expand fields, do not use asdict().
    if is_dataclass(obj) and not isinstance(obj, type):
        return {
            f.name: make_json_safe(getattr(obj, f.name))
            for f in fields(obj)
        }

    # dict / dict subclass / MinerU ContentBlock-like mapping
    if isinstance(obj, Mapping):
        return {
            str(make_json_safe(k)): make_json_safe(v)
            for k, v in obj.items()
        }

    # list / tuple / ContentList-like sequence
    if isinstance(obj, (list, tuple, set)):
        return [make_json_safe(x) for x in obj]

    # Pydantic-like object
    if hasattr(obj, "model_dump"):
        try:
            return make_json_safe(obj.model_dump())
        except Exception:
            pass

    # Generic object with attributes
    if hasattr(obj, "__dict__"):
        try:
            d = {
                k: v
                for k, v in vars(obj).items()
                if not k.startswith("_")
            }
            if d:
                return make_json_safe(d)
        except Exception:
            pass

    # Last fallback: avoid crashing JSON writing.
    return str(obj)


@dataclass
class PageParseResult:
    image_path: str
    rel_path: str
    doc_id: str
    page_name: str
    markdown: str
    blocks: List[Dict[str, Any]]
    status: str = "ok"
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return make_json_safe(self)


@dataclass
class RepairDecision:
    level: str
    accepted: bool
    reason: str
    block_index: Optional[int] = None
    provider: Optional[str] = None
    before_chars: int = 0
    after_chars: int = 0
    crop_path: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return make_json_safe(self)


@dataclass
class PageFinalResult:
    image_path: str
    rel_path: str
    doc_id: str
    page_name: str
    initial_md_path: str
    final_md_path: str
    page_triggered: bool
    decisions: List[RepairDecision]
    initial_chars: int
    final_chars: int
    status: str = "ok"

    def to_dict(self) -> Dict[str, Any]:
        return make_json_safe(self)