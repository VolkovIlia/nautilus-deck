import hashlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from deck.web_assets import WebAssets


@pytest.fixture
def root(tmp_path):
    directory = tmp_path / "web/dist"
    (directory / "assets").mkdir(parents=True)
    (tmp_path / "RELEASE").write_text("test")
    manifest = []
    for name in ("index.html", "assets/app.js", "THIRD_PARTY.txt"):
        path = directory / name
        path.write_text(name)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest.append(f"{digest}  web/dist/{name}\n")
    (tmp_path / "WEB-SHA256SUMS").write_text("".join(manifest))
    return tmp_path


def test_only_verified_assets_are_public(root):
    directory = root / "web/dist"
    (directory / "leftover.txt").write_text("leftover")
    (directory / "assets/index.html").write_text("nested")
    app = FastAPI()
    app.mount("/", WebAssets(root))
    with TestClient(app) as client:
        for path in ("/", "/index.html", "/assets/app.js", "/THIRD_PARTY.txt"):
            assert client.get(path).text == (path[1:] or "index.html")
            assert client.head(path).status_code == 200
        (directory / "later.txt").write_text("later")
        for path in ("/later.txt", "/leftover.txt", "/assets/", "/assets/index.html"):
            assert client.get(path).status_code == 404
        (directory / "assets/app.js").write_text("changed")
        assert client.get("/assets/app.js").status_code == 404


def test_release_requires_matching_index_and_no_links(root):
    path = root / "web/dist/index.html"
    path.write_text("changed")
    with pytest.raises(ValueError, match="checksum"):
        WebAssets(root)
    path.rename(path.with_suffix(".old"))
    path.symlink_to("index.old")
    with pytest.raises(ValueError, match="path"):
        WebAssets(root)
    manifest = root / "WEB-SHA256SUMS"
    manifest.write_text("")
    with pytest.raises(ValueError, match="index"):
        WebAssets(root)
    manifest.unlink()
    with pytest.raises(FileNotFoundError):
        WebAssets(root)
