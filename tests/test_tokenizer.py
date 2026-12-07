"""Tests for deterministic bilingual tokenizer."""

from __future__ import annotations

from contextd.core.tokenizer import estimate_tokens, tokenize_text


def test_tokenize_bilingual_and_identifiers() -> None:
    text = "FastAPI异步请求处理 max_tokens CamelCaseQuery"
    tokens = tokenize_text(text)
    assert "fastapi" in tokens
    assert "max_tokens" in tokens
    assert "max" in tokens
    assert "tokens" in tokens
    assert "camelcasequery" in tokens
    assert "camel" in tokens
    assert "异" not in tokens
    assert "异步" in tokens
    assert "步请" in tokens
    assert tokenize_text(text) == tokens


def test_estimate_tokens_boundaries() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("   \n\t ") == 0
    assert estimate_tokens("hi") >= 1
    assert estimate_tokens("中文测试句子") >= 3
