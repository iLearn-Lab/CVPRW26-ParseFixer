# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from .config import ParseFixerConfig
from .io_utils import collect_doc_dirs, collect_images_for_doc, read_text, rel_image_to_md_rel, write_json, write_text
from .markdown_utils import join_markdown_blocks, postprocess_markdown, split_markdown_blocks


def is_isolated_page_number(block: str) -> bool:
    return bool(re.fullmatch(r"\s*\d{1,4}\s*", block or ""))


def should_merge_across_pages(prev_block: str, next_block: str) -> bool:
    """Very conservative cross-page paragraph merge heuristic.

    Disabled by default. It only merges when previous block does not end with a
    strong sentence boundary and next block begins with a lowercase Latin letter.
    """
    prev = (prev_block or "").strip()
    nxt = (next_block or "").strip()
    if not prev or not nxt:
        return False
    if prev.endswith(('.', '。', '!', '?', '！', '？', ':', '：', ';', '；', '>', '$')):
        return False
    if re.match(r"^[a-z,;)]", nxt):
        return True
    return False


def join_split_paragraph(prev_block: str, next_block: str) -> str:
    prev = prev_block.rstrip()
    nxt = next_block.lstrip()
    if prev.endswith("-"):
        return prev[:-1] + nxt
    return prev + " " + nxt


def aggregate_documents(cfg: ParseFixerConfig) -> Dict:
    image_root = Path(cfg.image_root).resolve()
    page_md_root = Path(cfg.final_page_md_root).resolve()
    out_root = Path(cfg.document_md_root).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    doc_dirs = collect_doc_dirs(image_root)
    all_summaries = []

    totals = {
        "total_docs_aggregated": 0,
        "total_image_pages": 0,
        "total_missing_md": 0,
        "total_empty_md": 0,
        "total_removed_page_number_blocks": 0,
        "total_removed_non_text_blocks": 0,
        "total_cross_page_merged_paragraphs": 0,
    }

    for doc_img_dir in doc_dirs:
        doc_id = doc_img_dir.name
        image_paths = collect_images_for_doc(doc_img_dir, cfg.supported_image_extensions)
        loaded_pages = []
        page_records = []
        missing_pages = []
        empty_pages = []
        removed_page_number_blocks = 0
        removed_non_text_blocks = 0
        cross_page_merged_paragraphs = 0

        for image_path in image_paths:
            rel = image_path.relative_to(image_root)
            md_path = page_md_root / rel_image_to_md_rel(rel)
            record = {
                "page_image": str(image_path),
                "expected_md": str(md_path),
                "page_name": image_path.stem,
                "status": "ok",
                "md_chars": 0,
            }
            if not md_path.exists():
                record["status"] = "missing_md"
                missing_pages.append(record.copy())
                page_records.append(record)
                if cfg.strict_missing:
                    raise FileNotFoundError(f"Missing page md: {md_path}")
                continue

            md = postprocess_markdown(read_text(md_path), remove_non_text=cfg.remove_non_text_placeholders)
            blocks = split_markdown_blocks(md)

            if cfg.remove_isolated_page_numbers:
                before = len(blocks)
                blocks = [b for b in blocks if not is_isolated_page_number(b)]
                removed_page_number_blocks += before - len(blocks)

            if cfg.remove_non_text_placeholders:
                before = len(blocks)
                blocks = [b for b in blocks if b.strip() != "[Non-Text]"]
                removed_non_text_blocks += before - len(blocks)

            record["md_chars"] = len(md)
            if len(md.strip()) == 0 or not blocks:
                record["status"] = "empty_md"
                empty_pages.append(record.copy())
            loaded_pages.append({"image_path": image_path, "md_path": md_path, "blocks": blocks})
            page_records.append(record)

        merged_blocks: List[str] = []
        for page in loaded_pages:
            blocks = [b for b in page["blocks"] if b and b.strip()]
            if not blocks:
                continue
            if cfg.add_page_separator:
                merged_blocks.append("")
            if cfg.enable_cross_page_paragraph_merge and merged_blocks and blocks:
                if should_merge_across_pages(merged_blocks[-1], blocks[0]):
                    merged_blocks[-1] = join_split_paragraph(merged_blocks[-1], blocks[0])
                    blocks = blocks[1:]
                    cross_page_merged_paragraphs += 1
            merged_blocks.extend(blocks)

        merged_text = join_markdown_blocks(merged_blocks)
        out_md_path = out_root / f"{doc_id}.md"
        write_text(out_md_path, merged_text, final_newline=bool(merged_text))

        summary = {
            "doc_id": doc_id,
            "doc_image_dir": str(doc_img_dir),
            "out_md": str(out_md_path),
            "image_page_count": len(image_paths),
            "written_chars": len(merged_text),
            "missing_md_count": len(missing_pages),
            "empty_md_count": len(empty_pages),
            "removed_page_number_blocks": removed_page_number_blocks,
            "removed_non_text_blocks": removed_non_text_blocks,
            "cross_page_merged_paragraphs": cross_page_merged_paragraphs,
            "missing_pages": missing_pages,
            "empty_pages": empty_pages,
            "pages": page_records,
        }
        all_summaries.append(summary)
        totals["total_docs_aggregated"] += 1
        totals["total_image_pages"] += len(image_paths)
        totals["total_missing_md"] += len(missing_pages)
        totals["total_empty_md"] += len(empty_pages)
        totals["total_removed_page_number_blocks"] += removed_page_number_blocks
        totals["total_removed_non_text_blocks"] += removed_non_text_blocks
        totals["total_cross_page_merged_paragraphs"] += cross_page_merged_paragraphs

    doc_md_files = sorted(out_root.glob("*.md"))
    zip_path = out_root / "submission.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for md_file in doc_md_files:
            zipf.write(md_file, arcname=md_file.name)

    final_summary = {
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "image_root": str(image_root),
        "page_md_root": str(page_md_root),
        "out_root": str(out_root),
        "zip_path": str(zip_path),
        "total_doc_dirs": len(doc_dirs),
        "total_document_md_files": len(doc_md_files),
        **totals,
        "documents": all_summaries,
    }
    write_json(out_root / "aggregate_summary.json", final_summary)
    return final_summary
