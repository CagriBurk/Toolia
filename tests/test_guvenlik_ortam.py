"""L-05 (motor ortamı devamı): belge işleyen dış motorlara izin listeli ortam gider (K3, K12).

Kanıt: LibreOffice, OCR, Ghostscript ve Chromium/Edge önceden `os.environ`'ı olduğu gibi
devralıyordu; kullanıcının sırları (`OPENAI_API_KEY`, `AWS_SECRET_ACCESS_KEY`, `TOOLIA_*`) ve
motor davranışını bozan değişkenler (`GS_OPTIONS`, `PYTHONPATH`) alt süreçlere taşınıyordu.
Artık hepsi `engines.engine_environment` üzerinden sıkı izin listesiyle açılır.
"""

from __future__ import annotations

import contextlib
import io
import os
from pathlib import Path

import pymupdf
import pytest

from toolia import engines
from toolia.convert import browser, office
from toolia.core import compress, ocr

SECRETS = {
    "OPENAI_API_KEY": "sk-test-gizli-anahtar",
    "AWS_SECRET_ACCESS_KEY": "aws-test-gizli-anahtar",
    "TOOLIA_SECRET_TEST": "toolia-gizli-deger",
    "GITHUB_TOKEN": "ghp_test_gizli_belirtec",
    "GS_OPTIONS": "-dNOSAFER",
    "PYTHONPATH": "/saldirgan/paketler",
    "PYTHONSTARTUP": "/saldirgan/baslangic.py",
}


def _plant_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in SECRETS.items():
        monkeypatch.setenv(key, value)


def _assert_no_secrets(env: dict[str, str]) -> None:
    upper_keys = {k.upper() for k in env}
    leaked = sorted(k for k in SECRETS if k in upper_keys)
    assert not leaked, f"Sır ya da yasak ortam değişkeni sızdı: {leaked}"


def test_engine_environment_strips_secrets_and_keeps_core_vars():
    base = {
        **SECRETS,
        "PATH": "/usr/bin",
        "SYSTEMROOT": r"C:\Windows",
        "WINDIR": r"C:\Windows",
        "COMSPEC": r"C:\Windows\System32\cmd.exe",
        "PATHEXT": ".COM;.EXE",
        "TEMP": "/tmp",
        "TMP": "/tmp",
        "LANG": "tr_TR.UTF-8",
        "LC_ALL": "tr_TR.UTF-8",
        "FONTCONFIG_FILE": "/etc/fonts/fonts.conf",
        "HOME": "/home/kullanici",
        "USERPROFILE": r"C:\Users\kullanici",
        "XDG_RUNTIME_DIR": "/run/user/1000",
        "DISPLAY": ":0",
        "WAYLAND_DISPLAY": "wayland-0",
        "TESSDATA_PREFIX": "/usr/share/tessdata",
    }
    env = engines.engine_environment(base=base)
    _assert_no_secrets(env)
    for kept in ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP",
                 "LANG", "LC_ALL", "FONTCONFIG_FILE"):
        assert env[kept] == base[kept]
    # Varsayılan olarak profil, ekran ve motora özgü değişkenler taşınmaz.
    for omitted in ("HOME", "USERPROFILE", "XDG_RUNTIME_DIR", "DISPLAY", "WAYLAND_DISPLAY",
                    "TESSDATA_PREFIX"):
        assert omitted not in env


def test_engine_environment_optional_groups_and_prepend_path():
    base = {
        **SECRETS,
        "PATH": "/usr/bin",
        "HOME": "/home/kullanici",
        "XDG_RUNTIME_DIR": "/run/user/1000",
        "DISPLAY": ":0",
        "WAYLAND_DISPLAY": "wayland-0",
        "TESSDATA_PREFIX": "/usr/share/tessdata",
    }
    env = engines.engine_environment(
        include_profile=True,
        include_display=True,
        extra_keep=("TESSDATA_PREFIX",),
        prepend_path=[Path("/opt/motor/bin")],
        overrides={"PYTHONSAFEPATH": "1"},
        base=base,
    )
    _assert_no_secrets(env)
    assert env["HOME"] == "/home/kullanici"
    assert env["XDG_RUNTIME_DIR"] == "/run/user/1000"
    assert env["DISPLAY"] == ":0"
    assert env["WAYLAND_DISPLAY"] == "wayland-0"
    assert env["TESSDATA_PREFIX"] == "/usr/share/tessdata"
    assert env["PYTHONSAFEPATH"] == "1"
    assert env["PATH"].startswith(str(Path("/opt/motor/bin")) + os.pathsep)


