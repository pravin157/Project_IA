"""Pure tests: parser, normalizer, inventory and chunker (no DB, no model)."""
from __future__ import annotations

import pytest

from kb.content import parser as P
from kb.content.chunker import ChunkingConfig, chunk_article, chunk_id_for
from kb.content.inventory import scan
from kb.content.tokens import WordPieceApproxCounter

from .conftest import ARTICLE_A, ARTICLE_B

C = WordPieceApproxCounter()


def test_frontmatter_safe_load_rejects_python_objects():
    evil = "---\ntitle: !!python/object/apply:os.system ['echo pwned']\n---\nbody"
    with pytest.raises(P.FrontmatterError):
        P.parse_frontmatter(evil)


def test_frontmatter_must_be_mapping_and_values_are_json_safe():
    with pytest.raises(P.FrontmatterError):
        P.parse_frontmatter("---\n- a\n- b\n---\nbody")
    fm, body = P.parse_frontmatter("---\ntitle: X\ndate: 2024-01-02\ntags: [a, b]\n---\nhello")
    assert fm == {"title": "X", "date": "2024-01-02", "tags": ["a", "b"]}
    assert body == "hello"


def test_normalizer_removes_duplicate_title_heading_and_bold():
    art = P.parse_article(ARTICLE_A)
    assert art.title == "Convert a Lead"
    assert art.normalized_markdown.count("# Convert a Lead") == 1
    assert "**Convert a Lead**" not in art.normalized_markdown
    assert [h[1] for h in art.headings] == ["Convert a Lead", "Open the Lead Manager", "Mark as Won"]


def test_unicode_is_nfc_and_nbsp_zero_width_removed():
    art = P.parse_article("---\ntitle: Café\n---\n# Café\n\nA b​c text here for words count ok yes")
    assert "Café" in art.normalized_markdown
    assert " " not in art.normalized_markdown and "​" not in art.normalized_markdown


def test_image_extraction_order_offsets_context_and_syntaxes():
    md = ("# T\n\n## Step\n\nClick Save.![](https://h/a.png)Then wait.\n\n<img src=\"https://h/b.jpg\" alt=\"Dialog\">"
          "\n\n![[local shot.png|Shot]]\n")
    refs = P.extract_images(md)
    assert [r.syntax for r in refs] == ["markdown", "html", "obsidian"]
    assert [r.ordinal for r in refs] == [0, 1, 2]
    assert refs[0].target == "https://h/a.png" and md[refs[0].char_offset:].startswith("![](")
    assert refs[1].alt_text == "Dialog" and refs[2].alt_text == "Shot" and refs[2].target == "local shot.png"
    assert refs[0].heading_path == ["T", "Step"]
    assert "Click Save" in refs[0].context_before and "Then wait" in refs[0].context_after


def test_display_text_keeps_steps_tables_and_link_text():
    t = P.to_display_text("1. Click **Won** [here](https://x.y/z)\n| a | b |\n| --- | --- |\n![](https://i/p.png)")
    assert "1. Click Won here" in t and "| a | b |" in t and "[image]" in t and "https://x.y" not in t
    body = P.to_embed_body(t)
    assert "[image]" not in body and "---" not in body


def test_content_hash_depends_on_normalizer_version(monkeypatch):
    h1 = P.content_hash("abc")
    monkeypatch.setattr(P, "NORMALIZER_VERSION", "norm-test")
    assert P.content_hash("abc") != h1


def test_inventory_skips_hidden_and_non_markdown_and_maps_categories(corpus):
    inv = scan(corpus)
    assert sorted(f.article_id for f in inv.files) == ["1001", "1002"]
    reasons = {s["reason"] for s in inv.skipped}
    assert any("hidden" in r for r in reasons) and "not Markdown" in reasons
    a = next(f for f in inv.files if f.article_id == "1002")
    assert a.category_path == ["IntoAEC Help", "Schedule — Plan"] and a.source_url is None
    assert len(inv.manifest_sha256) == 64


def test_inventory_duplicate_id_missing_id_and_malformed_yaml(corpus):
    (corpus / "IntoAEC Help" / "Lead" / "dup-1001.md").write_text(ARTICLE_A, encoding="utf-8")
    (corpus / "IntoAEC Help" / "Lead" / "noid.md").write_text("---\ntitle: x\n---\nbody", encoding="utf-8")
    (corpus / "IntoAEC Help" / "Lead" / "bad-77777777.md").write_text("---\ntitle: [unclosed\n---\nb", encoding="utf-8")
    (corpus / "IntoAEC Help" / "Lead" / "fromname-5555555.md").write_text("---\ntitle: From name\n---\n# From name\n\nSome body text here with enough words to pass.", encoding="utf-8")
    inv = scan(corpus)
    errs = " ".join(e["error"] for e in inv.errors)
    assert "duplicate article_id 1001" in errs and "no article_id" in errs and "invalid YAML" in errs
    assert any(f.article_id == "5555555" for f in inv.files)
    assert any("taken from filename" in w["warning"] for w in inv.warnings)


