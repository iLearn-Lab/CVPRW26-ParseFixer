# -*- coding: utf-8 -*-
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .block_utils import FORMULA_TYPES, INLINE_FORMULA_TYPES, get_block_content, get_block_type, set_block_content, set_block_type, sorted_block_indices
from .config import ParseFixerConfig
from .crop_utils import crop_block_image
from .detectors import detect_formula_trigger, detect_page_level_failure, detect_table_trigger
from .latex_repair import deterministic_latex_repair, valid_latex_body, wrap_formula
from .llm_clients import VisionTextClient, build_client
from .markdown_utils import blocks_to_markdown, postprocess_markdown, strip_outer_formula_wrappers
from .mineru_backend import MinerUBackboneParser
from .prompts import (
    SYSTEM_PROMPT_FORMULA_REPAIR,
    SYSTEM_PROMPT_PAGE_REPAIR,
    SYSTEM_PROMPT_TABLE_REPAIR,
    USER_PROMPT_FORMULA_REPAIR,
    USER_PROMPT_PAGE_REPAIR,
    USER_PROMPT_TABLE_REPAIR,
)
from .schema import PageFinalResult, PageParseResult, RepairDecision
from .validators import verify_formula_candidate, verify_local_page_update, verify_page_candidate, verify_table_candidate
from .io_utils import write_json, write_text