def test_libreoffice_subprocess_does_not_receive_secrets(tmp_path, monkeypatch):
    _plant_secrets(monkeypatch)
    seen: dict = {}

    class Done:
        stdout = stderr = b""

    monkeypatch.setattr(office.proc, "run", lambda args, **kw: seen.update(kw) or Done())
    office._run_soffice("soffice", [tmp_path / "a.docx"], tmp_path, "pdf", 10)
    env = seen["env"]
    _assert_no_secrets(env)
    assert env["HTTP_PROXY"] == env["HTTPS_PROXY"] == office.DEAD_PROXY
    assert env["http_proxy"] == env["https_proxy"] == office.DEAD_PROXY
    assert env["NO_PROXY"] == env["no_proxy"] == ""
    assert "PATH" in {k.upper() for k in env}


def test_ocr_subprocess_does_not_receive_secrets_and_keeps_tessdata(tmp_path, monkeypatch):
    _plant_secrets(monkeypatch)
    monkeypatch.setenv("TESSDATA_PREFIX", str(tmp_path / "tessdata"))

    src = tmp_path / "girdi.pdf"
    with pymupdf.open() as doc:
        doc.new_page()
        doc.save(src)
    out = tmp_path / "cikti.pdf"
    seen: dict = {}

    class FakeChild:
        stderr = io.BytesIO(b"")

        def wait(self, timeout=None):
            return 0

    @contextlib.contextmanager
    def fake_spawn(args, **kw):
        seen["args"] = args
        seen["env"] = kw["env"]
        # Çıktı dosyasını oluştur ki `ocr()` normal akışla tamamlasın.
        import json

        payload = json.loads(args[-1])
        with pymupdf.open() as doc:
            doc.new_page()
            doc.save(payload["output"])
        yield FakeChild()

    monkeypatch.setattr(ocr.proc, "spawn", fake_spawn)
    tes = tmp_path / "tes_bin" / "tesseract.exe"
    gs = tmp_path / "gs_bin" / "gswin64c.exe"
    ocr.ocr(src, out, tesseract=str(tes), ghostscript=str(gs))

    env = seen["env"]
    _assert_no_secrets(env)
    assert env["TESSDATA_PREFIX"] == str(tmp_path / "tessdata")
    assert env["PYTHONIOENCODING"] == "utf-8"
    assert env["PYTHONSAFEPATH"] == "1"
    path_val = next(v for k, v in env.items() if k.upper() == "PATH")
    assert str(tes.parent) in path_val.split(os.pathsep)
    assert str(gs.parent) in path_val.split(os.pathsep)


def test_ghostscript_subprocess_does_not_receive_secrets_or_profile(tmp_path, monkeypatch):
    _plant_secrets(monkeypatch)
    monkeypatch.setenv("DISPLAY", ":99")
    seen: dict = {}

    def fake_run_lines(args, **kw):
        seen["env"] = kw["env"]
        return 1, ""

    monkeypatch.setattr(compress.proc, "run_lines", fake_run_lines)
    compress._ghostscript("gs", tmp_path / "in.pdf", tmp_path / "gs.pdf")

    env = seen["env"]
    _assert_no_secrets(env)
    assert "DISPLAY" not in env
    assert "HOME" not in env
    assert "USERPROFILE" not in env
    assert "PATH" in {k.upper() for k in env}


def test_browser_launch_does_not_receive_secrets(tmp_path, monkeypatch):
    _plant_secrets(monkeypatch)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    seen: dict = {}

    class FakeChromium:
        def launch(self, **kw):
            seen.update(kw)
            return object()

    class FakePlaywright:
        chromium = FakeChromium()

    monkeypatch.setattr(engines, "snap_temp_base", lambda _p: tmp_path / "snap-tmp")
    browser.launch_offline(FakePlaywright(), "chromium", marker="m1")

    env = seen["env"]
    _assert_no_secrets(env)
    assert env["TMPDIR"] == str(tmp_path / "snap-tmp")
    assert any(a == f"{browser.MARKER_FLAG}=m1" for a in seen["args"])
    if engines.on_windows():
        assert "DISPLAY" not in env
    else:
        assert env["DISPLAY"] == ":0"
        assert env["WAYLAND_DISPLAY"] == "wayland-0"
