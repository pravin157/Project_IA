"""Pure tests: image validation, storage provider confinement, URL allowlist, local server."""
from __future__ import annotations

import io
import threading
import urllib.error
import urllib.request

import pytest
from PIL import Image

from kb.storage import images as I
from kb.storage.provider import LocalStorageProvider, StorageError, storage_key_for

from .conftest import png_bytes

ALLOW = ("s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/",)
GOOD_URL = "https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1/original/a.png?1"


def _img(fmt):
    buf = io.BytesIO()
    Image.new("RGB", (5, 4), (1, 2, 3)).save(buf, fmt)
    return buf.getvalue()


@pytest.mark.parametrize("fmt,ext,mime", [("PNG", "png", "image/png"), ("JPEG", "jpg", "image/jpeg"),
                                          ("GIF", "gif", "image/gif"), ("WEBP", "webp", "image/webp")])
def test_validate_supported_types(fmt, ext, mime):
    assert I.validate_image(_img(fmt)) == (ext, mime, 5, 4)


@pytest.mark.parametrize("data,msg", [
    (b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", "SVG"),
    (b"<?xml version='1.0'?><svg/>", "SVG"),
    (b"MZ\x90\x00 not an image", "unsupported"),
    (b"", "empty"),
    (b"\x89PNG\r\n\x1a\n" + b"\x00" * 20, "cannot decode"),
])
def test_reject_dangerous_or_corrupt(data, msg):
    with pytest.raises(I.ImageRejected, match=msg):
        I.validate_image(data)


def test_reject_oversized_dimensions(monkeypatch):
    monkeypatch.setattr(I, "MAX_SIDE", 4)
    with pytest.raises(I.ImageRejected, match="dimensions"):
        I.validate_image(_img("PNG"))


def test_store_bytes_dedupes_atomically_and_verifies(tmp_path):
    prov = LocalStorageProvider(tmp_path / "images")
    a = I.store_bytes(prov, png_bytes())
    b = I.store_bytes(prov, png_bytes())
    assert a == b and a.storage_key == storage_key_for(a.sha256, "png")
    assert prov.verify(a.storage_key, a.sha256)
    files = list((tmp_path / "images").rglob("*"))
    assert [f.name for f in files if f.is_file()] == [f"{a.sha256}.png"]  # no temp files left
    # corrupted file on disk is detected and rewritten
    prov.resolve(a.storage_key).write_bytes(b"tampered")
    assert not prov.verify(a.storage_key, a.sha256)
    I.store_bytes(prov, png_bytes())
    assert prov.verify(a.storage_key, a.sha256)


@pytest.mark.parametrize("key", ["../etc/passwd", "images/../../x.png", "images/ab/" + "0" * 64 + ".svg",
                                 "images/zz/" + "0" * 64 + ".png", "/abs/path.png", "images\\ab\\x.png"])
def test_storage_keys_are_confined(tmp_path, key):
    prov = LocalStorageProvider(tmp_path / "images")
    with pytest.raises(StorageError):
        prov.resolve(key)


def test_url_mapping_disabled_vs_enabled(tmp_path):
    key = storage_key_for("ab" + "c" * 62, "png")
    assert LocalStorageProvider(tmp_path, "http://127.0.0.1:8000/images").url(key) is None
    url = LocalStorageProvider(tmp_path, "http://127.0.0.1:8000/images", url_enabled=True).url(key)
    assert url == f"http://127.0.0.1:8000/images/ab/{'ab' + 'c' * 62}.png"


@pytest.mark.parametrize("url,ok", [
    (GOOD_URL, True),
    (GOOD_URL.replace("https", "http"), False),
    ("https://evil.example.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/x.png", False),
    ("https://user:pw@s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/x.png", False),
    ("https://s3-ap-south-1.amazonaws.com:8443/ind-cdn.freshdesk.com/data/helpdesk/attachments/x.png", False),
    ("https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/../../other/x.png", False),
    ("https://s3-ap-south-1.amazonaws.com/other-bucket/x.png", False),
    ("http://127.0.0.1:5432/", False),
    ("file:///C:/Windows/win.ini", False),
])
def test_fetch_allowlist(url, ok):
    assert I.is_allowed_url(url, ALLOW) is ok


def test_fetch_refuses_disallowed_without_network():
    with pytest.raises(I.ImageRejected, match="allowlist"):
        I.fetch_url("https://evil.example.com/x.png", ALLOW)


class _Resp:
    def __init__(self, status, body=b"", headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def iter_content(self, n):
        yield self._body


class _Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kw):
        assert kw["allow_redirects"] is False and kw["stream"] is True and kw["timeout"]
        self.calls.append(url)
        return self.responses.pop(0)


def test_fetch_does_not_follow_redirects_and_retries_transient(monkeypatch):
    monkeypatch.setattr(I.time, "sleep", lambda s: None)
    with pytest.raises(I.ImageRejected, match="redirect"):
        I.fetch_url(GOOD_URL, ALLOW, _Session([_Resp(302, headers={"Location": "http://169.254.169.254/"})]))
    sess = _Session([_Resp(503), _Resp(200, png_bytes())])
    assert I.fetch_url(GOOD_URL, ALLOW, sess) == png_bytes() and len(sess.calls) == 2
    with pytest.raises(I.ImageRejected, match="too large"):
        I.fetch_url(GOOD_URL, ALLOW, _Session([_Resp(200, b"x", {"Content-Length": str(10**9)})]))


def test_resolve_local_rejects_traversal(tmp_path):
    root = tmp_path / "root"
    (root / "a").mkdir(parents=True)
    (root / "a" / "ok.png").write_bytes(png_bytes())
    (tmp_path / "secret.png").write_bytes(png_bytes())
    assert I.resolve_local("ok.png", root / "a", [root]).name == "ok.png"
    for bad in ("../../secret.png", "C:/Windows/x.png", "/etc/passwd"):
        with pytest.raises(I.ImageRejected):
            I.resolve_local(bad, root / "a", [root])


def test_description_is_context_derived_and_flagged_for_review():
    d, review = I.describe("Convert a Lead", ["Convert a Lead", "Mark as Won"], None, "Click Won.", "Confirm.")
    assert review is True
    assert 'section "Mark as Won"' in d and "not visually verified" in d and "Click Won." in d


def test_local_image_server_serves_only_valid_keys(tmp_path):
    from kb.server import serve

    prov = LocalStorageProvider(tmp_path / "images")
    s = I.store_bytes(prov, png_bytes())
    httpd = serve(prov, "127.0.0.1", 0)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(f"{base}/images/{s.storage_key[len('images/'):]}") as r:
            assert r.status == 200 and r.headers["Content-Type"] == "image/png" and r.read() == png_bytes()
        for bad in ("/images/../.env.kb", "/images/ab/x.png", "/", "/images/" + s.storage_key[7:9] + "/" + "0" * 64 + ".png"):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(base + bad)
            assert e.value.code == 404
    finally:
        httpd.shutdown()
    with pytest.raises(ValueError):
        serve(prov, "0.0.0.0", 0)


def test_concurrent_store_of_identical_bytes_is_safe(tmp_path):
    import concurrent.futures as cf

    prov = LocalStorageProvider(tmp_path / "images")
    data = png_bytes(color=(9, 9, 9))
    with cf.ThreadPoolExecutor(16) as pool:
        results = list(pool.map(lambda _: I.store_bytes(prov, data), range(64)))
    assert len({r.sha256 for r in results}) == 1 and prov.verify(results[0].storage_key, results[0].sha256)
    assert len([f for f in (tmp_path / "images").rglob("*") if f.is_file()]) == 1
