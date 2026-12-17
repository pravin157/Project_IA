"""Freshdesk sync (converter, crawl, change plan, archive safety) and the loopback service (auth, validation).

No network: the portal is replaced by canned HTML pages.
"""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from kb.sync import freshdesk as F

PORTAL = "https://example.freshdesk.com"


def body(html: str):
    return BeautifulSoup(f'<div class="fw-content fw-content--single-article">{html}</div>', "html.parser").div


# ------------------------------------------------------------------------------------- converter
def test_callouts_follow_original_export_rules():
    md = F.html_to_markdown(body(
        '<p>Intro</p>'
        '<div class="note" style="border-left: 4px solid rgb(245, 197, 24)"><strong>Tip:</strong> Use filters.</div>'
        '<div class="note" style="border-left: 4px solid rgb(154, 163, 173)"><strong>Note:</strong> Grey box.</div>'
        '<div class="warning" style="border-left: 4px solid rgb(229, 115, 115)"><strong>Important:</strong> Permanent.</div>'))
    assert "> [!TIP]\n> **Tip:** Use filters." in md
    assert "> [!NOTE]\n> **Note:** Grey box." in md
    assert "> [!WARNING]\n> **Important:** Permanent." in md


def test_image_inside_heading_is_hoisted_and_empty_headings_dropped():
    md = F.html_to_markdown(body('<h3><img src="https://cdn.example/a.png">Area &amp; Skills</h3><h2> </h2><p>x</p>'))
    assert md == "![](https://cdn.example/a.png)\n\n### Area & Skills\n\nx"


def test_invalid_nesting_kept_like_original_parser():
    md = F.html_to_markdown(body('<h2><p><img src="https://cdn.example/b.png"></p>Perfect It</h2>'))
    assert md == "![](https://cdn.example/b.png)\n\n## Perfect It"


@pytest.mark.parametrize("src,expected", [
    ("https://www.youtube.com/embed/ylP8wj2i0NI??list=PL1&wmode=opaque", "https://www.youtube.com/watch?v=ylP8wj2i0NI"),
    ("https://www.youtube.com/embed/CyR11nwXHME?&list=PLx&index=5&wmode=opaque",
     "https://www.youtube.com/watch?v=CyR11nwXHME&list=PLx"),
    ("https://www.youtube.com/embed/Cgsmq-jlvtU?&t=1s", "https://www.youtube.com/watch?v=Cgsmq-jlvtU"),
    ("javascript:alert(1)", None),
])
def test_video_urls(src, expected):
    assert F.video_url(src) == expected


def test_video_embed_becomes_own_line_and_link_wrapper_removed():
    md = F.html_to_markdown(body(
        '<p><strong>Watch:</strong><br><span><iframe src="https://www.youtube.com/embed/abcdefghijk?&list=L1"></iframe></span></p>'
        '<p><a href="https://youtu.be/x"><iframe src="https://www.youtube.com/embed/zzzzzzzzzzz"></iframe></a></p>'))
    assert "https://www.youtube.com/watch?v=abcdefghijk&list=L1" in md
    assert "https://www.youtube.com/watch?v=zzzzzzzzzzz" in md
    assert "[" not in md.replace("**Watch:**", "")


def test_scripts_never_reach_markdown():
    md = F.html_to_markdown(body("<p>ok</p><script>alert('x')</script>"))
    assert "alert" not in md


def test_placeholder_link_keeps_label_and_heading_link_stays_clickable():
    md = F.html_to_markdown(body('<p><a href="#"><strong>Approval Flow</strong></a> '
                                 'and <a href="#steps">steps</a></p>'))
    assert md == "**Approval Flow** and [steps](#steps)"


def test_file_naming_matches_existing_corpus():
    a = F.RemoteArticle("1060000097102", "How to Convert a Lead into a Client?", "Lead to client", "IntoAEC Help",
                        f"{PORTAL}/en/support/solutions/articles/1060000097102-x", None, "# T")
    assert F.relative_path_for(a).as_posix() == \
        "IntoAEC Help/Lead to client/How to Convert a Lead into a Client--1060000097102.md"
    long = F.RemoteArticle("1", "My organization-company info, bussiness info, social media, E-signature", "F", "G",
                           "u", None, "# T")
    assert F.relative_path_for(long).name == \
        "My organization-company info, bussiness info, social media, E-signatur-1.md"
    assert F.safe_name('a<b>:c"d/e\\f|g?h*') == "a-b--c-d-e-f-g-h-"


def test_rendered_file_round_trips_frontmatter():
    a = F.RemoteArticle("42", "Title: with colon", "Folder", "Group", f"{PORTAL}/x", None, "# Title: with colon\n\nBody")
    text = F.render_file(a)
    assert text.startswith("---\narticle_id: '42'\ncategory: Folder\n")
    import yaml

    assert yaml.safe_load(text.split("---\n")[1])["title"] == "Title: with colon"


