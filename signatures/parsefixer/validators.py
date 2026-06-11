# -*- coding: utf-8 -*-
from __future__ import annotations

import html
import html.parser
import re
from typing import List, Tuple

from .config import ParseFixerConfig
from .latex_repair import has_balanced_braces, has_balanced_environments
from .markdown_utils import strip_outer_formula_wrappers


def token_set(text: str):
    return set(re.findall(r"[\w\u0080-\uFFFF]+", (text or "").lower(), flags=re.UNICODE))


def content_retention_ratio(before: str, after: str) -> float:
    b = token_set(before)
    a = token_set(after)
    if not b:
        return 1.0 if a else 0.0
    return len(b & a) / max(1, len(b))


def has_code_fence(text: str) -> bool:
    return "```" in (text or "")


def has_explanatory_output(text: str) -> bool:
    """Detect model meta/explanatory text instead of document transcription."""
    head = (text or "").strip().lower()[:500]
    if not head:
        return False
    patterns = [
        r"^here\s+(is|are)\b",
        r"^here'?s\b",
        r"^sure[,.!\s]",
        r"^below\s+(is|are)\b",
        r"^i\s+(cannot|can't|am unable|do not|don't)\b",
        r"no\s+text\s+found",
        r"no\s+readable\s+content",
        r"the\s+image\s+contains\s+no\s+text",
        r"markdown\s+transcription",
        r"converted\s+markdown",
        r"confidence\s*[:：]",
        r"parsing\s+status\s*[:：]",
    ]
    return any(re.search(pat, head, flags=re.I) for pat in patterns)


def verify_page_candidate(original_md: str, candidate_md: str, cfg: ParseFixerConfig) -> Tuple[bool, str]:
    cand = (candidate_md or "").strip()
    orig = (original_md or "").strip()

    # 1. Page-level candidate must not contain code fences.
    if has_code_fence(cand):
        return False, "code_fence"

    # 2. Reject explanatory/meta outputs such as "No text found" or "Here is...".
    if has_explanatory_output(cand):
        return False, "explanatory_output"

    # 3. Weak guard against obvious content loss. This is intentionally weak
    # because page-level repair is often triggered when the original MinerU text
    # is already empty, short, repetitive, or garbled.
    if orig and not cand:
        return False, "possible_content_loss_empty_candidate"
    if orig and len(orig) > cfg.short_page_chars:
        retention = content_retention_ratio(orig, cand)
        if retention < 0.02 and len(cand) < len(orig) * 0.2:
            return False, f"possible_content_loss_retention={retention:.3f}"

    return True, "ok"


class _TableHTMLParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack: List[str] = []
        self.table_count = 0
        self.tr_count = 0
        self.cell_count = 0
        self.errors: List[str] = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "table":
            self.table_count += 1
        if tag == "tr":
            self.tr_count += 1
        if tag in {"td", "th"}:
            self.cell_count += 1
        if tag in {"table", "thead", "tbody", "tfoot", "tr", "td", "th", "caption"}:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag not in {"table", "thead", "tbody", "tfoot", "tr", "td", "th", "caption"}:
            return
        if not self.stack:
            self.errors.append(f"unmatched_end_{tag}")
            return
        if self.stack[-1] != tag:
            self.errors.append(f"mismatched_end_{tag}_after_{self.stack[-1]}")
            if tag in self.stack:
                while self.stack and self.stack[-1] != tag:
                    self.stack.pop()
        if self.stack and self.stack[-1] == tag:
            self.stack.pop()

    def close(self):
        super().close()
        if self.stack:
            self.errors.append("unclosed_" + ",".join(self.stack[-5:]))


def _looks_like_pipe_table(text: str) -> bool:
    s = text or ""
    lines = [line.strip() for line in s.splitlines() if line.strip()]
    if len(lines) < 2:
        return False
    pipe_lines = sum(
        1 for line in lines
        if line.startswith("|") and line.endswith("|") and line.count("|") >= 2
    )
    sep_lines = sum(
        1 for line in lines
        if re.fullmatch(r"\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?", line)
    )
    return pipe_lines >= 2 and sep_lines >= 1


def verify_table_candidate(candidate_table: str) -> Tuple[bool, str]:
    s = (candidate_table or "").strip()

    # 1/2. Must be exactly one HTML table; NOT_TABLE is not acceptable.
    if not s or s.upper() == "NOT_TABLE":
        return False, "empty_or_not_table"
    if has_code_fence(s):
        return False, "code_fence"

    # 3. Must not be a Markdown pipe table.
    if _looks_like_pipe_table(s) and "<table" not in s.lower():
        return False, "pipe_table"

    if len(re.findall(r"<\s*table\b", s, flags=re.I)) != 1 or len(re.findall(r"<\s*/\s*table\s*>", s, flags=re.I)) != 1:
        return False, "not_exactly_one_table"

    if not re.fullmatch(r"\s*<\s*table\b[\s\S]*?<\s*/\s*table\s*>\s*", s, flags=re.I):
        return False, "text_outside_table_or_invalid_wrapper"

    # 4/5. Must have rows/cells and basically closed tags.
    parser = _TableHTMLParser()
    try:
        parser.feed(s)
        parser.close()
    except Exception as e:
        return False, f"html_parse_error:{e}"

    if parser.errors:
        return False, "html_errors:" + ";".join(parser.errors[:3])
    if parser.table_count != 1:
        return False, "table_count_not_one"
    if parser.tr_count <= 0:
        return False, "no_rows"
    if parser.cell_count <= 0:
        return False, "no_cells"

    # 6. Reject meaningless empty tables.
    visible_text = html.unescape(re.sub(r"<[^>]+>", "", s))
    visible_text = re.sub(r"\s+|&nbsp;", "", visible_text)
    if not visible_text:
        return False, "empty_table"

    return True, "ok"


def verify_formula_candidate(candidate_formula: str) -> Tuple[bool, str]:
    # 1. Strip outer formula delimiters and validate the raw body.
    body = strip_outer_formula_wrappers(candidate_formula or "").strip()

    # 2. NOT_FORMULA is not an acceptable formula candidate.
    if not body or body.upper() == "NOT_FORMULA":
        return False, "not_formula"

    # 3. No code fences.
    if has_code_fence(body):
        return False, "code_fence"

    # 4. Braces and LaTeX environments must be balanced.
    if not has_balanced_braces(body):
        return False, "unbalanced_braces"
    if not has_balanced_environments(body):
        return False, "unbalanced_environment"

    return True, "ok"


def verify_local_page_update(before_page_md: str, after_page_md: str, cfg: ParseFixerConfig) -> Tuple[bool, str]:
    after = (after_page_md or "").strip()

    # Local repair is accepted only if the page remains non-empty after insertion.
    if not after:
        return False, "updated_page_empty"

    return True, "ok"
