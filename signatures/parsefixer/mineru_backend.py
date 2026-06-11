# -*- coding: utf-8 -*-
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image

from .block_utils import get_block_content, get_block_type
from .config import ParseFixerConfig
from .markdown_utils import blocks_to_markdown
from .schema import PageParseResult


class MinerUBackboneParser:
    """Wrapper around MinerU2.5 Pro.

    It exposes both full-page parsing and crop-level re-parsing. The code follows
    the common MinerUClient.batch_two_step_extract API. If your local MinerU SDK
    has a different method name, only this wrapper should be modified.
    """

    def __init__(self, cfg: ParseFixerConfig):
        self.cfg = cfg
        try:
            from mineru_vl_utils import MinerUClient  # type: ignore
        except Exception as e:
            raise RuntimeError(
                "mineru_vl_utils is required. Please install/configure MinerU2.5 Pro first."
            ) from e
        self.client = MinerUClient(
            backend=cfg.mineru_backend,
            model_path=cfg.mineru_model_path,
            handle_equation_block=cfg.handle_equation_block,
        )

    def _parse_pil_batch(self, images: List[Image.Image]) -> List[List[Dict[str, Any]]]:
        return self.client.batch_two_step_extract(images)

    def parse_image(self, image_path: Path, rel_path: Path, image_root: Path) -> PageParseResult:
        doc_id = Path(rel_path).parent.name
        page_name = Path(rel_path).stem
        try:
            image = Image.open(image_path).convert("RGB")
            blocks = self._parse_pil_batch([image])[0]
            md = blocks_to_markdown(blocks)
            return PageParseResult(
                image_path=str(image_path),
                rel_path=str(rel_path),
                doc_id=doc_id,
                page_name=page_name,
                markdown=md,
                blocks=blocks,
                status="ok",
            )
        except Exception as e:
            return PageParseResult(
                image_path=str(image_path),
                rel_path=str(rel_path),
                doc_id=doc_id,
                page_name=page_name,
                markdown="",
                blocks=[],
                status="failed",
                error=f"{type(e).__name__}: {e}",
            )

    def parse_crop_to_blocks(self, crop_path: Path) -> List[Dict[str, Any]]:
        image = Image.open(crop_path).convert("RGB")
        return self._parse_pil_batch([image])[0]

    def parse_crop_to_markdown(self, crop_path: Path) -> str:
        blocks = self.parse_crop_to_blocks(crop_path)
        return blocks_to_markdown(blocks)

    def parse_crop_extract_table(self, crop_path: Path) -> str:
        md = self.parse_crop_to_markdown(crop_path)
        # Prefer exact HTML table if json2md produced one.
        import re
        m = re.search(r"<table[\s\S]*?</table>", md, flags=re.I)
        return m.group(0).strip() if m else md.strip()

    def parse_crop_extract_formula_body(self, crop_path: Path) -> str:
        from .markdown_utils import strip_outer_formula_wrappers
        md = self.parse_crop_to_markdown(crop_path).strip()
        return strip_outer_formula_wrappers(md)