def test_portal_must_be_https_freshdesk_root():
    assert F.validate_portal("https://intoaecorg.freshdesk.com/") == "https://intoaecorg.freshdesk.com"
    for bad in ("http://intoaecorg.freshdesk.com", "https://evil.example.com", "https://a.freshdesk.com/path",
                "https://a.freshdesk.com?x=1"):
        with pytest.raises(F.SyncError):
            F.validate_portal(bad)


# ---------------------------------------------------------------------------------------- crawl
INDEX = '<h2><a href="/en/support/solutions/11">General (2)</a></h2>'
CATEGORY = ('<h3 class="fw-folder-title"><a href="/en/support/solutions/folders/21"><span>Start (2)</span></a></h3>')
FOLDER_P1 = ('<main><a href="/en/support/solutions/articles/1060000000101-login">Login</a></main>'
             '<ul class="pagination"><li><a class="page-link" href="/en/support/solutions/folders/21/page/2?url_locale=en">Next &gt;</a></li></ul>')
FOLDER_P2 = '<main><a href="/en/support/solutions/articles/1060000000102-sso">SSO</a></main>'


def article_page(title, text):
    return (f'<h1 class="fw-page-title">{title}</h1><p>Created by X, Modified on Mon, 1 Dec at 9:00 AM by X</p>'
            f'<div class="fw-content fw-content--single-article"><p>{text}</p><script>x()</script></div>')


class FakeClient(F.PortalClient):
    def __init__(self, pages, fail=()):
        super().__init__(PORTAL, delay_s=0)
        self.pages, self.fail = pages, set(fail)

    def get(self, path):
        self.requests += 1
        if path in self.fail:
            raise F.SyncError(f"HTTP 429 for {path}")
        return self.pages[path]


def site(**over):
    pages = {"/en/support/solutions": INDEX, "/en/support/solutions/11": CATEGORY,
             "/en/support/solutions/folders/21": FOLDER_P1, "/en/support/solutions/folders/21/page/2": FOLDER_P2,
             "/en/support/solutions/articles/1060000000101-login": article_page("Login", "Sign in."),
             "/en/support/solutions/articles/1060000000102-sso": article_page("SSO", "Use Google.")}
    pages.update(over)
    return pages


def test_crawl_follows_pagination_and_parses_articles():
    arts, errors, complete = F.crawl(FakeClient(site()))
    assert complete and not errors
    assert [(a.article_id, a.title, a.category, a.parent_category) for a in arts] == \
        [("1060000000101", "Login", "Start", "General"), ("1060000000102", "SSO", "Start", "General")]
    assert arts[0].modified == "Mon, 1 Dec at 9:00 AM"
    assert arts[0].body_markdown == "# Login\n\nSign in."
    assert arts[0].source_url == f"{PORTAL}/en/support/solutions/articles/1060000000101-login"


def test_crawl_reports_missing_articles_as_incomplete():
    arts, errors, complete = F.crawl(FakeClient(site(), fail={"/en/support/solutions/articles/1060000000102-sso"}))
    assert not complete and len(arts) == 1 and any("429" in e for e in errors)


# ------------------------------------------------------------------------------------ plan/apply
def _sync(tmp_path, pages, fail=(), dry_run=False):
    return F.sync(tmp_path / "content", tmp_path / "archive", PORTAL, dry_run=dry_run,
                  client=FakeClient(pages, fail))


def test_first_sync_adds_then_second_is_idempotent(tmp_path):
    (tmp_path / "content").mkdir()
    r1 = _sync(tmp_path, site())
    assert r1.status == "completed" and r1.counts["added"] == 2
    f = tmp_path / "content" / "General" / "Start" / "Login-1060000000101.md"
    assert f.read_text(encoding="utf-8").endswith("# Login\n\nSign in.")
    r2 = _sync(tmp_path, site())
    assert r2.counts == {"added": 0, "updated": 0, "moved": 0, "archived": 0, "unchanged": 2}


def test_whitespace_only_difference_is_not_a_change(tmp_path):
    (tmp_path / "content").mkdir()
    _sync(tmp_path, site())
    f = tmp_path / "content" / "General" / "Start" / "Login-1060000000101.md"
    f.write_text(f.read_text(encoding="utf-8") + "\n\n", encoding="utf-8")
    before = f.read_bytes()
    r = _sync(tmp_path, site())
    assert r.counts["updated"] == 0 and f.read_bytes() == before


