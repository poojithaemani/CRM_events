"""Serving the built frontend next to the API, against a fake build in a temporary directory."""

from __future__ import annotations

import dataclasses
import json

import pytest
from fastapi.testclient import TestClient

from app.config import REPO_ROOT, Settings
from app.main import create_app

MARKER = "SPA-MARKER"


@pytest.fixture(scope="module")
def dist(tmp_path_factory):
    root = tmp_path_factory.mktemp("dist")
    (root / "index.html").write_text(f'<!doctype html><div id="root"></div><!-- {MARKER} -->', encoding="utf-8")
    (root / "assets").mkdir()
    (root / "assets" / "app.js").write_text("console.log('app');", encoding="utf-8")
    (root / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    return root


@pytest.fixture(scope="module")
def client(dist):
    with TestClient(create_app(dataclasses.replace(Settings.from_env({}), frontend_dist=dist))) as c:
        yield c


@pytest.mark.parametrize("path", ["/", "/?meeting=mtg_x", "/some/deep/path"])
def test_app_paths_get_the_spa(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert MARKER in response.text
    assert response.headers["cache-control"] == "no-cache"


def test_assets_and_root_files_are_served(client):
    script = client.get("/assets/app.js")
    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]
    assert client.get("/assets/nope.js").status_code == 404
    favicon = client.get("/favicon.svg")
    assert favicon.status_code == 200 and favicon.text.startswith("<svg")


def test_api_is_not_shadowed(client):
    health = client.get("/api/health")
    assert health.status_code == 200 and health.json()["meetings"] == 24
    for path in ("/api/nope", "/api", "/api/meetings/x/y"):
        response = client.get(path)
        assert response.status_code == 404, path
        assert response.json() == {"detail": "Not Found"}, path


def test_docs_and_schema_are_not_shadowed(client):
    docs = client.get("/docs")
    assert docs.status_code == 200 and "swagger" in docs.text.lower()
    schema = client.get("/openapi.json")
    assert schema.status_code == 200
    committed = REPO_ROOT / "frontend" / "openapi.json"  # kept current by test_openapi_snapshot.py
    assert schema.json() == json.loads(committed.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "path",
    ["/..%2f..%2fpyproject.toml", "/%2e%2e/%2e%2e/pyproject.toml", "/..%2f..%2f..%2fbackend%2fpyproject.toml",
     "/assets/..%2f..%2fpyproject.toml"],
)
def test_paths_cannot_escape_the_build(client, path):
    response = client.get(path)
    assert "[project]" not in response.text
    assert response.status_code == 404 or MARKER in response.text


def test_without_a_build_root_redirects_to_docs(tmp_path):
    settings = dataclasses.replace(Settings.from_env({}), frontend_dist=tmp_path)  # a directory with no index.html
    with TestClient(create_app(settings, sync_on_startup=False)) as c:
        response = c.get("/", follow_redirects=False)
        assert (response.status_code, response.headers["location"]) == (307, "/docs")
