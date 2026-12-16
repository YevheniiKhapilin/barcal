import sqlite3
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from email.utils import format_datetime
from io import BytesIO

import httpx
import pytest
import zxingcpp
from fastapi.testclient import TestClient
from PIL import Image

from barcal import __version__
from barcal.barcodes import decode_barcode
from barcal.legacy import transfer
from barcal.main import create_app
from barcal.products import NutritionPer100g, retry_delay

BARCODE = "3017620422003"
NUTRIMENTS = {
    "energy-kcal_100g": 500,
    "proteins_100g": 8,
    "fat_100g": 30,
    "carbohydrates_100g": 52,
}
PORTION = {"kcal": 125, "protein": 2, "fat": 7.5, "carbs": 13}


@contextmanager
def signed_in(app, *, returning=False):
    with TestClient(app) as client:
        route = "login" if returning else "register"
        result = client.post(
            "/api/auth/" + route, headers={"X-BarCal": "login"},
            json={"username": "tester", "password": "test-password"},
        )
        result.raise_for_status()
        client.headers["X-BarCal"] = result.json()["csrf"]
        yield client


def image_bytes(image, encoding="PNG", **kwargs):
    output = BytesIO()
    image.save(output, encoding, **kwargs)
    return output.getvalue()


def barcode_image(barcode=BARCODE, format=zxingcpp.BarcodeFormat.EAN13):
    symbol = zxingcpp.create_barcode(barcode, format)
    return Image.fromarray(zxingcpp.write_barcode_to_image(symbol, scale=4))


def product_response(nutriments=NUTRIMENTS, **fields):
    return httpx.Response(200, json={
        "status": 1,
        "product": {"product_name": "Шоколадная паста", "nutriments": nutriments, **fields},
    })


@pytest.fixture
def photo():
    exif = Image.Exif()
    exif[274] = 6
    rotated = barcode_image().transpose(Image.Transpose.ROTATE_90)
    return image_bytes(rotated, "JPEG", exif=exif)


def test_portion():
    nutrition = NutritionPer100g(kcal=500, protein=8, fat=30, carbs=52)
    assert nutrition.for_portion(25).model_dump() == PORTION


@pytest.mark.parametrize(("code", "format", "expected"), [
    ("96385074", zxingcpp.BarcodeFormat.EAN8, "96385074"),
    ("036000291452", zxingcpp.BarcodeFormat.UPCA, "0036000291452"),
    ("04252614", zxingcpp.BarcodeFormat.UPCE, "0042100005264"),
])
def test_decode_ean8_and_upc(code, format, expected):
    assert decode_barcode(image_bytes(barcode_image(code, format))) == expected


def test_decode_heic():
    assert decode_barcode(image_bytes(barcode_image().convert("RGB"), "HEIF")) == BARCODE


