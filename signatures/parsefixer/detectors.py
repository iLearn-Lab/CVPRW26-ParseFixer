# -*- coding: utf-8 -*-
from __future__ import annotations

import html.parser
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

from .block_utils import FORMULA_TYPES, TABLE_TYPES, TABLE_AUX_TYPES, TEXT_TYPES, get_block_content, get_block_type
from .config import ParseFixerConfig
from .latex_repair import has_balanced_braces, has_balanced_dollar_delimiters, has_balanced_environments


@dataclass
class TriggerResult:
    triggered: bool
    reason: str
    score: float = 0.0


def normalize_for_ngram(text: str) -> List[str]:
    text = re.sub(r"\s+", " ", text or "").strip().lower()
    if not text:
        return []
    # For whitespace languages use words; otherwise fallback to character windows.
    words = re.findall(r"[\w\u0080-\uFFFF]+", text, flags=re.UNICODE)
    if len(words) >= 20:
        return words
    chars = [c for c in text if not c.isspace()]
    return chars


def repetition_ratio(text: str, n: int = 5) -> float:
    tokens = normalize_for_ngram(text)
    if len(tokens) < max(n * 3, 15):
        return 0.0
    grams = [tuple(tokens[i:i+n]) for i in range(len(tokens)-n+1)]
    if not grams:
        return 0.0
    cnt = Counter(grams)
    repeated = sum(v for v in cnt.values() if v > 1)
    return repeated / max(1, len(grams))


def max_repeated_line_count(text: str) -> int:
    lines = [re.sub(r"\s+", " ", x).strip() for x in (text or "").splitlines() if x.strip()]
    if not lines:
        return 0
    return Counter(lines).most_common(1)[0][1]


def is_suspicious_char(ch: str) -> bool:
    if ch.isspace():
        return False
    cat = unicodedata.category(ch)
    # Control, private use, surrogate, unassigned, replacement char, excessive symbols.
    if cat.startswith("C") or ch == "\ufffd":
        return True
    if ch in "▯□�":
        return True
    return False


def garbled_ratio(text: str) -> float:
    chars = [c for c in (text or "") if not c.isspace()]
    if not chars:
        return 0.0
    suspicious = sum(1 for c in chars if is_suspicious_char(c))
    return suspicious / len(chars)


def non_ascii_ratio(text: str) -> float:
    chars = [c for c in (text or "") if not c.isspace()]
    if not chars:
        return 0.0
    return sum(1 for c in chars if ord(c) > 127) / len(chars)


def detect_page_level_failure(md: str, cfg: ParseFixerConfig) -> TriggerResult:
    """Detect catastrophic full-page failures only.

    Page-level repair should be reserved for failures where the whole page
    output is unreliable, such as empty output, severe truncation, decoding
    repetition, or garbled/miscoded text. Local table/formula formatting issues
    must stay in the element-level routing loop; otherwise they may unnecessarily
    trigger full-page rewriting and prevent safer local repair.
    """
    text = (md or "").strip()
    if len(text) == 0:
        return TriggerResult(True, "empty_output", 1.0)
    if len(text) < cfg.min_page_chars:
        return TriggerResult(True, f"too_short_chars<{cfg.min_page_chars}", 1.0)

    rep = repetition_ratio(text, cfg.repetition_ngram_n)
    if rep >= cfg.repetition_ratio_threshold:
        return TriggerResult(True, f"high_repetition_ratio={rep:.3f}", rep)

    line_rep = max_repeated_line_count(text)
    if line_rep >= cfg.max_single_line_repeat:
        return TriggerResult(True, f"line_repeated_{line_rep}_times", float(line_rep))

    gr = garbled_ratio(text)
    if gr >= cfg.garbled_ratio_threshold:
        return TriggerResult(True, f"garbled_ratio={gr:.3f}", gr)

    # Strong heuristic: a long page with extremely high non-ASCII and many
    # replacement/private-use symbols often indicates miscoding. This does not
    # flag normal CJK documents because it also requires suspicious symbols.
    nascii = non_ascii_ratio(text)
    weird_symbols = len(re.findall(r"[�□▯¤]{1,}|[-]", text))
    if nascii > cfg.non_ascii_garbled_ratio_threshold and weird_symbols >= 3:
        return TriggerResult(True, f"miscoded_symbols_non_ascii={nascii:.3f}", nascii)

    return TriggerResult(False, "ok", 0.0)

class TableHTMLParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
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
        if tag in {"table", "thead", "tbody", "tfoot", "tr", "td", "th", "caption"}:
            if not self.stack:
                self.errors.append(f"unmatched_end_{tag}")
                return
            # Permit closing nested tags by popping until found, but record mismatch.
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


def validate_html_table_fragment(html_text: str) -> Tuple[bool, str]:
    s = (html_text or "").strip()
    if not s or s == "NOT_TABLE":
        return False, "empty_or_not_table"
    if "```" in s:
        return False, "code_fence"
    if "|" in s and "<table" not in s.lower():
        return False, "pipe_table"
    if len(re.findall(r"<\s*table\b", s, flags=re.I)) != 1 or len(re.findall(r"<\s*/\s*table\s*>", s, flags=re.I)) != 1:
        return False, "not_exactly_one_table"
    parser = TableHTMLParser()
    try:
        parser.feed(s)
        parser.close()
    except Exception as e:
        return False, f"html_parse_error:{e}"
    if parser.errors:
        return False, "html_errors:" + ";".join(parser.errors[:3])
    if parser.table_count != 1:
        return False, "table_count_not_one"
    if parser.tr_count <= 0 or parser.cell_count <= 0:
        return False, "no_rows_or_cells"
    visible_text = re.sub(r"<[^>]+>", "", s).strip()
    if len(visible_text) == 0 and parser.cell_count < 2:
        return False, "empty_table"
    return True, "ok"


