"""阶段 5：8010 单端口托管正式构建、SPA 回退与 PWA 资源。"""
from pathlib import Path

import pytest

DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
pytestmark = pytest.mark.skipif(not (DIST / "index.html").is_file(), reason="前端尚未 npm run build")


def test_backend_serves_spa_and_keeps_api_404(client):
    root = client.get("/")
    assert root.status_code == 200 and '<div id="root"></div>' in root.text
    assert "manifest.webmanifest" in root.text
    # 客户端路由刷新也返回同一份 SPA，而不是 404
    deep = client.get("/doc/123")
    assert deep.status_code == 200 and '<div id="root"></div>' in deep.text
    # API 未知地址仍返回 JSON 404，不会被 SPA 吞掉
    missing_api = client.get("/api/definitely-not-exists")
    assert missing_api.status_code == 404 and missing_api.json()["code"] == "NOT_FOUND"
    assert client.get("/assets/not-found.js").status_code == 404


def test_pwa_manifest_icon_and_service_worker_served(client):
    manifest = client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    body = manifest.json()
    assert body["display"] == "standalone" and body["start_url"] == "/"
    sizes = {(i["src"], i["sizes"]) for i in body["icons"]}
    assert ("/icons/icon-192.png", "192x192") in sizes
    assert ("/icons/icon-512.png", "512x512") in sizes
    for item in body["icons"]:
        icon = client.get(item["src"])
        assert icon.status_code == 200 and icon.content.startswith(b"\x89PNG\r\n\x1a\n")
    sw = client.get("/sw.js")
    assert sw.status_code == 200 and "SHELL_CACHE" in sw.text and "skipWaiting" in sw.text
    assert sw.headers.get("cache-control") == "no-cache"
    assert client.get("/favicon.svg").status_code == 200