def test_scan_save_and_reopen(tmp_path, photo):
    def lookup(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/api/v2/product/{BARCODE}.json"
        assert "nutriments" in request.url.params["fields"]
        assert request.headers["User-Agent"].startswith(f"BarCal/{__version__} (")
        return product_response()

    db_path = tmp_path / "barcal.sqlite3"
    app = create_app(db_path, off_transport=httpx.MockTransport(lookup))
    with signed_in(app) as client:
        assert "Фото штрихкода" in client.get("/").text
        assert client.get("/static/app.js").status_code == 200
        today = client.get("/api/today").json()
        assert today["totals"] == dict.fromkeys(PORTION, 0)
        assert today["entries"] == []
        scan = client.post("/api/scan", content=photo)
        assert scan.status_code == 200
        product = scan.json()
        assert product["barcode"] == BARCODE
        assert product["name"] == "Шоколадная паста"
        assert product["per_100g"] == {"kcal": 500, "protein": 8, "fat": 30, "carbs": 52}
        for grams in (0, -25, 10001, "NaN"):
            assert client.post("/api/entries", json={"product": product, "grams": grams}).status_code == 422
        first = client.post("/api/entries", json={"product": product, "grams": 25})
        assert first.status_code == 201
        assert first.json()["totals"] == PORTION
        saved_entry, = first.json()["entries"]
        assert saved_entry["revision"]
        assert saved_entry["name"] == product["name"]
        assert saved_entry["grams"] == 25
        assert saved_entry["portion"] == PORTION
        second = client.post("/api/entries", json={"product": product, "grams": 50})
        assert second.status_code == 201
        saved = second.json()
        assert saved["totals"] == {key: value * 3 for key, value in PORTION.items()}
        assert [entry["grams"] for entry in saved["entries"]] == [50, 25]

    with signed_in(create_app(db_path), returning=True) as client:
        assert client.get("/api/today").json() == saved


def test_today_includes_only_legacy_rows_for_current_day(tmp_path):
    db_path = tmp_path / "legacy.sqlite3"
    app = create_app(db_path)
    with signed_in(app) as client:
        day = date.fromisoformat(client.get("/api/today").json()["day"])
        with sqlite3.connect(db_path) as db:
            db.executemany(
                """
                INSERT INTO entries (day, barcode, name, grams, kcal, protein, fat, carbs)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    ((day - timedelta(days=1)).isoformat(), BARCODE, "Вчера", 50, 250, 4, 15, 26),
                    (day.isoformat(), BARCODE, "Сегодня", 25, 125, 2, 7.5, 13),
                ],
            )
        assert client.get("/api/today").json()["entries"] == []
        assert transfer(db_path, "tester", apply=True) == 2
        log = client.get("/api/today").json()
        assert log["totals"] == PORTION
        assert len(log["entries"]) == 1
        assert log["entries"][0]["name"] == "Сегодня"
        with sqlite3.connect(db_path) as db:
            yesterday = db.execute("SELECT revision FROM entries WHERE name = 'Вчера'").fetchone()[0]
        assert client.delete(f"/api/entries/{yesterday}").status_code == 409
        assert client.patch(f"/api/entries/{yesterday}", json={"grams": 10}).status_code == 409


@pytest.mark.parametrize(("content", "limit", "status", "message"), [
    (b"not an image", 100, 422, "Не удалось открыть фото"),
    (image_bytes(Image.new("L", (200, 200), 255)), 10000, 422, "не читается"),
    (b"1234", 3, 413, "Фото больше 16 МБ"),
])
def test_bad_photo(tmp_path, monkeypatch, content, limit, status, message):
    def unexpected_lookup(_):
        pytest.fail("A bad upload must not contact Open Food Facts")

    monkeypatch.setattr("barcal.scan_api.MAX_UPLOAD_BYTES", limit)
    app = create_app(tmp_path / "test.sqlite3", off_transport=httpx.MockTransport(unexpected_lookup))
    with signed_in(app) as client:
        response = client.post("/api/scan", content=content)
    assert response.status_code == status
    assert message in response.json()["detail"]


def test_image_pixel_limit(monkeypatch, photo):
    monkeypatch.setattr("barcal.barcodes.MAX_IMAGE_PIXELS", 100)
    with pytest.raises(ValueError, match="Уменьшите разрешение"):
        decode_barcode(photo)


@pytest.mark.parametrize(("off_response", "status", "message"), [
    (httpx.Response(404), 404, "не найден"),
    (httpx.Response(200, json={"status": 0}), 404, "не найден"),
    (httpx.Response(429), 503, "сейчас недоступен"),
    (httpx.Response(502), 503, "сейчас недоступен"),
    (httpx.Response(200, text="invalid JSON"), 503, "сейчас недоступен"),
    (product_response({"energy-kcal_100g": 500}), 422, "нет полного набора"),
    (product_response(product_quantity_unit="ml"), 422, "нет полного набора"),
])
def test_lookup_errors(tmp_path, photo, off_response, status, message):
    app = create_app(tmp_path / "test.sqlite3", off_transport=httpx.MockTransport(lambda _: off_response))
    with signed_in(app) as client:
        response = client.post("/api/scan", content=photo)
    assert response.status_code == status
    assert message in response.json()["detail"]


def test_lookup_timeout(tmp_path, photo):
    def timeout(request):
        raise httpx.ReadTimeout("test timeout", request=request)

    app = create_app(tmp_path / "test.sqlite3", off_transport=httpx.MockTransport(timeout))
    with signed_in(app) as client:
        response = client.post("/api/scan", content=photo)
    assert response.status_code == 503


def test_kilojoules_fallback(tmp_path, photo):
    nutriments = dict(NUTRIMENTS)
    del nutriments["energy-kcal_100g"]
    nutriments["energy-kj_100g"] = 418.4
    transport = httpx.MockTransport(lambda _: product_response(nutriments))
    with signed_in(create_app(tmp_path / "test.sqlite3", off_transport=transport)) as client:
        response = client.post("/api/scan", content=photo)
    assert response.status_code == 200
    assert response.json()["per_100g"]["kcal"] == pytest.approx(100)


def test_edit_and_delete_legacy_portion(tmp_path):
    path = tmp_path / "diary.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("""
            CREATE TABLE entries (
                id INTEGER PRIMARY KEY, day TEXT, barcode TEXT, name TEXT, grams REAL,
                kcal REAL, protein REAL, fat REAL, carbs REAL
            )
        """)
        db.execute("INSERT INTO entries VALUES (1, date('now'), ?, 'Паста', 25, 125, 2, 7.5, 13)", (BARCODE,))

    with signed_in(create_app(path, timezone="UTC")) as client:
        assert client.get("/api/today").json()["entries"] == []
        assert transfer(path, "tester", apply=True) == 1
        entry = client.get("/api/today").json()["entries"][0]
        url = "/api/entries/" + entry["revision"]
        for weight in (0, -1, 10001):
            assert client.patch(url, json={"grams": weight}).status_code == 422
        result = client.patch(url, json={"grams": 12.5}).json()
        assert result["totals"] == {key: value / 2 for key, value in PORTION.items()}
        updated = result["entries"][0]
        assert updated["grams"] == 12.5
        assert client.delete(url).status_code == 409
        assert client.patch(url, json={"grams": 40}).status_code == 409

    with signed_in(create_app(path, timezone="UTC"), returning=True) as client:
        assert client.get("/api/today").json() == result
        url = "/api/entries/" + updated["revision"]
        deleted = client.delete(url).json()
        assert deleted["entries"] == []
        assert deleted["totals"] == dict.fromkeys(PORTION, 0)
        assert client.delete(url).status_code == 409


def test_lookup_window_and_recovery(tmp_path, photo, monkeypatch):
    from barcal import scan_api

    now = 100.0
    monkeypatch.setattr(scan_api, "monotonic", lambda: now)
    calls = []

    def lookup(request):
        calls.append(request)
        return product_response()

    app = create_app(tmp_path / "test.db", off_transport=httpx.MockTransport(lookup))
    with signed_in(app) as client:
        assert client.post("/api/scan", content=b"bad").status_code == 422
        for _ in range(15):
            assert client.post("/api/scan", content=photo).status_code == 200
        now += 59.5
        blocked = client.post("/api/scan", content=photo)
        assert blocked.status_code == 429
        assert blocked.headers["retry-after"] == "1"
        assert len(calls) == 15
        now += 0.5
        assert client.post("/api/scan", content=photo).status_code == 200
        assert len(calls) == 16


def test_source_requests_pause(tmp_path, photo, monkeypatch):
    from barcal import scan_api

    now = 10.0
    monkeypatch.setattr(scan_api, "monotonic", lambda: now)
    replies = iter([httpx.Response(429, headers={"Retry-After": "75"}), product_response()])
    app = create_app(tmp_path / "test.db", off_transport=httpx.MockTransport(lambda _: next(replies)))
    with signed_in(app) as client:
        first = client.post("/api/scan", content=photo)
        assert first.status_code == 503
        assert first.headers["retry-after"] == "75"
        now += 60
        blocked = client.post("/api/scan", content=photo)
        assert blocked.status_code == 429
        assert blocked.headers["retry-after"] == "15"
        now += 15
        assert client.post("/api/scan", content=photo).status_code == 200


def test_concurrent_scan_does_not_block_diary(tmp_path, photo, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    started, release = Event(), Event()

    def slow_decode(data):
        started.set()
        assert release.wait(5)
        return decode_barcode(data)

    monkeypatch.setattr("barcal.scan_api.decode_barcode", slow_decode)
    app = create_app(tmp_path / "test.db", off_transport=httpx.MockTransport(lambda _: product_response()))
    with signed_in(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(client.post, "/api/scan", content=photo)
        try:
            assert started.wait(5)
            busy = client.post("/api/scan", content=photo)
            assert busy.status_code == 429
            assert busy.headers["retry-after"] == "2"
            assert client.get("/api/today").status_code == 200
        finally:
            release.set()
        assert first.result().status_code == 200
        assert client.post("/api/scan", content=photo).status_code == 200


def test_chunked_photo_limit(tmp_path, monkeypatch):
    monkeypatch.setattr("barcal.scan_api.MAX_UPLOAD_BYTES", 4)
    with signed_in(create_app(tmp_path / "test.db")) as client:
        result = client.post("/api/scan", content=iter([b"abc", b"de"]))
        assert result.status_code == 413
        assert client.post("/api/scan", content=b"bad").status_code == 422


def test_invalid_portion_does_not_leak_payload(tmp_path):
    with signed_in(create_app(tmp_path / "test.db")) as client:
        for grams in ("NaN", "1e999", "true"):
            response = client.patch("/api/entries/test", headers={"Content-Type": "application/json"},
                                    content='{"grams":' + grams + '}')
            assert response.status_code == 422
            assert set(response.json()) == {"detail"}
            assert "вес порции" in response.json()["detail"]


def test_retry_delay_accepts_http_date():
    until = datetime.now(UTC) + timedelta(seconds=120)
    assert 115 <= retry_delay(format_datetime(until, usegmt=True)) <= 120
    assert retry_delay("invalid") == 60
    assert retry_delay("") == 60


def test_upload_disconnect_releases_lock(tmp_path):
    import asyncio

    from fastapi import HTTPException, Request

    from barcal.scan_api import read_barcode

    async def disconnected():
        return {"type": "http.disconnect"}

    app = create_app(tmp_path / "test.db")
    app.state.photo_lock = asyncio.Lock()
    request = Request({"type": "http", "app": app, "headers": []}, receive=disconnected)
    with pytest.raises(HTTPException) as error:
        asyncio.run(read_barcode(request))
    assert error.value.status_code == 408
    assert not app.state.photo_lock.locked()
