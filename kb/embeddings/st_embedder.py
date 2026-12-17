"""sentence-transformers adapter (local, CPU by default, pinned revision, no remote code)."""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Sequence

import numpy as np

from kb.embeddings.base import EmbeddingError, validate_vectors
from kb.embeddings.specs import MODEL_SPECS, ModelSpec

log = logging.getLogger(__name__)
MAX_QUERY_CHARS = 2000


class SentenceTransformerEmbedder:
    def __init__(self, model_key: str, device: str = "cpu", batch_size: int = 32):
        if model_key not in MODEL_SPECS:
            raise EmbeddingError(f"unknown model key {model_key}")
        import torch
        from sentence_transformers import SentenceTransformer

        self.spec: ModelSpec = MODEL_SPECS[model_key]
        self.device = device
        self.batch_size = batch_size
        torch.manual_seed(0)
        t0 = time.perf_counter()
        try:
            self.model = SentenceTransformer(
                self.spec.model_id,
                revision=self.spec.revision,
                device=device,
                trust_remote_code=False,
            )
        except Exception as exc:
            raise EmbeddingError(
                f"cannot load {self.spec.model_id}@{self.spec.revision[:8]}: {exc.__class__.__name__}: "
                f"{str(exc).splitlines()[0][:200] if str(exc) else ''}"
            ) from None
        self.load_seconds = time.perf_counter() - t0
        self.model.eval()
        self.model.max_seq_length = self.spec.max_seq_length
        get_dim = getattr(self.model, "get_embedding_dimension", None) or self.model.get_sentence_embedding_dimension
        actual = get_dim()
        if actual != self.spec.dimension:
            raise EmbeddingError(f"{self.spec.model_id} has dimension {actual}, expected {self.spec.dimension}")
        self.tokenizer = self.model.tokenizer

    @property
    def dimension(self) -> int:
        return self.spec.dimension

    def _encode(self, texts: list[str]) -> np.ndarray:
        import torch

        with torch.inference_mode():
            vecs = self.model.encode(
                texts,
                batch_size=self.batch_size,
                normalize_embeddings=self.spec.normalize,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        return validate_vectors(vecs, self.dimension)

    def count_input_tokens(self, texts: Sequence[str], *, query: bool = False) -> list[int]:
        """Token count of the exact model input, INCLUDING prefix and special tokens."""
        prefix = self.spec.query_prefix if query else self.spec.document_prefix
        enc = self.tokenizer([prefix + t for t in texts], add_special_tokens=True, truncation=False)
        return [len(x) for x in enc["input_ids"]]

    def doc_inputs(self, texts: Sequence[str]) -> list[str]:
        return [self.spec.document_prefix + t for t in texts]

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        texts = list(texts)
        if not texts:
            return np.zeros((0, self.dimension), dtype=np.float32)
        if any(not isinstance(t, str) or not t.strip() for t in texts):
            raise EmbeddingError("empty document text")
        lengths = self.count_input_tokens(texts)
        over = [i for i, n in enumerate(lengths) if n > self.spec.max_seq_length]
        if over:
            raise EmbeddingError(
                f"{len(over)} document input(s) exceed {self.spec.max_seq_length} tokens for "
                f"{self.spec.model_id} (max {max(lengths)}); refusing to truncate silently"
            )
        return self._encode(self.doc_inputs(texts))

    def embed_query(self, text: str) -> np.ndarray:
        if not isinstance(text, str) or not text.strip():
            raise EmbeddingError("query is empty")
        text = " ".join(text.split())
        if len(text) > MAX_QUERY_CHARS:
            raise EmbeddingError(f"query longer than {MAX_QUERY_CHARS} characters")
        n = self.count_input_tokens([text], query=True)[0]
        if n > self.spec.max_seq_length:
            raise EmbeddingError(f"query is {n} tokens; limit is {self.spec.max_seq_length}")
        return self._encode([self.spec.query_prefix + text])[0]

    def metadata(self) -> dict:
        import sentence_transformers
        import torch
        import transformers

        cache = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub"
        size = 0
        repo_dir = cache / ("models--" + self.spec.model_id.replace("/", "--"))
        for p in repo_dir.rglob("*"):
            if p.is_file() and p.suffix in (".safetensors", ".bin") and "onnx" not in p.parts:
                size = max(size, p.stat().st_size)
        return {
            "provider": "sentence-transformers",
            "model_id": self.spec.model_id,
            "model_revision": self.spec.revision,
            "dimension": self.dimension,
            "max_seq_length": self.spec.max_seq_length,
            "query_prefix": self.spec.query_prefix,
            "document_prefix": self.spec.document_prefix,
            "normalize": self.spec.normalize,
            "device": self.device,
            "load_seconds": round(self.load_seconds, 3),
            "weights_bytes": size,
            "software": {
                "sentence_transformers": sentence_transformers.__version__,
                "transformers": transformers.__version__,
                "torch": torch.__version__,
            },
        }