def test_manifest_changes_when_content_changes(corpus):
    h1 = scan(corpus).manifest_sha256
    p = corpus / "IntoAEC Help" / "Lead" / "Convert a Lead-1001.md"
    p.write_text(p.read_text(encoding="utf-8") + "\nNew line.\n", encoding="utf-8")
    assert scan(corpus).manifest_sha256 != h1


# ------------------------------------------------------------------ chunker

def _chunks(text, **kw):
    art = P.parse_article(text)
    return art, chunk_article("1001", art, ChunkingConfig(**kw), C)


def test_chunks_non_empty_deterministic_and_within_budget():
    art, ch1 = _chunks(ARTICLE_A, target_tokens=40, overlap_tokens=8, min_tokens=10)
    _, ch2 = _chunks(ARTICLE_A, target_tokens=40, overlap_tokens=8, min_tokens=10)
    assert ch1 and [c.chunk_id for c in ch1] == [c.chunk_id for c in ch2]
    assert all(c.chunk_text.strip() and c.embed_text.strip() for c in ch1)
    assert all(c.token_count <= 40 for c in ch1)
    assert len({c.chunk_id for c in ch1}) == len(ch1)
    assert ch1[0].chunk_id == chunk_id_for("1001", art.content_sha256, "hc-v1-t40-o8", 0)


def test_heading_path_and_title_in_embed_text_and_spans_trace_back():
    art, chunks = _chunks(ARTICLE_A, target_tokens=40, overlap_tokens=0, min_tokens=5)
    won = next(c for c in chunks if "Click Won" in c.chunk_text)
    assert won.heading_path == ["Convert a Lead", "Mark as Won"]
    assert won.embed_text.startswith("Convert a Lead\nSection: Mark as Won")
    src = art.normalized_markdown[won.char_start:won.char_end]
    assert "Click **Won**" in src


def test_no_header_variant_embeds_body_only():
    _, chunks = _chunks(ARTICLE_A, target_tokens=40, overlap_tokens=0, min_tokens=5, enrich_header=False)
    assert all(not c.embed_text.startswith("Convert a Lead\nSection") for c in chunks)


def test_every_sentence_is_covered_and_long_sentences_split_not_dropped():
    long_sentence = " ".join(f"word{i}" for i in range(400)) + "."
    text = "---\narticle_id: '9'\ntitle: Long\n---\n# Long\n\n## Part\n\n" + long_sentence + " Short tail sentence here."
    art, chunks = _chunks(text, target_tokens=60, overlap_tokens=10, min_tokens=10)
    joined = " ".join(c.chunk_text for c in chunks)
    for i in (0, 123, 399):
        assert f"word{i}" in joined
    assert "Short tail sentence here." in joined
    assert all(c.token_count <= 60 for c in chunks)


def test_overlap_repeats_whole_units_within_a_section():
    sents = " ".join(f"Sentence number {i} explains a step of the procedure." for i in range(30))
    text = f"---\narticle_id: '9'\ntitle: O\n---\n# O\n\n## S\n\n{sents}"
    _, chunks = _chunks(text, target_tokens=50, overlap_tokens=15, min_tokens=10)
    assert len(chunks) > 2
    for a, b in zip(chunks, chunks[1:]):
        assert b.char_start < a.char_end  # overlapping source spans
        first_b = b.chunk_text.split(". ")[0]
        assert first_b in a.chunk_text


def test_small_sections_merge_instead_of_tiny_chunks_and_tables_kept():
    _, chunks = _chunks(ARTICLE_A, target_tokens=192, overlap_tokens=32, min_tokens=48)
    assert len(chunks) == 1
    assert "| Won | Converted to a client |" in chunks[0].chunk_text


def test_images_are_linked_to_the_chunk_containing_them():
    art, chunks = _chunks(ARTICLE_A, target_tokens=40, overlap_tokens=0, min_tokens=5)
    linked = sorted(o for c in chunks for o in c.image_ordinals)
    assert linked == [0, 1]
    c0 = next(c for c in chunks if 0 in c.image_ordinals)
    assert "Lead Manager" in c0.chunk_text


def test_unicode_article_chunks():
    art = P.parse_article(ARTICLE_B)
    chunks = chunk_article("1002", art, ChunkingConfig(), C)
    assert chunks and "Überblick" in chunks[0].embed_text
