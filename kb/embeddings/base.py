"""Embedding interface, vector validation and profile definitions."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Protocol, Sequence

import numpy as np

from kb.config import validate_profile_id
from kb.embeddings.specs import MODEL_SPECS, ModelSpec


class EmbeddingError(ValueError):
    pass


class Embedder(Protocol):
    spec: ModelSpec

    @property
    def dimension(self) -> int: ...
    def embed_documents(self, texts: Sequence[str]) -> np.ndarray: ...
    def embed_query(self, text: str) -> np.ndarray: ...
    def count_input_tokens(self, texts: Sequence[str], *, query: bool = False) -> list[int]: ...
    def metadata(self) -> dict: ...


def validate_vectors(vecs: np.ndarray, dimension: int) -> np.ndarray:
    arr = np.asarray(vecs, dtype=np.float32)
    if arr.ndim == 1:
        arr = arr[None, :]
    if arr.ndim != 2 or arr.shape[1] != dimension:
        raise EmbeddingError(f"expected (n, {dimension}) vectors, got {arr.shape}")
    if not np.all(np.isfinite(arr)):
        raise EmbeddingError("vector contains NaN or Inf")
    norms = np.linalg.norm(arr, axis=1)
    if np.any(norms <= 1e-12):
        raise EmbeddingError("zero vector")
    return arr


def input_hash(profile_id: str, text: str) -> str:
    """Hash of the exact model input (prefix included) for one profile."""
    return hashlib.sha256(f"{profile_id}\n{text}".encode()).hexdigest()


@dataclass(frozen=True)
class ProfileDef:
    profile_id: str
    model_key: str
    chunking_config_id: str

    @property
    def spec(self) -> ModelSpec:
        return MODEL_SPECS[self.model_key]


def profile_id_for(model_key: str, chunking_config_id: str) -> str:
    """Deterministic profile id, e.g. ``bge-small.5c38ec7c.hc-v1-t192-o32``."""
    spec = MODEL_SPECS[model_key]
    return validate_profile_id(f"{model_key}.{spec.revision[:8]}.{chunking_config_id}")


def parse_profile_id(profile_id: str) -> ProfileDef:
    validate_profile_id(profile_id)
    model_key, rev, cfg = profile_id.split(".", 2)
    if model_key not in MODEL_SPECS or not MODEL_SPECS[model_key].revision.startswith(rev):
        raise EmbeddingError(f"unknown or unpinned model in profile {profile_id}")
    return ProfileDef(profile_id, model_key, cfg)
