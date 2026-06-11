# -*- coding: utf-8 -*-
from __future__ import annotations

import re
from typing import Any, Dict, List

from .block_utils import add_heading_to_title_blocks, get_block_content


def strip_outer_formula_wrappers(s: str) -> str:
    s = "" if s is None else str(s).strip()
    changed = True
    while changed and s:
        changed = False
        if s.startswith("\\[") and s.endswith("\\]"):
            s = s[2:-2].strip(); changed = True
        elif s.startswith("\\(") and s.endswith("\\)"):
            s = s[2:-2].strip(); changed = True
        elif s.startswith("$$") and s.endswith("$$") and len(s) >= 4:
            s = s[2:-2].strip(); changed = True
        elif s.startswith("$") and s.endswith("$") and not s.startswith("$$") and not s.endswith("$$") and len(s) >= 2:
            s = s[1:-1].strip(); changed = True
    return s.strip()


def fix_latex_command_spacing(s: str) -> str:
    s = "" if s is None else str(s).strip()
    s = re.sub(r"\\\s+([A-Za-z]+)", r"\\\1", s)
    s = re.sub(r"\\\s+([{}\[\](),;:+\-*/=])", r"\\\1", s)
    s = re.sub(r"_\s+\{", r"_{", s)
    s = re.sub(r"\^\s+\{", r"^{", s)
    s = re.sub(r"\\([A-Za-z]+)\s+\{", r"\\\1{", s)

    def _fix_operatorname(m):
        return r"\operatorname{" + re.sub(r"\s+", "", m.group(1)) + "}"
    s = re.sub(r"\\operatorname\s*\{\s*([^{}]+?)\s*\}", _fix_operatorname, s)

    def _fix_mathrm_acronym(m):
        name = m.group(1)
        if re.fullmatch(r"[A-Z](?:\s+[A-Z])+", name.strip()):
            name = re.sub(r"\s+", "", name)
        return r"\mathrm{" + name.strip() + "}"
    s = re.sub(r"\\mathrm\s*\{\s*([^{}]+?)\s*\}", _fix_mathrm_acronym, s)
    return s.strip()


def normalize_latex_body(s: str) -> str:
    return fix_latex_command_spacing(strip_outer_formula_wrappers(s))


def normalize_formula_delimiters_in_text(text: str) -> str:
    text = "" if text is None else str(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    parts = re.split(r"(```[\s\S]*?```)", text)
    for i in range(0, len(parts), 2):
        part = parts[i]
        if not part:
            continue
        display_formulas = []

        def _store_display_formula(body: str) -> str:
            body = normalize_latex_body(body)
            token = f"\uE000PF_DISPLAY_FORMULA_{len(display_formulas)}\uE001"
            display_formulas.append(f"\n\n$$\n{body}\n$$\n\n")
            return token

        part = re.sub(r"\$\$\s*([\s\S]*?)\s*\$\$", lambda m: _store_display_formula(m.group(1)), part)
        part = re.sub(r"\\\[\s*([\s\S]*?)\s*\\\]", lambda m: _store_display_formula(m.group(1)), part)
        part = re.sub(r"\\\(\s*([\s\S]*?)\s*\\\)", lambda m: f"${normalize_latex_body(m.group(1))}$", part)
        for idx, formula in enumerate(display_formulas):
            part = part.replace(f"\uE000PF_DISPLAY_FORMULA_{idx}\uE001", formula)
        parts[i] = part
    return "".join(parts)


def normalize_heading_lines(md: str) -> str:
    md = "" if md is None else str(md)
    parts = re.split(r"(```[\s\S]*?```)", md)
    for i in range(0, len(parts), 2):
        lines = []
        for line in parts[i].splitlines():
            raw = line.rstrip()
            m = re.match(r"^\s*#{1,6}\s+(.+?)\s*$", raw)
            if m:
                title = re.sub(r"^\s*#{1,6}\s*", "", m.group(1).strip()).strip()
                raw = f"# {title}" if title else ""
            lines.append(raw)
        parts[i] = "\n".join(lines)
    return "".join(parts)


def remove_non_text_placeholders(md: str) -> str:
    md = "" if md is None else str(md)
    # Only remove isolated placeholder blocks.
    md = re.sub(r"(?m)^\s*\[Non-Text\]\s*$\n?", "", md)
    return md


def normalize_blank_lines(md: str) -> str:
    md = "" if md is None else str(md)
    md = md.replace("\r\n", "\n").replace("\r", "\n")
    md = "\n".join(line.rstrip() for line in md.split("\n"))
    md = re.sub(r"\n{3,}", "\n\n", md)
    md = md.strip()
    return (md + "\n") if md else ""


def strip_code_fence_if_wrapped(text: str) -> str:
    text = "" if text is None else str(text).strip()
    m = re.fullmatch(r"```(?:markdown|md|html|latex|tex)?\s*\n([\s\S]*?)\n```", text, flags=re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return text


def postprocess_markdown(md: str, remove_non_text: bool = True) -> str:
    md = strip_code_fence_if_wrapped(md)
    md = normalize_formula_delimiters_in_text(md)
    md = normalize_heading_lines(md)
    if remove_non_text:
        md = remove_non_text_placeholders(md)
    md = normalize_blank_lines(md)
    return md


def fallback_blocks_to_markdown(result_list: List[Dict[str, Any]]) -> str:
    if not isinstance(result_list, list):
        return ""
    blocks = add_heading_to_title_blocks(result_list)
    parts = []
    for block in blocks:
        content = get_block_content(block).strip()
        if content:
            parts.append(content)
    return postprocess_markdown("\n\n".join(parts))


def blocks_to_markdown(result_list: List[Dict[str, Any]]) -> str:
    if not isinstance(result_list, list):
        return ""
    result_for_md = add_heading_to_title_blocks(result_list)
    try:
        from mineru_vl_utils.post_process import json2md  # type: ignore
        md = json2md(result_for_md)
    except Exception:
        md = fallback_blocks_to_markdown(result_for_md)
    return postprocess_markdown(md)


def split_markdown_blocks(md: str) -> List[str]:
    md = "" if md is None else str(md).replace("\r\n", "\n").replace("\r", "\n").strip()
    if not md:
        return []
    return [b.strip() for b in re.split(r"\n\s*\n", md) if b.strip()]


def join_markdown_blocks(blocks: List[str]) -> str:
    return normalize_blank_lines("\n\n".join([b.strip() for b in blocks if b and b.strip()]))
