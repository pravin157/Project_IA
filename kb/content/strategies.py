"""Alternative ways to cut an article into chunks, for comparison with the heading-aware default (``hc-v1``).

Every strategy returns the same groups of units as ``chunker._pack``, so titles, heading paths, source
spans, image links and token limits work the same way and only the cut points differ:

* ``fixed-v1``     windows of N tokens over the running text, blind to structure
* ``para-v1``      whole paragraphs, list items and table rows packed up to N tokens, across headings
* ``section-v1``   one chunk per heading section; a section longer than N tokens is split
* ``sentence-v1``  small groups of whole sentences within a section
* ``semantic-v1``  cuts where the meaning of neighbouring sentences changes most (needs an embedding model)

Select one with its config id, for example ``fixed-v1-t192-o32``.
"""
from __future__ import annotations

import re
from dataclasses import replace
from typing import Callable, Sequence

import numpy as np

from kb.content.chunker import (_SENTENCE_END, ChunkingConfig, Unit, _blocks, _pack, _split_block, _unit_tokens,
                                build_units)
from kb.content.parser import to_display_text, to_embed_body
from kb.content.tokens import TokenCounter

Embed = Callable[[Sequence[str]], np.ndarray]  # texts -> unit-length vectors
NEVER = 10 ** 9
SEMANTIC_PERCENTILE = 80
# Links and images stay whole: half a link is not text.
_WORD = re.compile(r"(?:!?\[[^\]\n]*\]\([^)\s]*\)|\S)+")


def _sentences(md: str, cfg: ChunkingConfig, counter: TokenCounter) -> list[Unit]:
    units: list[Unit] = []
    for start, end, kind in _blocks(md):
        if kind == "heading":
            units.append(Unit(start, end, kind, max(1, _unit_tokens(md, start, end, counter))))
            continue
        at = start
        for m in [*_SENTENCE_END.finditer(md, start, end), None]:
            stop = m.start() if m else end
            if md[at:stop].strip() and (tokens := _unit_tokens(md, at, stop, counter)):
                units += ([Unit(at, stop, "text", tokens)] if tokens <= cfg.target_tokens
                          else _split_block(md, at, stop, cfg.target_tokens, counter))
            at = m.end() if m else end
    return units


def _fixed(md: str, cfg: ChunkingConfig, counter: TokenCounter) -> list[list[Unit]]:
    words = [m.span() for m in _WORD.finditer(md)]

    def tokens(i: int, j: int) -> int:
        return _unit_tokens(md, words[i][0], words[j - 1][1], counter)

    groups: list[list[Unit]] = []
    first = 0
    while first < len(words):
        lo, hi = first + 1, min(len(words), first + 3 * cfg.target_tokens)
        while lo < hi:  # largest window that fits
            mid = (lo + hi + 1) // 2
            lo, hi = (mid, hi) if tokens(first, mid) <= cfg.target_tokens else (lo, mid - 1)
        if n := tokens(first, lo):
            groups.append([Unit(words[first][0], words[lo - 1][1], "text", n)])
        if lo >= len(words):
            break
        back = lo
        while back - 1 > first and tokens(back - 1, lo) <= cfg.overlap_tokens:
            back -= 1
        first = back
    return groups


def _semantic(md: str, cfg: ChunkingConfig, counter: TokenCounter, embed: Embed | None) -> list[list[Unit]]:
    if embed is None:
        raise ValueError("semantic-v1 needs an embedding model; it is only available in the chunking comparison")
    units = _sentences(md, cfg, counter)
    if len(units) < 3:
        return _pack(units, replace(cfg, min_tokens=NEVER))
    def text(part: list[Unit]) -> str:
        return " ".join(to_embed_body(to_display_text(md[u.start:u.end])) for u in part)

    # Each sentence is compared together with its neighbours, so one short sentence does not cause a cut.
    around = [units[max(0, i - 1):i + 2] for i in range(len(units))]
    vectors = embed([text(a if sum(u.tokens for u in a) <= cfg.target_tokens else [u]) for a, u in zip(around, units)])
    distance = 1 - np.sum(vectors[:-1] * vectors[1:], axis=1)
    cuts = {i + 1 for i in np.flatnonzero(distance > np.percentile(distance, SEMANTIC_PERCENTILE))}
    groups: list[list[Unit]] = []
    part: list[Unit] = []
    for i, u in enumerate(units):
        if i in cuts and sum(x.tokens for x in part) >= cfg.min_tokens:
            groups += _pack(part, replace(cfg, min_tokens=NEVER))
            part = []
        part.append(u)
    groups += _pack(part, replace(cfg, min_tokens=NEVER))
    return groups


def group_units(md: str, cfg: ChunkingConfig, counter: TokenCounter, embed: Embed | None = None) -> list[list[Unit]]:
    if cfg.version == "fixed-v1":
        return _fixed(md, cfg, counter)
    if cfg.version == "para-v1":
        return _pack(build_units(md, cfg, counter), replace(cfg, min_tokens=NEVER))
    if cfg.version == "section-v1":
        return _pack(build_units(md, cfg, counter), replace(cfg, min_tokens=1))
    if cfg.version == "sentence-v1":
        return _pack(_sentences(md, cfg, counter), replace(cfg, min_tokens=1))
    if cfg.version == "semantic-v1":
        return _semantic(md, cfg, counter, embed)
    raise ValueError(f"unknown chunking strategy {cfg.version!r}")
