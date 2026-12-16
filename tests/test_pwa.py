from io import BytesIO

from fastapi.testclient import TestClient
from PIL import Image

from barcal import __version__
from barcal.main import create_app


def test_install_metadata_and_png_icons(tmp_path):
    with TestClient(create_app(tmp_path / "test.db")) as client:
        page = client.get("/")
        assert page.headers["cache-control"] == "no-store"
        assert 'rel="manifest" href="/manifest.webmanifest"' in page.text
        assert 'rel="apple-touch-icon" sizes="180x180" href="/static/icon-180.png"' in page.text
        assert "viewport-fit=cover" in page.text
        assert '<script type="module" src="/static/app.js' in page.text
        for asset in ["pwa.js", "app.js", "style.css"]:
            url = f"/static/{asset}?v={__version__}"
            assert url in page.text
            assert client.get(url).status_code == 200

        for module in ["api", "ui", "auth", "scanner", "nutrition", "goals"]:
            response = client.get(f"/static/{module}.js")
            assert response.status_code == 200
            assert "javascript" in response.headers["content-type"]

        response = client.get("/manifest.webmanifest")
        assert response.headers["content-type"].startswith("application/manifest+json")
        manifest = response.json()
        assert manifest["id"] == manifest["scope"] == manifest["start_url"] == "/"
        assert manifest["display"] == "standalone"
        icons = {icon["sizes"]: icon["src"] for icon in manifest["icons"]}
        assert {"192x192", "512x512"} <= icons.keys()
        icons["180x180"] = "/static/icon-180.png"
        for dimensions, url in icons.items():
            icon = client.get(url)
            assert icon.headers["content-type"] == "image/png"
            with Image.open(BytesIO(icon.content)) as image:
                assert image.format == "PNG"
                assert image.size == tuple(map(int, dimensions.split("x")))
                assert image.convert("RGBA").getchannel("A").getextrema() == (255, 255)


def test_worker_and_public_fallback(tmp_path):
    with TestClient(create_app(tmp_path / "test.db")) as client:
        worker = client.get("/sw.js")
        assert worker.headers["content-type"].startswith("text/javascript")
        assert worker.headers["cache-control"] == "no-cache"
        assert "/static/offline.html" in worker.text
        offline = client.get("/static/offline.html").text
        assert "Нет связи с BarCal" in offline
        assert 'href="/"' in offline
        assert not any(part in offline for part in ("<script", "<form", "/api/", "src="))
        assert client.get("/api/today").headers["cache-control"] == "no-store"
