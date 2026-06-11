# -*- coding: utf-8 -*-
from __future__ import annotations

import re
from typing import List, Tuple

from .markdown_utils import fix_latex_command_spacing, strip_outer_formula_wrappers

ENV_RE = re.compile(r"\\(begin|end)\s*\{([^{}]+)\}")


def escape_currency_dollars(text: str) -> str:
    """Escape dollars that look like currency, not formula delimiters."""
    text = "" if text is None else str(text)
    # $100, $ 100, US$100 -> \$100 while keeping math $x$ mostly unchanged.
    text = re.sub(r"(?<!\\)\$(\s*\d)", r"\\$\1", text)
    return text


def balance_braces(s: str) -> str:
    out = []
    depth = 0
    for ch in s:
        if ch == "{":
            depth += 1
            out.append(ch)
        elif ch == "}":
            if depth > 0:
                depth -= 1
                out.append(ch)
            else:
                # Drop unmatched right brace.
                continue
        else:
            out.append(ch)
    if depth > 0:
        out.extend("}" * depth)
    return "".join(out)


def balance_left_right(s: str) -> str:
    left_count = len(re.findall(r"\\left\b", s))
    right_count = len(re.findall(r"\\right\b", s))
    if left_count > right_count:
        s += " " + " ".join([r"\right."] * (left_count - right_count))
    elif right_count > left_count:
        s = " ".join([r"\left."] * (right_count - left_count)) + " " + s
    return s.strip()


def repair_environment_pairs(s: str) -> str:
    """Best-effort environment matching.

    This intentionally avoids aggressive rewriting. It only appends missing \end
    tags for still-open environments and drops unmatched \end tags.
    """
    stack: List[str] = []
    parts = []
    pos = 0
    for m in ENV_RE.finditer(s):
        parts.append(s[pos:m.start()])
        kind, env = m.group(1), m.group(2).strip()
        token = m.group(0)
        if kind == "begin":
            stack.append(env)
            parts.append(token)
        else:
            if stack and stack[-1] == env:
                stack.pop()
                parts.append(token)
            elif env in stack:
                # Close intervening envs conservatively before this \end.
                while stack and stack[-1] != env:
                    parts.append(r"\end{" + stack.pop() + "}")
                if stack and stack[-1] == env:
                    stack.pop()
                    parts.append(token)
            else:
                # Drop unmatched \end.
                pass
        pos = m.end()
    parts.append(s[pos:])
    while stack:
        parts.append(r"\end{" + stack.pop() + "}")
    return "".join(parts)


def deterministic_latex_repair(text: str) -> str:
    s = "" if text is None else str(text).strip()
    s = strip_outer_formula_wrappers(s)
    s = escape_currency_dollars(s)
    s = fix_latex_command_spacing(s)
    s = balance_braces(s)
    s = balance_left_right(s)
    s = repair_environment_pairs(s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def has_balanced_braces(s: str) -> bool:
    depth = 0
    for ch in s:
        if ch == "{": depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0: return False
    return depth == 0


def has_balanced_dollar_delimiters(s: str) -> bool:
    # Ignore escaped dollars.
    tmp = re.sub(r"\\\$", "", s)
    display = len(re.findall(r"(?<!\\)\$\$", tmp))
    tmp = re.sub(r"(?<!\\)\$\$", "", tmp)
    inline = len(re.findall(r"(?<!\\)\$", tmp))
    return display % 2 == 0 and inline % 2 == 0


def has_balanced_environments(s: str) -> bool:
    stack: List[str] = []
    for m in ENV_RE.finditer(s):
        kind, env = m.group(1), m.group(2).strip()
        if kind == "begin":
            stack.append(env)
        else:
            if not stack or stack[-1] != env:
                return False
            stack.pop()
    return not stack


def valid_latex_body(s: str) -> Tuple[bool, str]:
    s = "" if s is None else str(s).strip()
    if not s or s in {"NOT_FORMULA", "NOT_TABLE"}:
        return False, "empty_or_rejected"
    if "```" in s:
        return False, "code_fence"
    if re.search(r"\\\s+[A-Za-z]+", s):
        return False, "space_inside_command"
    if not has_balanced_braces(s):
        return False, "unbalanced_braces"
    if not has_balanced_environments(s):
        return False, "unbalanced_environment"
    return True, "ok"


def wrap_formula(body: str, display: bool = True) -> str:
    body = deterministic_latex_repair(body)
    if display:
        return f"$$\n{body}\n$$"
    return f"${body}$"
