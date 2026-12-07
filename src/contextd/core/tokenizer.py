"""Deterministic bilingual (EN + CJK) tokenizer and token estimator."""

from __future__ import annotations

import math
import re

_TOKEN_CHUNK_RE = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+")
_CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\d|\b)|[A-Z]?[a-z]+|\d+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _split_ascii_identifier(token: str) -> list[str]:
    parts: list[str] = [token.lower()]
    if "_" in token:
        for seg in token.split("_"):
            if seg:
                parts.append(seg.lower())
                for camel in _CAMEL_RE.findall(seg):
                    parts.append(camel.lower())
    else:
        camel_parts = _CAMEL_RE.findall(token)
        if len(camel_parts) > 1:
            parts.extend(c.lower() for c in camel_parts)
    seen: set[str] = set()
    ordered: list[str] = []
    for item in parts:
        if item and item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def tokenize_text(text: str) -> list[str]:
    """Tokenize mixed English/code identifiers and Chinese text deterministically."""
    if not text:
        return []
    tokens: list[str] = []
    for match in _TOKEN_CHUNK_RE.finditer(text):
        seg = match.group(0)
        if _CJK_RE.match(seg[0]):
            if len(seg) == 1:
                tokens.append(seg)
            else:
                for i in range(len(seg) - 1):
                    tokens.append(seg[i : i + 2])
        else:
            tokens.extend(_split_ascii_identifier(seg))
    return tokens


def estimate_tokens(text: str) -> int:
    """Estimate token count deterministically without external tokenizer weights."""
    if not text or not text.strip():
        return 0
    cjk_count = len(_CJK_RE.findall(text))
    other_count = len(text) - cjk_count
    return max(1, math.ceil(cjk_count / 1.5 + other_count / 4.0))
