# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from parsefixer.config import ParseFixerConfig
from parsefixer.pipeline import ParseFixerPipeline


def str2bool(x: str) -> bool:
    if isinstance(x, bool):
        return x
    x = x.lower().strip()
    if x in {"1", "true", "yes", "y", "on"}:
        return True
    if x in {"0", "false", "no", "n", "off"}:
        return False
    raise argparse.ArgumentTypeError(f"invalid boolean value: {x}")


def parse_args():
    parser = argparse.ArgumentParser(description="ParseFixer: MinerU2.5 Pro + selective multimodal correction")
    parser.add_argument("--image-root", required=True, type=Path, help="Root directory of document page images. Expected layout: image_root/UUID/page_xxx.jpg")
    parser.add_argument("--out-root", type=Path, default=None, help="Output root. Default: ./outputs/parsefixer/run_TIMESTAMP")
    parser.add_argument("--mineru-model-path", required=True, help="Local MinerU2.5 Pro model path")

    parser.add_argument("--run-fbp", type=str2bool, default=True, help="Run Full-Page Backbone Parsing")
    parser.add_argument("--run-asc", type=str2bool, default=True, help="Run Agentic Selective Correction")
    parser.add_argument("--resume", type=str2bool, default=True, help="Resume from existing outputs")
    parser.add_argument("--strict-missing", type=str2bool, default=False)

    parser.add_argument("--mineru-backend", default="vllm-engine")
    parser.add_argument("--mineru-batch-size", type=int, default=1)
    parser.add_argument("--handle-equation-block", type=str2bool, default=True)

    parser.add_argument("--page-model-provider", default="gemini", choices=["gemini", "openai", "none"])
    parser.add_argument("--table-model-provider", default="gemini", choices=["gemini", "openai", "none"])
    parser.add_argument("--formula-model-provider", default="openai", choices=["openai", "gemini", "none"])
    parser.add_argument("--gemini-model", default="gemini-2.5-pro")
    parser.add_argument("--openai-model", default="gpt-5.5")
    parser.add_argument("--openai-base-url", default=None)

    parser.add_argument("--remove-non-text-placeholders", type=str2bool, default=True)
    parser.add_argument("--remove-isolated-page-numbers", type=str2bool, default=False)
    parser.add_argument("--enable-cross-page-paragraph-merge", type=str2bool, default=False)

    parser.add_argument("--min-page-chars", type=int, default=30)
    parser.add_argument("--short-page-chars", type=int, default=80)
    parser.add_argument("--repetition-ratio-threshold", type=float, default=0.35)
    parser.add_argument("--garbled-ratio-threshold", type=float, default=0.35)

    return parser.parse_args()


def main():
    args = parse_args()
    out_root = args.out_root
    if out_root is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_root = Path("outputs") / "parsefixer" / f"run_{timestamp}"

    cfg = ParseFixerConfig(
        image_root=args.image_root.resolve(),
        out_root=out_root.resolve(),
        mineru_model_path=args.mineru_model_path,
        run_fbp=args.run_fbp,
        run_asc=args.run_asc,
        resume=args.resume,
        strict_missing=args.strict_missing,
        mineru_backend=args.mineru_backend,
        mineru_batch_size=args.mineru_batch_size,
        handle_equation_block=args.handle_equation_block,
        page_model_provider=args.page_model_provider,
        table_model_provider=args.table_model_provider,
        formula_model_provider=args.formula_model_provider,
        gemini_model=args.gemini_model,
        openai_model=args.openai_model,
        openai_base_url=args.openai_base_url,
        remove_non_text_placeholders=args.remove_non_text_placeholders,
        remove_isolated_page_numbers=args.remove_isolated_page_numbers,
        enable_cross_page_paragraph_merge=args.enable_cross_page_paragraph_merge,
        min_page_chars=args.min_page_chars,
        short_page_chars=args.short_page_chars,
        repetition_ratio_threshold=args.repetition_ratio_threshold,
        garbled_ratio_threshold=args.garbled_ratio_threshold,
    )

    print("=" * 80)
    print("ParseFixer")
    print("=" * 80)
    print(f"image_root: {cfg.image_root}")
    print(f"out_root: {cfg.out_root}")
    print(f"page_model_provider: {cfg.page_model_provider}")
    print(f"table_model_provider: {cfg.table_model_provider}")
    print(f"formula_model_provider: {cfg.formula_model_provider}")
    print("=" * 80)

    pipeline = ParseFixerPipeline(cfg)
    summary = pipeline.run()

    print("\nFinished.")
    print(f"Document Markdown dir: {cfg.document_md_root}")
    print(f"Submission zip: {cfg.document_md_root / 'submission.zip'}")
    print(f"Summary: {cfg.document_md_root / 'aggregate_summary.json'}")
    print(f"Total docs: {summary.get('total_docs_aggregated')}")
    print(f"Total pages: {summary.get('total_image_pages')}")


if __name__ == "__main__":
    main()
