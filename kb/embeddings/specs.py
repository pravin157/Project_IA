"""Registry of candidate embedding models with pinned checkpoints and documented conventions.

Checked against the model cards on 2026-12-16 (Hugging Face `main` revision at that time).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelSpec:
    key: str
    model_id: str
    revision: str
    dimension: int
    max_seq_length: int
    query_prefix: str
    document_prefix: str
    normalize: bool
    license: str
    notes: str


MODEL_SPECS: dict[str, ModelSpec] = {
    "minilm": ModelSpec(
        key="minilm",
        model_id="sentence-transformers/all-MiniLM-L6-v2",
        revision="1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
        dimension=384,
        max_seq_length=256,  # card: inputs longer than 256 word pieces are truncated (trained at 128)
        query_prefix="",
        document_prefix="",
        normalize=True,
        license="apache-2.0",
        notes="Symmetric sentence model, mean pooling + Normalize module; no prefixes.",
    ),
    "bge-small": ModelSpec(
        key="bge-small",
        model_id="BAAI/bge-small-en-v1.5",
        revision="5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
        dimension=384,
        max_seq_length=512,
        # Card: for short query -> passage retrieval add this instruction to queries only.
        query_prefix="Represent this sentence for searching relevant passages: ",
        document_prefix="",
        normalize=True,
        license="mit",
        notes="CLS pooling + Normalize; query instruction recommended for retrieval, none for passages.",
    ),
    "e5-base": ModelSpec(
        key="e5-base",
        model_id="intfloat/e5-base-v2",
        revision="f52bf8ec8c7124536f0efb74aca902b2995e5bcd",
        dimension=768,
        max_seq_length=512,
        query_prefix="query: ",
        document_prefix="passage: ",
        normalize=True,
        license="mit",
        notes="Mean pooling; card requires 'query: ' / 'passage: ' prefixes and normalized embeddings.",
    ),
}

# Fixed reference tokenizer for chunk budgets. All three candidates use the same
# bert-base-uncased WordPiece vocabulary (30,522 tokens), verified in tests.
REFERENCE_TOKENIZER = ("sentence-transformers/all-MiniLM-L6-v2", MODEL_SPECS["minilm"].revision)
