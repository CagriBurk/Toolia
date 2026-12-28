"""Açılış, motor bulma ve arayüz dosyalarının sunumu: gereksiz bekleme geri gelmesin."""

from __future__ import annotations

import gzip
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from toolia import engines
from toolia.api import app as app_module
from toolia.settings import EnginePaths, Settings


@pytest.fixture
def fake_gs(tmp_path: Path, monkeypatch):
    exe = tmp_path / "gs.exe"
    exe.write_bytes(b"x")
    calls: list[list[str]] = []
    out = {"text": "10.7.0\n"}
    monkeypatch.setattr(engines, "_run", lambda args: calls.append(args) or out["text"])
    return Settings(engines=EnginePaths(ghostscript=str(exe))), exe, calls, out


def test_engine_version_is_asked_once(fake_gs):
    """Her OCR / LaTeX işi motorların `--version`'ını yeniden çalıştırıyordu (LaTeX'te ~1 sn)."""
    settings, _exe, calls, _out = fake_gs
    assert [engines.detect_ghostscript(settings).version for _ in range(3)] == ["10.7.0"] * 3
    assert len(calls) == 1


def test_changed_engine_is_checked_again(fake_gs):
    """Sürüm denetimi (K6) gevşemez: dosya değişince yeniden sorulur."""
    settings, exe, calls, out = fake_gs
    assert not engines.detect_ghostscript(settings).warnings
    out["text"] = "9.50\n"
    exe.write_bytes(b"baska")
    os.utime(exe, ns=(1, 1))
    assert engines.detect_ghostscript(settings).warnings and len(calls) == 2


def test_failed_version_is_not_remembered(fake_gs):
    settings, _exe, calls, out = fake_gs
    out["text"] = None
    assert engines.detect_ghostscript(settings).version is None
    out["text"] = "10.7.0\n"
    assert engines.detect_ghostscript(settings).version == "10.7.0" and len(calls) == 2


def test_detect_all_asks_again_and_in_parallel(settings, monkeypatch):
    """Ayarlar'daki yenileme önbellekten değil motordan okur; motorlar birbirini beklemez."""
    meet = threading.Barrier(2, timeout=10)
    monkeypatch.setattr(engines, "detect_ghostscript", lambda s: meet.wait() and None)
    monkeypatch.setattr(engines, "detect_latex", lambda s: meet.wait() and None)
    engines._version_cache["eski"] = (0.0, "x")
    assert len(engines.detect_all(settings)) == 5
    assert "eski" not in engines._version_cache


def test_unused_pymupdf_models_are_not_loaded():
    """PyMuPDF 2 açılışta onnx/numpy ile sayfa düzeni modelini yüklüyordu (~1 sn, ~350 MB)."""
    code = ("import sys, toolia, pymupdf\n"
            "print([m for m in ('onnxruntime', 'numpy', 'pymupdf4llm', 'pymupdf.layout')"
            " if sys.modules.get(m)])")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         check=True, timeout=60)
    assert out.stdout.strip() == "[]"


@pytest.fixture
def ui(tmp_path: Path, settings, monkeypatch):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html>", encoding="utf-8")
    (dist / "assets" / "index-abc123.js").write_bytes(b"console.log(1);\n" * 500)
    (dist / "assets" / "font-abc123.woff2").write_bytes(b"w" * 5000)
    monkeypatch.setattr(app_module, "WEB_DIST", dist)
    return app_module.create_app(settings)


def test_hashed_assets_are_cached_and_index_is_not(ui):
    with TestClient(ui, base_url="http://127.0.0.1") as c:
        js = c.get("/assets/index-abc123.js")
        assert js.headers["cache-control"] == "public, max-age=31536000, immutable"
        # index.html oturum çerezini verir ve sürümü seçer: her açılışta sorulur.
        assert c.get("/").headers["cache-control"] == "no-cache"
        assert "immutable" not in c.get("/assets/yok.js").headers.get("cache-control", "")


def test_phone_gets_compressed_scripts(ui, monkeypatch):
    raw = ("console.log(1);\n" * 500).encode()
    with TestClient(ui, base_url="http://127.0.0.1", client=("192.168.1.20", 5000)) as phone:
        with phone.stream("GET", "/assets/index-abc123.js",
                          headers={"accept-encoding": "gzip"}) as r:
            body = b"".join(r.iter_raw())
            assert r.headers["content-encoding"] == "gzip"
            assert "accept-encoding" in r.headers["vary"].lower()
        assert len(body) < len(raw) / 5 and gzip.decompress(body) == raw
        plain = phone.get("/assets/index-abc123.js", headers={"accept-encoding": "identity"})
        assert "content-encoding" not in plain.headers and plain.content == raw
        font = phone.get("/assets/font-abc123.woff2", headers={"accept-encoding": "gzip"})
        assert "content-encoding" not in font.headers  # zaten sıkıştırılmış biçim
    with TestClient(ui, base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as desktop:
        r = desktop.get("/assets/index-abc123.js", headers={"accept-encoding": "gzip"})
        assert "content-encoding" not in r.headers  # aynı bilgisayarda sıkıştırma yalnız yük