def is_malformed_table_block(block: Dict[str, Any]) -> TriggerResult:
    btype = get_block_type(block)
    content = get_block_content(block)
    # Only actual table blocks or content containing a real <table> tag are
    # structurally validated. Captions/footnotes are table-adjacent text and
    # should not be sent to table repair by type alone.
    if btype in TABLE_TYPES or "<table" in content.lower():
        ok, reason = validate_html_table_fragment(content)
        if not ok:
            return TriggerResult(True, f"malformed_table:{reason}", 1.0)
        # Repair complex tables if suspiciously truncated.
        rows = len(re.findall(r"<\s*tr\b", content, flags=re.I))
        cells = len(re.findall(r"<\s*t[dh]\b", content, flags=re.I))
        if rows > 0 and cells < rows:
            return TriggerResult(True, "table_cells_less_than_rows", 1.0)
    return TriggerResult(False, "ok", 0.0)


def looks_like_pseudo_table(text: str, cfg: ParseFixerConfig) -> bool:
    text = (text or "").strip()
    if not text or "<table" in text.lower():
        return False
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if len(lines) < cfg.min_table_like_lines:
        return False

    table_like = 0
    for line in lines:
        # Multiple separators or aligned numeric fields.
        parts_pipe = [p for p in re.split(r"\s{2,}|\t|\|", line) if p.strip()]
        if len(parts_pipe) >= cfg.min_table_like_columns:
            table_like += 1
            continue
        nums = re.findall(r"[-+]?\d+(?:[.,]\d+)?%?", line)
        if len(nums) >= cfg.min_table_like_columns and re.search(r"\s{2,}", line):
            table_like += 1
    return table_like >= cfg.min_table_like_lines and table_like / max(1, len(lines)) >= 0.6


def detect_table_trigger(block: Dict[str, Any], cfg: ParseFixerConfig) -> TriggerResult:
    malformed = is_malformed_table_block(block)
    if malformed.triggered:
        return malformed
    btype = get_block_type(block)
    content = get_block_content(block)
    if btype in TABLE_AUX_TYPES:
        return TriggerResult(False, "table_aux_keep", 0.0)
    if btype in TEXT_TYPES or not btype:
        if looks_like_pseudo_table(content, cfg):
            return TriggerResult(True, "pseudo_table_candidate", 1.0)
    return TriggerResult(False, "ok", 0.0)


def looks_like_formula_text(text: str) -> bool:
    """Detect standalone pseudo-formula text blocks.

    Important: MinerU often puts ordinary prose with inline formulas into
    type="text" blocks, e.g. "where i denotes ... \(i=1,...\)".
    Such blocks should NOT be promoted to formula repair, otherwise the whole
    paragraph may be replaced by a single formula. This function is therefore
    intentionally conservative and only promotes formula-dominant text blocks.
    """
    s = (text or "").strip()
    if not s:
        return False

    # Remove inline formulas and measure remaining prose. If substantial prose
    # remains, this is a paragraph containing formulas, not a formula block.
    inline_removed = re.sub(r"\\\([\s\S]*?\\\)", " ", s)
    inline_removed = re.sub(r"(?<!\\)\$[^$]+(?<!\\)\$", " ", inline_removed)
    prose_words = re.findall(r"[A-Za-z]{2,}", inline_removed)
    has_inline_formula = bool(re.search(r"\\\(|(?<!\\)\$[^$]+(?<!\\)\$", s))
    if has_inline_formula and len(prose_words) >= 8:
        return False

    # Display delimiters are a strong signal, but only if the surrounding prose
    # is short. This covers text blocks that are actually missed equation blocks.
    has_display_formula = bool(re.search(r"\\\[[\s\S]*?\\\]|(?<!\\)\$\$[\s\S]*?(?<!\\)\$\$", s))
    if has_display_formula and len(prose_words) <= 6:
        return True

    # Standalone formulas are usually short or math-dense. Avoid long paragraphs.
    if len(s) > 350:
        return False

    math_patterns = [
        r"\\frac", r"\\sum", r"\\int", r"\\sqrt", r"\\begin\{",
        r"\\left", r"\\right", r"\\lambda", r"\\mu", r"\\alpha", r"\\beta",
        r"[_^]\{?", r"=", r"≤|≥|≈|≠|→|←",
    ]
    signal_count = sum(1 for pat in math_patterns if re.search(pat, s))
    compact = len(s.split()) <= 35

    # A formula-like block should have enough math signals and little prose.
    return compact and signal_count >= 2 and len(prose_words) <= 8


def detect_formula_trigger(block: Dict[str, Any], cfg: ParseFixerConfig) -> TriggerResult:
    btype = get_block_type(block)
    content = get_block_content(block)
    if btype in FORMULA_TYPES or looks_like_formula_text(content):
        if not has_balanced_braces(content):
            return TriggerResult(True, "unbalanced_braces", 1.0)
        if not has_balanced_environments(content):
            return TriggerResult(True, "unbalanced_environment", 1.0)
        if not has_balanced_dollar_delimiters(content):
            return TriggerResult(True, "unbalanced_dollar_delimiters", 1.0)
        if re.search(r"\\\s+[A-Za-z]+", content):
            return TriggerResult(True, "latex_command_space", 1.0)
        if btype not in FORMULA_TYPES and looks_like_formula_text(content):
            return TriggerResult(True, "pseudo_formula_candidate", 1.0)
    return TriggerResult(False, "ok", 0.0)
