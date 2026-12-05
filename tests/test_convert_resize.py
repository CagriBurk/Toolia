"""Dönüştürmede yeniden boyutlandırma (max_side): çekirdek, API/işçi ve CLI testleri."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from typer.testing import CliRunner

from toolia import engines
from toolia.api import app as app_module
from toolia.cli import app as cli_app
from toolia.convert.image_format import convert_image
from toolia.errors import TooliaError
from toolia.settings import Settings


def _make_rgb(path: Path, size: tuple[int, int], color=(40, 120, 220)) -> Path:
    Image.new("RGB", size, color).save(path)
    return path


def _close(a, b, tol=25) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b, strict=True))


@pytest.fixture
def client(settings: Settings, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(engines, "detect_all", lambda _s: [])
    with TestClient(app_module.create_app(settings, start_background=False)) as c:
        assert c.get("/api/session").status_code == 200
        yield c


def _upload(client: TestClient, path: Path, name: str) -> dict:
    r = client.post("/api/files", files=[("files", (name, path.read_bytes()))])
    assert r.status_code == 200, r.text
    return r.json()[0]


def _run_job(client: TestClient, payload: dict) -> dict:
    r = client.post("/api/jobs", json=payload)
    assert r.status_code == 200, r.text
    client.app.state.jobs.wait(r.json()["id"], timeout=60)
    return client.get(f"/api/jobs/{r.json()['id']}").json()


# --- Çekirdek: convert_image(..., max_side=...) ------------------------------------------------


@pytest.mark.parametrize(
    ("src_size", "max_side", "expected"),
    [
        ((2400, 1200), 1200, (1200, 600)),   # yatay küçültme
        ((1000, 2500), 1000, (400, 1000)),   # dikey küçültme
        ((2000, 2000), 800, (800, 800)),     # kare küçültme
        ((400, 300), 1920, (400, 300)),      # küçük resim ASLA büyütülmez
        ((1280, 720), 1280, (1280, 720)),    # tam sınırda değişmez
        ((200, 100), 64, (64, 32)),          # alt sınır (64 px)
        ((300, 200), 16000, (300, 200)),     # üst sınır (16000 px)
    ],
)
def test_convert_image_max_side_dimensions(tmp_path, src_size, max_side, expected):
    src = _make_rgb(tmp_path / "src.png", src_size)
    out = tmp_path / "out.jpg"
    warnings = convert_image(src, out, target=".jpg", quality=90, background="#ffffff",
                             max_side=max_side)
    assert warnings == []
    with Image.open(out) as img:
        assert img.format == "JPEG"
        assert img.size == expected


@pytest.mark.parametrize("target", [".jpg", ".png", ".webp", ".tiff"])
def test_convert_image_max_side_all_targets(tmp_path, target):
    src = _make_rgb(tmp_path / "src.png", (1600, 800))
    out = tmp_path / f"out{target}"
    warnings = convert_image(src, out, target=target, quality=85, background="#ffffff",
                             max_side=800)
    assert warnings == []
    with Image.open(out) as img:
        assert img.size == (800, 400)


def test_convert_image_max_side_none_keeps_size(tmp_path):
    src = _make_rgb(tmp_path / "src.png", (1000, 600))
    out = tmp_path / "out.jpg"
    convert_image(src, out, target=".jpg", quality=90, background="#ffffff")
    with Image.open(out) as img:
        assert img.size == (1000, 600)


def test_huge_image_to_webp_succeeds_when_resized_before_limit(tmp_path):
    """20000 px genişlik WEBP 16383 sınırını aşar; max_side=1920 önce küçülttüğü için geçer."""
    src = tmp_path / "panorama.png"
    Image.new("L", (20_000, 2), 180).save(src)
    out = tmp_path / "panorama.webp"
    warnings = convert_image(src, out, target=".webp", quality=85, background="#ffffff",
                             max_side=1920)
    assert warnings == []
    with Image.open(out) as img:
        assert img.format == "WEBP"
        assert img.size == (1920, 1)


def test_huge_image_to_webp_without_max_side_still_fails(tmp_path):
    src = tmp_path / "panorama.png"
    Image.new("L", (20_000, 2), 180).save(src)
    with pytest.raises(TooliaError, match="en fazla 16383"):
        convert_image(src, tmp_path / "out.webp", target=".webp", quality=85, background="#ffffff")


def test_exif_transpose_runs_before_resize(tmp_path):
    """EXIF yönlendirmesi 6 (90° saat yönünde) olan 400x200 → önce 200x400, sonra 100x200."""
    src = tmp_path / "rot.jpg"
    img = Image.new("RGB", (400, 200), (255, 0, 0))
    img.paste((0, 0, 255), (0, 0, 200, 200))  # sol yarı mavi → 90° döndürülünce üst yarı mavi
    exif = Image.Exif()
    exif[0x0112] = 6
    exif[0x0132] = "2026:11:30 12:00:00"
    img.save(src, quality=95, exif=exif.tobytes())

    out = tmp_path / "rot_out.png"
    convert_image(src, out, target=".png", quality=90, background="#ffffff", max_side=200)
    with Image.open(out) as res:
        assert res.size == (100, 200)
        rgb = res.convert("RGB")
        assert _close(rgb.getpixel((50, 25)), (0, 0, 255), tol=40)
        assert _close(rgb.getpixel((50, 175)), (255, 0, 0), tol=40)
        res_exif = res.getexif()
        assert res_exif.get(0x0112, 1) == 1
        assert res_exif.get(0x0132) == "2026:11:30 12:00:00"


def test_transparent_png_resized_keeps_alpha_and_flattens_for_jpg(tmp_path):
    src = tmp_path / "alpha.png"
    img = Image.new("RGBA", (400, 200), (0, 200, 0, 255))
    img.paste((0, 0, 0, 0), (0, 0, 200, 200))
    img.save(src)

    out_png = tmp_path / "out.png"
    convert_image(src, out_png, target=".png", quality=90, background="#ffffff", max_side=200)
    with Image.open(out_png) as res:
        assert res.size == (200, 100)
        assert res.convert("RGBA").getpixel((25, 50))[3] == 0
        assert res.convert("RGBA").getpixel((175, 50))[3] == 255

    out_jpg = tmp_path / "out.jpg"
    warnings = convert_image(src, out_jpg, target=".jpg", quality=90, background="#ff0000",
                             max_side=200)
    assert len(warnings) == 1
    with Image.open(out_jpg) as res:
        assert res.size == (200, 100)
        assert _close(res.getpixel((25, 50)), (255, 0, 0))
        assert _close(res.getpixel((175, 50)), (0, 200, 0))


@pytest.mark.parametrize("bad", [0, -100, 63, 16_001, True, False])
def test_invalid_max_side_raises_toolia_error(tmp_path, bad):
    src = _make_rgb(tmp_path / "src.png", (200, 100))
    out = tmp_path / "out.jpg"
    with pytest.raises(TooliaError, match="64 ile 16000"):
        convert_image(src, out, target=".jpg", quality=90, background="#ffffff", max_side=bad)
    assert not out.exists()


def _stripes(mode: str, size=(400, 400), period=2) -> Image.Image:
    """Sık siyah-beyaz çizgiler: küçültmede yumuşak (ara gri) görünmeli."""
    img = Image.new("L", size, 0)
    for x in range(0, size[0], period * 2):
        img.paste(255, (x, 0, x + period, size[1]))
    return img.convert(mode)


@pytest.mark.parametrize(("mode", "src_name", "target"), [
    ("P", "palet.png", ".png"),
    ("P", "palet.png", ".webp"),
    ("1", "ikili.tiff", ".tiff"),
    ("1", "ikili.png", ".png"),
])
def test_palette_and_bilevel_images_are_resized_smoothly(tmp_path, mode, src_name, target):
    """Pillow "1" ve "P" kipinde LANCZOS'u yok sayıp NEAREST kullanır: küçültme dişli çıkıyordu.
    Küçültme kip dönüşümünden sonra (ve "1" → "L") yapılır."""
    src = tmp_path / src_name
    _stripes(mode).save(src)
    out = tmp_path / f"out{target}"
    convert_image(src, out, target=target, quality=95, background="#ffffff", max_side=100)
    with Image.open(out) as res:
        assert res.size == (100, 100)
        assert res.mode != "1"
        gray = res.convert("L")
        levels = {v for v in gray.getdata()}
        assert any(40 < v < 215 for v in levels), sorted(levels)[:10]


def test_paletted_png_with_transparency_resized_without_halo(tmp_path):
    """Saydam paletli PNG: kenarlarda saydam pikselin rengi sızmamalı."""
    src = tmp_path / "pa.png"
    img = Image.new("P", (400, 400), 0)
    img.putpalette([255, 0, 0, 0, 0, 255])  # 0: kırmızı (saydam), 1: mavi
    img.paste(1, (0, 0, 400, 200))
    img.save(src, transparency=0)
    with Image.open(src) as check:
        assert check.mode == "P" and "transparency" in check.info
    out = tmp_path / "out.png"
    convert_image(src, out, target=".png", quality=90, background="#ffffff", max_side=100)
    with Image.open(out) as res:
        rgba = res.convert("RGBA")
        assert rgba.size == (100, 100)
        for y in range(100):
            r, _g, _b, a = rgba.getpixel((50, y))
            assert a == 0 or r < 60, (y, rgba.getpixel((50, y)))


# --- API & Worker ------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [0, -10, 63, 16_001])
def test_api_rejects_invalid_max_side(client, tmp_path, bad):
    meta = _upload(client, _make_rgb(tmp_path / "a.png", (400, 200)), "a.png")
    r = client.post("/api/jobs", json={
        "type": "convert",
        "files": [meta["id"]],
        "target": ".jpg",
        "max_side": bad,
    })
    assert r.status_code == 422


def test_api_convert_resizes_different_format(client, tmp_path):
    meta = _upload(client, _make_rgb(tmp_path / "a.png", (1200, 800)), "a.png")
    job = _run_job(client, {
        "type": "convert",
        "files": [meta["id"]],
        "target": ".jpg",
        "quality": 85,
        "max_side": 600,
    })
    assert job["status"] == "bitti", job["error"]
    assert job["warnings"] == []
    out_path = client.app.state.store.path(job["outputs"][0])
    with Image.open(out_path) as img:
        assert img.format == "JPEG"
        assert img.size == (600, 400)


def test_api_convert_same_format_with_max_side_resizes_instead_of_copying(client, tmp_path):
    meta = _upload(client, _make_rgb(tmp_path / "foto.jpg", (1600, 800)), "foto.jpg")
    job = _run_job(client, {
        "type": "convert",
        "files": [meta["id"]],
        "target": ".jpg",
        "quality": 85,
        "max_side": 800,
    })
    assert job["status"] == "bitti", job["error"]
    assert not any("olduğu gibi alındı" in w for w in job["warnings"])
    out_path = client.app.state.store.path(job["outputs"][0])
    with Image.open(out_path) as img:
        assert img.format == "JPEG"
        assert img.size == (800, 400)


def test_api_convert_same_format_without_max_side_keeps_skip_behavior(client, tmp_path):
    meta = _upload(client, _make_rgb(tmp_path / "foto.jpg", (1600, 800)), "foto.jpg")
    job = _run_job(client, {
        "type": "convert",
        "files": [meta["id"]],
        "target": ".jpg",
    })
    assert job["status"] == "bitti", job["error"]
    assert any("Zaten JPG" in w for w in job["warnings"])
    out_path = client.app.state.store.path(job["outputs"][0])
    with Image.open(out_path) as img:
        assert img.size == (1600, 800)


def test_api_convert_mixed_batch_resizes_same_and_different_without_upscaling(client, tmp_path):
    big_jpg = _upload(client, _make_rgb(tmp_path / "buyuk.jpg", (1600, 800)), "buyuk.jpg")
    small_png = _upload(client, _make_rgb(tmp_path / "kucuk.png", (600, 400)), "kucuk.png")
    job = _run_job(client, {
        "type": "convert",
        "files": [big_jpg["id"], small_png["id"]],
        "target": ".jpg",
        "max_side": 1000,
    })
    assert job["status"] == "bitti", job["error"]
    assert not any("olduğu gibi alındı" in w for w in job["warnings"])
    store = client.app.state.store
    with Image.open(store.path(job["outputs"][0])) as img1:
        assert img1.size == (1000, 500)
    with Image.open(store.path(job["outputs"][1])) as img2:
        assert img2.size == (600, 400)


def test_api_convert_same_format_within_max_side_is_copied_unchanged(client, tmp_path):
    """Sınırın altındaki aynı biçim resim yeniden kodlanmaz: JPEG kalite kaybetmez."""
    src = tmp_path / "foto.jpg"
    Image.new("RGB", (800, 400), (40, 120, 220)).save(src, quality=97)
    meta = _upload(client, src, "foto.jpg")
    job = _run_job(client, {"type": "convert", "files": [meta["id"]], "target": ".jpg",
                            "quality": 50, "max_side": 1000})
    assert job["status"] == "bitti", job["error"]
    assert any("olduğu gibi alındı" in w for w in job["warnings"])
    out_path = client.app.state.store.path(job["outputs"][0])
    assert out_path.read_bytes() == src.read_bytes()


def test_api_convert_multipage_tiff_within_max_side_keeps_pages(client, tmp_path):
    src = tmp_path / "sayfalar.tiff"
    pages = [Image.new("RGB", (300, 200), c) for c in ((255, 0, 0), (0, 255, 0), (0, 0, 255))]
    pages[0].save(src, save_all=True, append_images=pages[1:])
    meta = _upload(client, src, "sayfalar.tiff")
    job = _run_job(client, {"type": "convert", "files": [meta["id"]], "target": ".tiff",
                            "max_side": 1000})
    assert job["status"] == "bitti", job["error"]
    with Image.open(client.app.state.store.path(job["outputs"][0])) as img:
        assert img.n_frames == 3


# --- CLI: donustur --maks-kenar / --max-side ---------------------------------------------------


def test_cli_donustur_same_format_within_max_side_skips(tmp_path):
    src = _make_rgb(tmp_path / "foto.jpg", (600, 300))
    out_dir = tmp_path / "cikti"
    res = CliRunner().invoke(
        cli_app,
        ["donustur", str(src), "--hedef", "jpg", "--maks-kenar", "1000", "-d", str(out_dir)],
    )
    assert res.exit_code == 0, res.output
    assert "Atlandı (zaten JPG" in res.output
    assert not (out_dir / "foto.jpg").exists()


@pytest.mark.parametrize("flag", ["--maks-kenar", "--max-side"])
def test_cli_donustur_resize_flags(tmp_path, flag):
    src = _make_rgb(tmp_path / "foto.png", (1200, 600))
    out_dir = tmp_path / "cikti"
    res = CliRunner().invoke(
        cli_app,
        ["donustur", str(src), "--hedef", "jpg", flag, "400", "-d", str(out_dir)],
    )
    assert res.exit_code == 0, res.output
    out = out_dir / "foto.jpg"
    assert out.is_file()
    with Image.open(out) as img:
        assert img.format == "JPEG"
        assert img.size == (400, 200)


def test_cli_donustur_same_format_with_max_side_resizes(tmp_path):
    src = _make_rgb(tmp_path / "foto.jpg", (1200, 600))
    out_dir = tmp_path / "cikti"
    res = CliRunner().invoke(
        cli_app,
        ["donustur", str(src), "--hedef", "jpg", "--maks-kenar", "600", "-d", str(out_dir)],
    )
    assert res.exit_code == 0, res.output
    assert "Atlandı" not in res.output
    out = out_dir / "foto.jpg"
    assert out.is_file()
    with Image.open(out) as img:
        assert img.size == (600, 300)


def test_cli_donustur_same_format_without_max_side_still_skips(tmp_path):
    src = _make_rgb(tmp_path / "foto.jpg", (1200, 600))
    out_dir = tmp_path / "cikti"
    res = CliRunner().invoke(
        cli_app,
        ["donustur", str(src), "--hedef", "jpg", "-d", str(out_dir)],
    )
    assert res.exit_code == 0, res.output
    assert "Atlandı (zaten JPG)" in res.output
    assert not (out_dir / "foto.jpg").exists()


@pytest.mark.parametrize("bad", ["32", "20000"])
def test_cli_donustur_rejects_out_of_range_max_side(tmp_path, bad):
    src = _make_rgb(tmp_path / "foto.png", (800, 400))
    res = CliRunner().invoke(
        cli_app,
        ["donustur", str(src), "--hedef", "jpg", "--maks-kenar", bad],
    )
    assert res.exit_code != 0