def test_update_rename_and_archive(tmp_path):
    (tmp_path / "content").mkdir()
    _sync(tmp_path, site())
    pages = site(**{"/en/support/solutions/folders/21/page/2": "<main></main>",
                    "/en/support/solutions/11": CATEGORY.replace("(2)", "(1)"),
                    "/en/support/solutions/articles/1060000000101-login": article_page("Log in", "Sign in now.")})
    # 1 of 2 articles disappears (folder now advertises 1): within the minimum of 3 -> archived
    r = _sync(tmp_path, pages)
    kinds = {c.kind: c for c in r.changes}
    assert set(kinds) == {"updated", "archived"}
    assert kinds["updated"].old_path == "General/Start/Login-1060000000101.md"
    content = tmp_path / "content"
    assert (content / "General" / "Start" / "Log in-1060000000101.md").exists()
    assert not (content / "General" / "Start" / "Login-1060000000101.md").exists()
    assert not (content / "General" / "Start" / "SSO-1060000000102.md").exists()
    archived = {p.relative_to(tmp_path / "archive").parts[1:] for p in (tmp_path / "archive").rglob("*.md")}
    # nothing is lost: the old version of the updated article and the removed article are both kept
    assert archived == {("replaced", "General", "Start", "Login-1060000000101.md"),
                        ("removed", "General", "Start", "SSO-1060000000102.md")}


def test_folder_count_mismatch_blocks_archiving(tmp_path):
    (tmp_path / "content").mkdir()
    _sync(tmp_path, site())
    r = _sync(tmp_path, site(**{"/en/support/solutions/folders/21/page/2": "<main></main>"}))
    assert not r.complete_crawl and r.counts["archived"] == 0
    assert any("listed 1 of 2" in e for e in r.errors)


def test_incomplete_crawl_never_archives(tmp_path):
    (tmp_path / "content").mkdir()
    _sync(tmp_path, site())
    r = _sync(tmp_path, site(), fail={"/en/support/solutions/articles/1060000000102-sso"})
    assert r.status == "completed_with_errors"
    assert r.counts["archived"] == 0
    assert (tmp_path / "content" / "General" / "Start" / "SSO-1060000000102.md").exists()


def test_mass_disappearance_is_refused(tmp_path):
    content = tmp_path / "content" / "G" / "F"
    content.mkdir(parents=True)
    for i in range(10):
        (content / f"A-{900 + i}.md").write_text(f"---\narticle_id: '{900 + i}'\ntitle: A\n---\n\n# A", encoding="utf-8")
    r = _sync(tmp_path, site())
    assert r.counts["archived"] == 0 and any("safety" in e for e in r.errors)
    assert len(list(content.glob("*.md"))) == 10


def test_dry_run_writes_nothing(tmp_path):
    (tmp_path / "content").mkdir()
    r = _sync(tmp_path, site(), dry_run=True)
    assert r.status == "dry_run" and r.counts["added"] == 2
    assert not list((tmp_path / "content").rglob("*.md"))


def test_empty_portal_fails_without_changes(tmp_path):
    (tmp_path / "content").mkdir()
    r = _sync(tmp_path, site(**{"/en/support/solutions": "<p>maintenance</p>"}))
    assert r.status == "failed" and not r.changes


# --------------------------------------------------------------------------------------- service
@pytest.fixture()
def service(tmp_path):
    from kb.config import load_settings
    from kb.service import build_server

    s = load_settings()
    import dataclasses

    s = dataclasses.replace(s, service_token="t" * 32, image_storage_root=tmp_path / "images",
                            content_root=tmp_path / "content")
    httpd = build_server(s, port=0, load_engine=False)
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def _req(url, token=None, data=None):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"X-KB-Token": token} if token else {})
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_service_requires_token(service):
    assert _req(f"{service}/health")[0] == 401
    assert _req(f"{service}/health", "wrong" * 8)[0] == 401
    code, body = _req(f"{service}/health", "t" * 32)
    assert code == 200 and body["ok"] is True and body["searchReady"] is False


def test_service_rejects_bad_requests(service):
    tok = "t" * 32
    assert _req(f"{service}/search", tok, {"query": "x"})[0] == 503  # no engine loaded in this test
    assert _req(f"{service}/images/../../.env.kb", tok)[0] == 404
    assert _req(f"{service}/nope", tok)[0] == 404
    code, body = _req(f"{service}/sync", tok)
    assert code == 200 and body["running"] is False


def test_service_refuses_weak_token_and_remote_bind():
    import dataclasses

    from kb.config import load_settings
    from kb.service import build_server

    s = load_settings()
    with pytest.raises(SystemExit):
        build_server(dataclasses.replace(s, service_token="short"), port=0, load_engine=False)
    with pytest.raises(ValueError):
        build_server(dataclasses.replace(s, service_token="t" * 32), host="0.0.0.0", port=0, load_engine=False)


def test_settings_repr_hides_service_token():
    import dataclasses

    from kb.config import load_settings

    s = dataclasses.replace(load_settings(), service_token="supersecret-token-value-123456")
    assert "supersecret" not in repr(s)


def test_result_snippets_are_clean():
    from kb.service import clean_snippet

    assert clean_snippet("Confirm the Conversion A pop-up: * Click **Yes**. [image] * Done", "Confirm the Conversion") \
        == "A pop-up: Click Yes. Done"
    assert clean_snippet("Plain text with 3-4 items", "Other") == "Plain text with 3-4 items"
