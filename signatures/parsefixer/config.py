# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Set


@dataclass
class ParseFixerConfig:
    """Runtime configuration for ParseFixer.

    Most fields can be overridden from the CLI. API keys are intentionally read
    by the corresponding clients from environment variables, not stored here.
    """

    image_root: Path
    out_root: Path
    mineru_model_path: str

    # Stage switches
    run_fbp: bool = True
    run_asc: bool = True
    resume: bool = True
    strict_missing: bool = False

    # MinerU settings
    mineru_backend: str = "vllm-engine"
    mineru_batch_size: int = 1
    handle_equation_block: bool = True

    # External model settings
    page_model_provider: str = "gemini"       # gemini | openai | none
    table_model_provider: str = "gemini"      # gemini | openai | none
    formula_model_provider: str = "openai"    # openai | gemini | none
    gemini_model: str = "gemini-2.5-pro"
    openai_model: str = "gpt-5.5"
    openai_base_url: Optional[str] = None
    max_output_tokens_page: int = 16000
    max_output_tokens_table: int = 8000
    max_output_tokens_formula: int = 4000
    max_retries: int = 5
    retry_base_sleep: float = 2.0

    # Detection thresholds
    min_page_chars: int = 30
    short_page_chars: int = 80
    repetition_ngram_n: int = 5
    repetition_ratio_threshold: float = 0.35
    max_single_line_repeat: int = 8
    garbled_ratio_threshold: float = 0.35
    non_ascii_garbled_ratio_threshold: float = 0.65
    min_table_like_lines: int = 2
    min_table_like_columns: int = 2

    # Crop settings
    crop_padding: int = 8

    # Verification thresholds
    max_candidate_growth_ratio: float = 5.0
    min_content_retention_ratio: float = 0.25
    min_page_candidate_chars: int = 10

    # Aggregation / normalization
    add_page_separator: bool = False
    remove_non_text_placeholders: bool = True
    remove_isolated_page_numbers: bool = False
    enable_cross_page_paragraph_merge: bool = False

    supported_image_extensions: Set[str] = field(
        default_factory=lambda: {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp"}
    )

    @property
    def page_md_root(self) -> Path:
        return self.out_root / "page_markdown"

    @property
    def fbp_json_root(self) -> Path:
        return self.out_root / "fbp_json"

    @property
    def final_page_md_root(self) -> Path:
        return self.out_root / "final_page_markdown"

    @property
    def document_md_root(self) -> Path:
        return self.out_root / "document_markdown"

    @property
    def crop_root(self) -> Path:
        return self.out_root / "crops"

    @property
    def log_root(self) -> Path:
        return self.out_root / "logs"
