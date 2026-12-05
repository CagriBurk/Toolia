"""Dosya rozetleri için küçük resim ucu: resim dosyası küçültülür, piksel sınırı korunur ve
`peek=1` dosyayı kullanımda saymaz (otomatik temizlik bozulmasın)."""

from __future__ import annotations

import io
import struct
import zlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from tests.fixtures import make_fixtures as fx
from toolia import engines
from toolia.api import app as app_module
from toolia.api import routes_files
from toolia.settings import Settings


@pytest.fixture
def client(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(engines, "detect_all", lambda _s: [])
    with TestClient(app_module.create_app(settings, start_background=False)) as c:
        assert c.get("/api/session").status_code == 200
        yield c


def _upload(client: TestClient, path: Path) -> dict:
    with path.open("rb") as f:
        r = client.post("/api/files", files=[("files", (path.name, f))])
    assert r.status_code == 200, r.text
    return r.json()[0]


def _png_header_only(path: Path, width: int, height: int) -> Path:
    """Yalnız başlığı olan PNG: birkaç yüz bayt ama 'boyutu' width × height (bomba kanıtı)."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = struct.pack(">I", zlib.crc32(kind + data))
        return struct.pack(">I", len(data)) + kind + data + crc

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00" * 64)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat)
                     + chunk(b"IEND", b""))
    return path


def test_image_thumb_is_downscaled_jpeg(client: TestClient, tmp_path: Path):
    meta = _upload(client, fx.photo_jpeg(tmp_path / "foto.jpg", size=(1600, 800)))
    r = client.get(f"/api/files/{meta['id']}/thumb/0?w=120&peek=1")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(r.content)) as im:
        assert im.format == "JPEG"
        assert im.size == (120, 60)

    # Saydam PNG: beyaz zemine oturtulur, genişlik üst sınırı (600) korunur.
    png = _upload(client, fx.transparent_png(tmp_path / "logo.png"))
    r = client.get(f"/api/files/{png['id']}/thumb/0?w=5000")
    assert r.status_code == 200
    with Image.open(io.BytesIO(r.content)) as im:
        assert im.width <= 600
        assert im.getpixel((0, 0)) == pytest.approx((255, 255, 255), abs=3)


def test_image_thumb_rejects_decompression_bomb(client: TestClient, tmp_path: Path):
    """Küçük dosya, dev resim: tarayıcıda açılınca sekme kilitleniyordu; sunucu da çözmez."""
    meta = _upload(client, _png_header_only(tmp_path / "bomba.png", 20_000, 20_000))
    r = client.get(f"/api/files/{meta['id']}/thumb/0?w=120&peek=1")
    assert r.status_code == 400
    assert "çok büyük" in r.json()["detail"]


def test_image_thumb_respects_render_pixel_limit(client: TestClient, tmp_path: Path,
                                                 monkeypatch: pytest.MonkeyPatch):
    meta = _upload(client, fx.photo_jpeg(tmp_path / "foto.jpg", size=(400, 200)))
    monkeypatch.setattr(routes_files, "MAX_RENDER_PIXELS", 400 * 200 - 1)
    r = client.get(f"/api/files/{meta['id']}/thumb/0?w=120")
    assert r.status_code == 400


def test_image_thumb_unreadable_image_is_400(client: TestClient, tmp_path: Path):
    svg = tmp_path / "cizim.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>', "utf-8")
    meta = _upload(client, svg)
    assert meta["kind"] == "image"
    assert client.get(f"/api/files/{meta['id']}/thumb/0").status_code == 400


def test_peek_does_not_touch(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Rozet (peek=1) dosyayı kullanımda saymaz; normal küçük resim isteği sayar."""
    store = client.app.state.store
    img = _upload(client, fx.photo_jpeg(tmp_path / "foto.jpg"))
    pdf = _upload(client, fx.numbered(tmp_path / "n.pdf", 1, with_toc=False))
    touched: list[str] = []
    monkeypatch.setattr(store, "touch", touched.append)

    for fid in (img["id"], pdf["id"]):
        assert client.get(f"/api/files/{fid}/thumb/0?w=120&peek=1").status_code == 200
    assert touched == []

    for fid in (img["id"], pdf["id"]):
        assert client.get(f"/api/files/{fid}/thumb/0?w=120").status_code == 200
    assert touched == [img["id"], pdf["id"]]
