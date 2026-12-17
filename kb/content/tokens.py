"""Token counting with the fixed reference tokenizer (or a simple fallback for pure tests)."""
from __future__ import annotations

import functools
import re
from typing import Protocol


class TokenCounter(Protocol):
    name: str

    def count(self, text: str) -> int: ...


class HFTokenCounter:
    """WordPiece token count WITHOUT special tokens ([CLS]/[SEP] are budgeted separately)."""

    def __init__(self, model_id: str, revision: str):
        from transformers import AutoTokenizer

        self.tokenizer = AutoTokenizer.from_pretrained(model_id, revision=revision, use_fast=True)
        self.name = f"{model_id}@{revision[:12]}"

    def count(self, text: str) -> int:
        return len(self.tokenizer(text, add_special_tokens=False, truncation=False)["input_ids"])

    def count_many(self, texts: list[str]) -> list[int]:
        enc = self.tokenizer(texts, add_special_tokens=False, truncation=False)["input_ids"]
        return [len(x) for x in enc]


class WordPieceApproxCounter:
    """Deterministic, offline approximation used only by pure unit tests."""

    name = "approx-wordpiece"
    _re = re.compile(r"\w+|[^\w\s]", re.UNICODE)

    def count(self, text: str) -> int:
        return sum(max(1, (len(t) + 5) // 6) if t.isalnum() else 1 for t in self._re.findall(text))

    def count_many(self, texts: list[str]) -> list[int]:
        return [self.count(t) for t in texts]


@functools.lru_cache(maxsize=1)
def reference_counter() -> HFTokenCounter:
    import os

    os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
    from kb.embeddings.specs import REFERENCE_TOKENIZER

    return HFTokenCounter(*REFERENCE_TOKENIZER)
