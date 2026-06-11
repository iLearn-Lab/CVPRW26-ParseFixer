# -*- coding: utf-8 -*-
from __future__ import annotations

import traceback
from pathlib import Path
from typing import Dict, List, Optional

from tqdm import tqdm

from .aggregator import aggregate_documents
from .asc import AgenticSelectiveCorrector
from .config import ParseFixerConfig
from .io_utils import collect_all_images, image_to_rel_path, load_json, rel_image_to_json_rel, rel_image_to_md_rel, write_json, write_text
from .markdown_utils import postprocess_markdown
from .mineru_backend import MinerUBackboneParser
from .schema import PageParseResult


class ParseFixerPipeline:
    def __init__(self, cfg: ParseFixerConfig):
        self.cfg = cfg
        self.cfg.out_root.mkdir(parents=True, exist_ok=True)
        self.cfg.page_md_root.mkdir(parents=True, exist_ok=True)
        self.cfg.fbp_json_root.mkdir(parents=True, exist_ok=True)
        self.cfg.final_page_md_root.mkdir(parents=True, exist_ok=True)
        self.cfg.log_root.mkdir(parents=True, exist_ok=True)

        self.mineru: Optional[MinerUBackboneParser] = None
        if cfg.run_fbp or cfg.run_asc:
            # ASC can also use MinerU for crop reparse.
            self.mineru = MinerUBackboneParser(cfg)

    def run(self) -> Dict:
        images = collect_all_images(self.cfg.image_root, self.cfg.supported_image_extensions)
        if not images:
            raise RuntimeError(f"No images found under: {self.cfg.image_root}")

        if self.cfg.run_fbp:
            self.run_fbp(images)
        else:
            print("[INFO] Skipping FBP. Existing page_markdown/fbp_json will be used.")

        if self.cfg.run_asc:
            self.run_asc(images)
        else:
            print("[INFO] Skipping ASC. page_markdown will be copied to final_page_markdown.")
            self.copy_initial_to_final(images)

        summary = aggregate_documents(self.cfg)
        write_json(self.cfg.log_root / "run_summary.json", summary)
        return summary

    def run_fbp(self, images: List[Path]) -> None:
        assert self.mineru is not None
        failures = []
        for image_path in tqdm(images, desc="FBP MinerU full-page parsing"):
            rel = image_to_rel_path(image_path, self.cfg.image_root)
            md_path = self.cfg.page_md_root / rel_image_to_md_rel(rel)
            json_path = self.cfg.fbp_json_root / rel_image_to_json_rel(rel)
            if self.cfg.resume and md_path.exists() and json_path.exists():
                continue
            page = self.mineru.parse_image(image_path, rel, self.cfg.image_root)
            write_text(md_path, page.markdown)
            write_json(json_path, page.to_dict())
            if page.status != "ok":
                failures.append(page.to_dict())
        write_json(self.cfg.log_root / "fbp_failures.json", failures)

    def _load_page_result(self, image_path: Path) -> PageParseResult:
        rel = image_to_rel_path(image_path, self.cfg.image_root)
        json_path = self.cfg.fbp_json_root / rel_image_to_json_rel(rel)
        md_path = self.cfg.page_md_root / rel_image_to_md_rel(rel)

        def recover_blocks(markdown: str):
            if self.mineru is None:
                return []
            try:
                recovered = self.mineru.parse_image(image_path, rel, self.cfg.image_root)
                data = recovered.to_dict()
                # Preserve existing or manually edited Markdown, but use the
                # recovered layout blocks/bboxes for element-level ASC.
                if markdown:
                    data["markdown"] = markdown
                write_json(json_path, data)
                if not md_path.exists():
                    write_text(md_path, recovered.markdown)
                return data.get("blocks", []) or []
            except Exception:
                return []

        if json_path.exists():
            data = load_json(json_path)
            # Always reload markdown file so manual edits are reflected.
            md = md_path.read_text(encoding="utf-8") if md_path.exists() else data.get("markdown", "")
            blocks = data.get("blocks", []) or []
            if not blocks:
                blocks = recover_blocks(md)
            return PageParseResult(
                image_path=str(image_path),
                rel_path=str(rel),
                doc_id=rel.parent.name,
                page_name=rel.stem,
                markdown=md,
                blocks=blocks,
                status=data.get("status", "ok"),
                error=data.get("error"),
            )

        if not md_path.exists():
            if self.cfg.strict_missing:
                raise FileNotFoundError(f"Missing FBP md/json for {image_path}")
            blocks = recover_blocks("")
            return PageParseResult(str(image_path), str(rel), rel.parent.name, rel.stem, "", blocks, status="missing")

        md = md_path.read_text(encoding="utf-8")
        blocks = recover_blocks(md)
        return PageParseResult(str(image_path), str(rel), rel.parent.name, rel.stem, md, blocks, status="md_only")

    def run_asc(self, images: List[Path]) -> None:
        corrector = AgenticSelectiveCorrector(self.cfg, mineru=self.mineru)
        decisions = []
        failures = []
        for image_path in tqdm(images, desc="ASC selective correction"):
            rel = image_to_rel_path(image_path, self.cfg.image_root)
            final_md_path = self.cfg.final_page_md_root / rel_image_to_md_rel(rel)
            final_log_path = self.cfg.log_root / "pages" / rel.with_suffix(".json")
            if self.cfg.resume and final_md_path.exists() and final_log_path.exists():
                continue
            try:
                page = self._load_page_result(image_path)
                result = corrector.correct_page_result(page)
                write_json(final_log_path, result.to_dict())
                decisions.append(result.to_dict())
            except Exception as e:
                # Safe fallback: use original page markdown if correction crashes.
                page = self._load_page_result(image_path)
                write_text(final_md_path, postprocess_markdown(page.markdown, remove_non_text=self.cfg.remove_non_text_placeholders))
                err = {
                    "image_path": str(image_path),
                    "rel_path": str(rel),
                    "error_type": type(e).__name__,
                    "error": str(e),
                    "traceback": traceback.format_exc(),
                    "fallback": "initial_markdown",
                }
                failures.append(err)
                write_json(final_log_path, err)
        write_json(self.cfg.log_root / "asc_decisions.json", decisions)
        write_json(self.cfg.log_root / "asc_failures.json", failures)

    def copy_initial_to_final(self, images: List[Path]) -> None:
        for image_path in tqdm(images, desc="Copy initial page md to final page md"):
            rel = image_to_rel_path(image_path, self.cfg.image_root)
            src = self.cfg.page_md_root / rel_image_to_md_rel(rel)
            dst = self.cfg.final_page_md_root / rel_image_to_md_rel(rel)
            if src.exists():
                write_text(dst, postprocess_markdown(src.read_text(encoding="utf-8"), remove_non_text=self.cfg.remove_non_text_placeholders))
            else:
                if self.cfg.strict_missing:
                    raise FileNotFoundError(f"Missing page md: {src}")
                write_text(dst, "")