class AgenticSelectiveCorrector:
    def __init__(self, cfg: ParseFixerConfig, mineru: Optional[MinerUBackboneParser] = None):
        self.cfg = cfg
        self.mineru = mineru
        self.page_client = build_client(cfg.page_model_provider, "page", cfg)
        self.table_client = build_client(cfg.table_model_provider, "table", cfg)
        self.formula_client = build_client(cfg.formula_model_provider, "formula", cfg)

    def correct_page_result(self, page: PageParseResult) -> PageFinalResult:
        image_path = Path(page.image_path)
        rel_path = Path(page.rel_path)
        initial_md = postprocess_markdown(page.markdown, remove_non_text=self.cfg.remove_non_text_placeholders)
        initial_md_path = self.cfg.page_md_root / rel_path.with_suffix(".md")
        final_md_path = self.cfg.final_page_md_root / rel_path.with_suffix(".md")
        decisions: List[RepairDecision] = []

        page_trigger = detect_page_level_failure(initial_md, self.cfg)
        if page_trigger.triggered:
            candidate = ""
            provider = self.cfg.page_model_provider
            try:
                # Page-level repair is image-only. Do not put the original
                # MinerU Markdown into the prompt, otherwise the model may copy
                # repeated, garbled, or truncated failure text.
                candidate = self.page_client.generate_from_image(
                    image_path=image_path,
                    system_prompt=SYSTEM_PROMPT_PAGE_REPAIR,
                    user_prompt=USER_PROMPT_PAGE_REPAIR,
                    max_output_tokens=self.cfg.max_output_tokens_page,
                )
                candidate = postprocess_markdown(candidate, remove_non_text=self.cfg.remove_non_text_placeholders)
                ok, reason = verify_page_candidate(initial_md, candidate, self.cfg)
            except Exception as e:
                ok, reason = False, f"page_repair_error:{type(e).__name__}:{e}"

            decisions.append(RepairDecision(
                level="page",
                accepted=ok,
                reason=f"trigger={page_trigger.reason}; verify={reason}",
                provider=provider,
                before_chars=len(initial_md),
                after_chars=len(candidate or ""),
            ))

            if ok:
                final_md = candidate
                write_text(final_md_path, final_md)
                return PageFinalResult(
                    image_path=page.image_path,
                    rel_path=page.rel_path,
                    doc_id=page.doc_id,
                    page_name=page.page_name,
                    initial_md_path=str(initial_md_path),
                    final_md_path=str(final_md_path),
                    page_triggered=True,
                    decisions=decisions,
                    initial_chars=len(initial_md),
                    final_chars=len(final_md),
                )
            # If page-level repair is triggered but rejected or unavailable,
            # do not return immediately. Continue to the safer element-level
            # routing loop so table/formula repairs can still be attempted.

        # Element-level routing loop.
        blocks = copy.deepcopy(page.blocks or [])
        current_md = initial_md

        if not blocks:
            decisions.append(RepairDecision(
                level="keep",
                accepted=False,
                reason="no_layout_blocks_for_element_level_repair; keep_initial_markdown",
                provider="none",
                before_chars=len(initial_md),
                after_chars=len(initial_md),
            ))
            final_md = postprocess_markdown(current_md, remove_non_text=self.cfg.remove_non_text_placeholders)
            write_text(final_md_path, final_md)
            return PageFinalResult(
                image_path=page.image_path,
                rel_path=page.rel_path,
                doc_id=page.doc_id,
                page_name=page.page_name,
                initial_md_path=str(initial_md_path),
                final_md_path=str(final_md_path),
                page_triggered=page_trigger.triggered,
                decisions=decisions,
                initial_chars=len(initial_md),
                final_chars=len(final_md),
            )

        for block_idx in sorted_block_indices(blocks):
            block = blocks[block_idx]
            table_trigger = detect_table_trigger(block, self.cfg)
            formula_trigger = detect_formula_trigger(block, self.cfg)

            if table_trigger.triggered:
                candidate, provider, crop_path, detail = self._repair_table(image_path, rel_path, block_idx, block)
                if candidate:
                    new_blocks = copy.deepcopy(blocks)
                    set_block_type(new_blocks[block_idx], "table")
                    set_block_content(new_blocks[block_idx], candidate)
                    candidate_page_md = blocks_to_markdown(new_blocks)
                    ok_table, reason_table = verify_table_candidate(candidate)
                    ok_page, reason_page = verify_local_page_update(current_md, candidate_page_md, self.cfg)
                    ok = ok_table and ok_page
                    reason = f"trigger={table_trigger.reason}; table={reason_table}; page={reason_page}; {detail}"
                    if ok:
                        blocks = new_blocks
                        current_md = candidate_page_md
                    decisions.append(RepairDecision(
                        level="table",
                        block_index=block_idx,
                        accepted=ok,
                        reason=reason,
                        provider=provider,
                        before_chars=len(get_block_content(block)),
                        after_chars=len(candidate),
                        crop_path=str(crop_path) if crop_path else None,
                    ))
                else:
                    decisions.append(RepairDecision(
                        level="table",
                        block_index=block_idx,
                        accepted=False,
                        reason=f"trigger={table_trigger.reason}; no_candidate; {detail}",
                        provider=provider,
                        before_chars=len(get_block_content(block)),
                        after_chars=0,
                        crop_path=str(crop_path) if crop_path else None,
                    ))
                # Table branch has priority when both triggers fire.
                continue

            if formula_trigger.triggered:
                candidate, provider, crop_path, detail = self._repair_formula(image_path, rel_path, block_idx, block)
                if candidate:
                    new_blocks = copy.deepcopy(blocks)
                    if get_block_type(new_blocks[block_idx]) not in FORMULA_TYPES:
                        set_block_type(new_blocks[block_idx], "equation_block")
                    set_block_content(new_blocks[block_idx], candidate)
                    candidate_page_md = blocks_to_markdown(new_blocks)
                    ok_formula, reason_formula = verify_formula_candidate(candidate)
                    ok_page, reason_page = verify_local_page_update(current_md, candidate_page_md, self.cfg)
                    ok = ok_formula and ok_page
                    reason = f"trigger={formula_trigger.reason}; formula={reason_formula}; page={reason_page}; {detail}"
                    if ok:
                        blocks = new_blocks
                        current_md = candidate_page_md
                    decisions.append(RepairDecision(
                        level="formula",
                        block_index=block_idx,
                        accepted=ok,
                        reason=reason,
                        provider=provider,
                        before_chars=len(get_block_content(block)),
                        after_chars=len(candidate),
                        crop_path=str(crop_path) if crop_path else None,
                    ))
                else:
                    decisions.append(RepairDecision(
                        level="formula",
                        block_index=block_idx,
                        accepted=False,
                        reason=f"trigger={formula_trigger.reason}; no_candidate; {detail}",
                        provider=provider,
                        before_chars=len(get_block_content(block)),
                        after_chars=0,
                        crop_path=str(crop_path) if crop_path else None,
                    ))

        final_md = postprocess_markdown(current_md, remove_non_text=self.cfg.remove_non_text_placeholders)
        write_text(final_md_path, final_md)
        return PageFinalResult(
            image_path=page.image_path,
            rel_path=page.rel_path,
            doc_id=page.doc_id,
            page_name=page.page_name,
            initial_md_path=str(initial_md_path),
            final_md_path=str(final_md_path),
            page_triggered=page_trigger.triggered,
            decisions=decisions,
            initial_chars=len(initial_md),
            final_chars=len(final_md),
        )

    def _crop_path(self, rel_path: Path, block_idx: int, kind: str) -> Path:
        return self.cfg.crop_root / rel_path.parent / f"{rel_path.stem}_{kind}_{block_idx}.png"

    def _repair_table(self, image_path: Path, rel_path: Path, block_idx: int, block: Dict[str, Any]) -> Tuple[str, str, Optional[Path], str]:
        crop_path = crop_block_image(
            image_path=image_path,
            block=block,
            out_path=self._crop_path(rel_path, block_idx, "table"),
            padding=self.cfg.crop_padding,
        )
        if crop_path is None:
            return "", "none", None, "missing_bbox"

        # 1) MinerU crop reparse. Validate the returned candidate as-is.
        # Do not silently extract a <table>...</table> substring before
        # verification, otherwise explanatory output could be hidden.
        if self.mineru is not None:
            try:
                cand = self.mineru.parse_crop_to_markdown(crop_path).strip()
                ok, vreason = verify_table_candidate(cand)
                if ok:
                    return cand, "mineru_crop", crop_path, "mineru_crop_ok"
                reason = f"mineru_crop_invalid={vreason}"
            except Exception as e:
                reason = f"mineru_crop_error:{type(e).__name__}:{e}"
        else:
            reason = "mineru_unavailable"

        # 2) Gemini / fallback external model. Keep the raw candidate strict:
        # no code-fence stripping, no Markdown postprocess, no table substring extraction.
        try:
            cand = self.table_client.generate_from_image(
                image_path=crop_path,
                system_prompt=SYSTEM_PROMPT_TABLE_REPAIR,
                user_prompt=USER_PROMPT_TABLE_REPAIR,
                max_output_tokens=self.cfg.max_output_tokens_table,
            ).strip()
            ok, vreason = verify_table_candidate(cand)
            if ok:
                return cand, self.cfg.table_model_provider, crop_path, f"fallback_after={reason}; external_ok"
            return "", self.cfg.table_model_provider, crop_path, f"fallback_after={reason}; external_invalid={vreason}"
        except Exception as e:
            return "", self.cfg.table_model_provider, crop_path, f"fallback_after={reason}; external_error:{type(e).__name__}:{e}"

    def _repair_formula(self, image_path: Path, rel_path: Path, block_idx: int, block: Dict[str, Any]) -> Tuple[str, str, Optional[Path], str]:
        initial = get_block_content(block)
        btype = get_block_type(block)
        is_real_formula_block = btype in FORMULA_TYPES
        display = (
            btype not in INLINE_FORMULA_TYPES
            and (
                btype in FORMULA_TYPES
                or "\n" in initial
                or initial.strip().startswith("$$")
                or initial.strip().startswith("\\[")
            )
        )

        # 1) Deterministic repair is safe only for blocks already classified as
        # formulas. For pseudo-formula text blocks, do not directly wrap the
        # original text as LaTeX; require crop re-parsing or external recognition.
        if is_real_formula_block:
            repaired_body = deterministic_latex_repair(initial)
            ok, reason = valid_latex_body(repaired_body)
            if ok:
                return wrap_formula(repaired_body, display=display), "rule", None, "rule_ok"
        else:
            reason = "skip_rule_for_pseudo_formula"

        crop_path = crop_block_image(
            image_path=image_path,
            block=block,
            out_path=self._crop_path(rel_path, block_idx, "formula"),
            padding=self.cfg.crop_padding,
        )
        if crop_path is None:
            return "", "rule", None, f"rule_invalid={reason}; missing_bbox"

        # 2) MinerU crop reparse.
        if self.mineru is not None:
            try:
                body = self.mineru.parse_crop_extract_formula_body(crop_path)
                body = deterministic_latex_repair(body)
                ok2, reason2 = valid_latex_body(body)
                if ok2:
                    return wrap_formula(body, display=display), "mineru_crop", crop_path, "mineru_crop_ok"
            except Exception as e:
                reason2 = f"mineru_crop_error:{type(e).__name__}:{e}"
        else:
            reason2 = "mineru_unavailable"

        # 3) GPT/Gemini fallback formula recognizer.
        try:
            body = self.formula_client.generate_from_image(
                image_path=crop_path,
                system_prompt=SYSTEM_PROMPT_FORMULA_REPAIR,
                user_prompt=USER_PROMPT_FORMULA_REPAIR,
                max_output_tokens=self.cfg.max_output_tokens_formula,
            ).strip()
            if body.strip() == "NOT_FORMULA":
                return "", self.cfg.formula_model_provider, crop_path, f"rule_invalid={reason}; crop={reason2}; external_not_formula"
            body = deterministic_latex_repair(strip_outer_formula_wrappers(body))
            ok3, reason3 = valid_latex_body(body)
            if ok3:
                return wrap_formula(body, display=display), self.cfg.formula_model_provider, crop_path, "external_ok"
            return "", self.cfg.formula_model_provider, crop_path, f"external_invalid={reason3}; crop={reason2}; rule={reason}"
        except Exception as e:
            return "", self.cfg.formula_model_provider, crop_path, f"external_error:{type(e).__name__}:{e}; crop={reason2}; rule={reason}"

