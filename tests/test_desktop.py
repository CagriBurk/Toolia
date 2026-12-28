"""Faz C: masaüstü paketi. Kod proje klasörüne bağlı değil; tek örnek; pencere kapanınca sunucu
kapanır; öksüz alt süreç kalmaz; kurulum "internetten geldi" işaretini taşımaz; sürüm tek kaynak;
LibreOffice kurulumu yalnızca bu bilgisayardan; güncelleme denetimi."""

from __future__ import annotations

import http.server
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import tomllib
import urllib.request
from pathlib import Path

import psutil
import pytest
from fastapi.testclient import TestClient

import toolia
from toolia import desktop, engines, kurulum, paths, settings, update
from toolia.api import app as app_module
from toolia.core import fonts
from toolia.jobs import workers

ROOT = Path(__file__).resolve().parents[1]


def wait_until(cond, timeout=15.0, step=0.05) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return cond()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --- proje klasörüne bağlılık ------------------------------------------------------------------


def test_version_has_single_source():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = pyproject["project"]["version"]
    package = json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "web" / "package-lock.json").read_text(encoding="utf-8"))
    assert toolia.__version__ == version
    assert package["version"] == version
    assert lock["version"] == lock["packages"][""]["version"] == version


def test_install_root_and_engine_dirs(tmp_path, monkeypatch):
    paths.install_root.cache_clear()
    monkeypatch.setenv("TOOLIA_HOME", str(tmp_path))
    try:
        assert paths.install_root() == tmp_path
        assert paths.engines_dir() == tmp_path / "motorlar"
        exe = tmp_path / "motorlar" / "tesseract" / "tesseract.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"MZ")
        # Kurulumla gelen motor PATH ve Program Files'tan önce bulunur.
        assert engines._find_executable("", ["tesseract"], [],
                                        engines._bundled("tesseract/tesseract.exe")) == exe
    finally:
        paths.install_root.cache_clear()


def test_install_root_from_marker_next_to_python(tmp_path, monkeypatch):
    (tmp_path / "python").mkdir()
    (tmp_path / paths.INSTALL_MARKER).write_text('{"version": "9.9.9"}', encoding="utf-8")
    monkeypatch.delenv("TOOLIA_HOME", raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python" / "pythonw.exe"))
    paths.install_root.cache_clear()
    try:
        assert paths.install_root() == tmp_path
        assert paths.install_info()["version"] == "9.9.9"
    finally:
        paths.install_root.cache_clear()


def test_installed_package_ignores_project_config(monkeypatch, tmp_path):
    """Kurulu pakette (proje klasörü yok) depo kökündeki config.toml aranmaz."""
    monkeypatch.delenv("TOOLIA_CONFIG", raising=False)
    monkeypatch.setattr(paths, "is_dev_checkout", lambda: False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    candidates = settings._candidate_config_files()
    assert candidates == [tmp_path / "Toolia" / "config.toml"]


def test_packaged_web_dist_wins(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "PACKAGE_DIR", tmp_path)
    assert paths.web_dist() == paths.SOURCE_ROOT / "web" / "dist"
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("<!doctype html>", encoding="utf-8")
    assert paths.web_dist() == tmp_path / "web"


def test_bundled_noto_fonts_cover_turkish():
    import pymupdf

    for key in fonts.BUNDLED:
        for bold in (False, True):
            path = fonts.font_path(key, bold)
            assert path.parent == paths.fonts_dir()
            font = pymupdf.Font(fontfile=str(path))
            assert all(font.has_glyph(ord(c)) for c in "ğüşıöçĞÜŞİÖÇ")
    assert fonts.DEFAULT_FAMILY == "noto-sans"
    assert (paths.fonts_dir() / "OFL.txt").is_file()


# --- masaüstü başlatıcı ------------------------------------------------------------------------


def test_window_command_is_isolated_app_window(tmp_path):
    cmd = desktop.window_command("msedge.exe", "http://127.0.0.1:1", tmp_path / "p")
    assert cmd[1] == "--app=http://127.0.0.1:1"
    assert f"--user-data-dir={tmp_path / 'p'}" in cmd
    assert "--disable-background-mode" in cmd  # pencere kapanınca süreç kalmasın


def test_pick_port_falls_back_when_busy():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        busy = s.getsockname()[1]
        assert desktop.pick_port(busy) != busy
    free = _free_port()
    assert desktop.pick_port(free) == free


class FakeWindow:
    """Edge penceresi yerine: `close()` çağrılınca "kullanıcı pencereyi kapattı"."""

    def __init__(self):
        self.closed = threading.Event()

    def wait(self):
        self.closed.wait(30)
        return 0

    def poll(self):
        return 0 if self.closed.is_set() else None


def _config(tmp_path: Path, port: int) -> Path:
    cfg = tmp_path / "config.toml"
    data = str(tmp_path / "veri").replace("\\", "/")
    cfg.write_text(f'data_dir = "{data}"\nport = {port}\n', encoding="utf-8")
    return cfg


def test_app_runs_until_window_closes_and_is_single_instance(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop, "kill_children_on_exit", lambda: False)  # test sürecini değil
    port = _free_port()
    cfg = _config(tmp_path, port)
    windows: list[tuple[str, FakeWindow]] = []

    def fake_open(s, url):
        w = FakeWindow()
        windows.append((url, w))
        return w

    monkeypatch.setattr(desktop, "open_window", fake_open)
    result: list[int] = []
    t = threading.Thread(target=lambda: result.append(desktop.run(cfg)), daemon=True)
    t.start()
    assert wait_until(lambda: windows, 30), "pencere açılmadı"
    url = windows[0][0]
    assert url == f"http://127.0.0.1:{port}" and desktop.is_our_server(url)
    lock = tmp_path / "veri" / desktop.LOCK_NAME
    assert json.loads(lock.read_text(encoding="utf-8"))["port"] == port
    # İkinci açılış: yeni sunucu değil, aynı sunucuya yeni pencere.
    assert desktop.run(cfg) == 0
    assert len(windows) == 2 and windows[1][0] == url
    windows[0][1].closed.set()  # kullanıcı pencereyi kapattı
    t.join(20)
    assert result == [0]
    assert not desktop.is_our_server(url, timeout=1)
    assert not lock.exists()


def test_restart_moves_to_new_port_and_keeps_window(tmp_path, monkeypatch):
    """Ayarlar'da port değişip "Şimdi yeniden başlat" denince: eski sunucu kapanır, yenisi yeni
    portta açılır, pencere açık kalır (yeni pencere açılmaz), ayar dosyaya yazılmıştır."""
    import httpx

    from toolia.settings import load_settings

    monkeypatch.setattr(desktop, "kill_children_on_exit", lambda: False)
    port, new_port = _free_port(), _free_port()
    cfg = _config(tmp_path, port)
    windows: list[tuple[str, FakeWindow]] = []

    def fake_open(s, url):
        w = FakeWindow()
        windows.append((url, w))
        return w

    monkeypatch.setattr(desktop, "open_window", fake_open)
    result: list[int] = []
    t = threading.Thread(target=lambda: result.append(desktop.run(cfg)), daemon=True)
    t.start()
    assert wait_until(lambda: windows, 30), "pencere açılmadı"
    old_url = windows[0][0]
    with httpx.Client(base_url=old_url, timeout=10, headers={"Origin": old_url}) as c:
        c.get("/api/session")
        assert c.get("/api/settings").json()["restart_available"] is True
        assert c.put("/api/settings", json={"port": new_port}).status_code == 200
        assert c.post("/api/restart").json() == {"url": f"http://127.0.0.1:{new_port}"}
    new_url = f"http://127.0.0.1:{new_port}"
    assert wait_until(lambda: desktop.is_our_server(new_url, timeout=1), 30), "yeni sunucu yok"
    assert not desktop.is_our_server(old_url, timeout=1)
    assert len(windows) == 1, "yeniden başlatma yeni pencere açmamalı"
    lock = tmp_path / "veri" / desktop.LOCK_NAME
    # Kilit, sunucu yanıt vermeye başladıktan hemen sonra yazılır: kısa bir bekleme.
    assert wait_until(lambda: lock.is_file()
                      and json.loads(lock.read_text(encoding="utf-8"))["port"] == new_port, 10)
    assert load_settings(cfg).port == new_port
    windows[0][1].closed.set()
    t.join(20)
    assert result == [0]
    assert not desktop.is_our_server(new_url, timeout=1) and not lock.exists()


def test_phone_mode_listens_on_local_network(tmp_path):
    from toolia.settings import Settings

    server = desktop._Server(Settings(data_dir=tmp_path / "veri", lan=True, port=_free_port()))
    assert server.server.config.host == "0.0.0.0"
    local = desktop._Server(Settings(data_dir=tmp_path / "veri2", port=_free_port()))
    assert local.server.config.host == "127.0.0.1"


def test_stale_lock_does_not_block_start(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop, "kill_children_on_exit", lambda: False)
    port = _free_port()
    cfg = _config(tmp_path, port)
    (tmp_path / "veri").mkdir()
    (tmp_path / "veri" / desktop.LOCK_NAME).write_text('{"pid": 1, "port": 9}', "utf-8")
    opened = []

    def fake_open(s, url):
        opened.append(url)
        w = FakeWindow()
        w.closed.set()
        return w

    monkeypatch.setattr(desktop, "open_window", fake_open)
    assert desktop.run(cfg) == 0
    assert opened == [f"http://127.0.0.1:{port}"]


@pytest.mark.skipif(os.name != "nt", reason="Windows iş nesnesi")
def test_children_die_when_app_is_killed(tmp_path):
    """Uygulama Görev Yöneticisi'nden zorla kapatılsa da alt süreçler (LibreOffice, OCR, Edge)
    öksüz kalmaz: iş nesnesi onları da kapatır."""
    code = (
        "import subprocess, sys, time\n"
        "from toolia import desktop\n"
        "assert desktop.kill_children_on_exit()\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
        "print(p.pid, flush=True)\n"
        "time.sleep(120)\n"
    )
    parent = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    child_pid = int(parent.stdout.readline())
    assert psutil.pid_exists(child_pid)
    parent.kill()  # zorla kapatma: Python'un hiçbir temizlik kodu çalışmaz
    parent.wait(10)
    assert wait_until(lambda: not psutil.pid_exists(child_pid), 10), "alt süreç öksüz kaldı"


# --- kurulum -----------------------------------------------------------------------------------


def _fake_package(root: Path) -> Path:
    pkg = root / "paket"
    (pkg / "python").mkdir(parents=True)
    (pkg / "python" / "pythonw.exe").write_bytes(b"MZ")
    (pkg / "motorlar").mkdir()
    (pkg / "Kaldir.cmd").write_text("@echo off", encoding="ascii")
    (pkg / kurulum.MARKER).write_text('{"version": "0.9.0"}', encoding="utf-8")
    return pkg


def _old_install(target: Path) -> Path:
    """Önceki bir Toolia kurulumu: işaret dosyası ve eski bir dosya."""
    target.mkdir(parents=True)
    (target / kurulum.MARKER).write_text('{"version": "0.8.0"}', encoding="utf-8")
    old = target / "eski.txt"
    old.write_text("önceki sürüm", encoding="utf-8")
    return old


def test_install_refuses_folder_that_is_not_a_toolia_install(tmp_path, monkeypatch):
    """`kur <hedef>` işaret dosyasına bakmadan hedefi siliyordu: yanlış klasör (Belgeler)
    verilirse içindekiler giderdi (K4)."""
    monkeypatch.setattr(kurulum, "_running_app", lambda t: False)
    pkg = _fake_package(tmp_path)
    target = tmp_path / "Belgelerim"
    target.mkdir()
    (target / "tez.docx").write_bytes(b"emek")
    assert kurulum.install(pkg, target, launch=False, shortcuts=False) == 1
    assert (target / "tez.docx").read_bytes() == b"emek"
    assert not (target / kurulum.MARKER).exists()
    # Boş klasöre kurulur.
    empty = tmp_path / "bos"
    empty.mkdir()
    assert kurulum.install(pkg, empty, launch=False, shortcuts=False) == 0


def test_update_keeps_old_install_when_copy_fails(tmp_path, monkeypatch):
    """Güncelleme atomik: kopyalama yarıda kalırsa önceki kurulum yerinde ve çalışır durur."""
    monkeypatch.setattr(kurulum, "_running_app", lambda t: False)
    pkg = _fake_package(tmp_path)
    target = tmp_path / "Programs" / "Toolia"
    old = _old_install(target)
    real_copytree = shutil.copytree

    def half_copy(src, dst, **kw):
        real_copytree(src / "python", Path(dst) / "python", **kw)
        raise OSError(28, "Diskte yer kalmadı")

    monkeypatch.setattr(kurulum.shutil, "copytree", half_copy)
    with pytest.raises(OSError):
        kurulum.install(pkg, target, launch=False, shortcuts=False)
    assert old.read_text(encoding="utf-8") == "önceki sürüm"
    assert json.loads((target / kurulum.MARKER).read_text(encoding="utf-8"))["version"] == "0.8.0"
    assert sorted(p.name for p in target.parent.iterdir()) == ["Toolia"]  # yarım kopya kalmadı


def test_uninstall_never_deletes_a_custom_data_dir(tmp_path, monkeypatch):
    """Veri klasörü ayar dosyasında başka bir yere (ör. Belgeler) çevrilmiş olabilir: kaldırma
    yalnız varsayılan Toolia veri klasörünü siler (K4)."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    monkeypatch.delenv("TOOLIA_CONFIG", raising=False)
    monkeypatch.setattr(kurulum, "_running_app", lambda t: False)
    monkeypatch.setattr(kurulum, "remove_shortcuts", lambda: None)
    monkeypatch.setattr(kurulum, "unregister_uninstall", lambda: None)
    monkeypatch.setattr(kurulum, "remove_linux_shortcuts", lambda: None)
    monkeypatch.setattr(kurulum, "spawn_detached", lambda *a, **k: None)
    custom = tmp_path / "Belgelerim"
    custom.mkdir()
    (custom / "tez.docx").write_bytes(b"emek")
    target = tmp_path / "Programs" / "Toolia"
    target.mkdir(parents=True)
    assert kurulum.uninstall(target, assume_yes=True, remove_data=True, data_dir=custom) == 0
    assert (custom / "tez.docx").read_bytes() == b"emek"


@pytest.mark.skipif(os.name != "nt", reason="NTFS akışı")
def test_install_copies_without_mark_of_the_web(tmp_path):
    pkg = _fake_package(tmp_path)
    exe = pkg / "python" / "pythonw.exe"
    with open(f"{exe}:Zone.Identifier", "w", encoding="ascii") as f:  # indirilmiş dosya
        f.write("[ZoneTransfer]\nZoneId=3\n")
    assert Path(f"{exe}:Zone.Identifier").exists()
    target = tmp_path / "Programs" / "Toolia"
    old = _old_install(target)
    assert kurulum.install(pkg, target, launch=False, shortcuts=False) == 0
    copied = target / "python" / "pythonw.exe"
    assert copied.read_bytes() == b"MZ"
    assert not Path(f"{copied}:Zone.Identifier").exists(), "MOTW kopyaya taşındı"
    assert not old.exists()  # önceki sürüm tamamen değiştirildi
    marker = json.loads((target / kurulum.MARKER).read_text(encoding="utf-8"))
    assert marker["version"] == "0.9.0" and "installed" in marker


@pytest.mark.skipif(os.name != "nt", reason="kurulum yalnızca Windows")
def test_uninstall_keeps_or_removes_data(tmp_path, monkeypatch):
    target = tmp_path / "Programs" / "Toolia"
    target.mkdir(parents=True)
    data = tmp_path / "localappdata" / "Toolia"  # varsayılan veri klasörü (yalnız o silinir)
    data.mkdir(parents=True)
    (data / "imza.png").write_bytes(b"x")
    calls = []
    monkeypatch.setattr(kurulum, "remove_shortcuts", lambda: calls.append("kisayol"))
    monkeypatch.setattr(kurulum, "unregister_uninstall", lambda: calls.append("kayit"))
    monkeypatch.setattr(kurulum, "_running_app", lambda t: False)
    # Güvenlik: gerçek veri klasörüne asla ulaşılmasın (varsayılan da geçici klasöre düşer).
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    monkeypatch.delenv("TOOLIA_CONFIG", raising=False)
    spawned = []
    monkeypatch.setattr(kurulum, "spawn_detached",
                        lambda args, **kw: spawned.append((args, kw.get("env") or {})))
    assert data.is_relative_to(tmp_path)
    assert kurulum.uninstall(target, assume_yes=True, remove_data=False, data_dir=data) == 0
    assert data.exists() and calls == ["kisayol", "kayit"]
    args, env = spawned[0]
    if os.name == "nt":  # sabit betik, yol ortam değişkeninde (M-06)
        assert args[-1] == kurulum.REMOVE_LATER_SCRIPT and str(target) not in " ".join(args)
        assert env["TOOLIA_KALDIR"] == str(target)
    else:
        assert args[-1] == str(target)
    assert kurulum.uninstall(target, assume_yes=True, remove_data=True, data_dir=data) == 0
    assert not data.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
def test_remove_later_script_takes_the_path_literally(tmp_path):
    """M-06: eski .cmd betiğinde yoldaki %DEĞİŞKEN% çift tırnakta da genişliyordu."""
    neighbour = tmp_path / "komsu"
    neighbour.mkdir()
    target = tmp_path / "Toolia %USERNAME% ’; ni pwned; ’"
    (target / "python").mkdir(parents=True)
    (target / "python" / "python.exe").write_bytes(b"MZ")
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    env["TOOLIA_KALDIR"] = str(target)
    subprocess.run([engines.windows_program(engines.POWERSHELL), "-NoProfile", "-NonInteractive",
                    "-Command", kurulum.REMOVE_LATER_SCRIPT], env=env, cwd=tmp_path,
                   check=True, capture_output=True, timeout=60)
    assert not target.exists() and neighbour.is_dir()
    assert not (tmp_path / "pwned").exists()


def test_uninstall_refuses_while_app_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(kurulum, "_running_app", lambda t: True)
    monkeypatch.setattr(kurulum, "remove_shortcuts", lambda: pytest.fail("silmemeli"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    assert kurulum.uninstall(tmp_path / "kurulum", assume_yes=True, remove_data=False,
                             data_dir=tmp_path / "veri") == 1


@pytest.mark.skipif(os.name != "nt", reason="kısayollar yalnızca Windows")
def test_shortcut_paths_include_sendto_jpg():
    links = kurulum.shortcut_paths()  # yalnızca yol hesaplar, hiçbir şey yazmaz
    assert set(links) == {"masaustu", "baslat", "gonder", "gonder_jpg", "eski_masaustu",
                          "eski_baslat"}
    assert links["masaustu"].name == "Toolia.lnk"
    assert links["eski_masaustu"].name == "PDF Atölyesi.lnk"
    assert links["eski_masaustu"].parent == links["masaustu"].parent
    assert links["gonder"].name == "PDF'e çevir.lnk"
    assert links["gonder_jpg"].name == "JPG'ye çevir.lnk"
    assert links["gonder_jpg"].parent == links["gonder"].parent  # ikisi de Gönder menüsünde
    assert set(kurulum.SENDTO_COMMANDS) <= set(links)


def _fake_links(root: Path) -> dict[str, Path]:
    """Gerçek masaüstü / Başlat / Gönder klasörleri yerine geçici klasör."""
    return {key: root / "kisayollar" / f"{key}.lnk"
            for key in ("masaustu", "baslat", "gonder", "gonder_jpg")}


@pytest.mark.skipif(os.name != "nt", reason="WScript.Shell yalnızca Windows")
def test_create_and_remove_shortcuts(tmp_path, monkeypatch):
    links = _fake_links(tmp_path)
    links["masaustu"].parent.mkdir()
    # 0.12.0 öncesi addaki kısayol (güncelleme senaryosu): yenisi yazılınca silinmeli
    links["eski_masaustu"] = tmp_path / "kisayollar" / "PDF Atölyesi.lnk"
    links["eski_masaustu"].write_bytes(b"eski")
    monkeypatch.setattr(kurulum, "shortcut_paths", lambda: links)
    refreshed = []
    monkeypatch.setattr(kurulum, "refresh_icon_cache", lambda: refreshed.append(1))
    # Yolda `’` (U+2019): PowerShell onu da dize sonu sayar. Değer betiğe gömülseydi `ni pwned`
    # (New-Item) çalışıp çalışma klasöründe dosya oluştururdu (GUVENLIK_DENETIM_RAPORU.md, G-01).
    monkeypatch.chdir(tmp_path)
    # `ł`, `Ω`: Türkçe kod sayfasında yok. WScript.Shell bunları reddediyor ya da (CI, cp1252)
    # `ğ`→`g` diye en yakın harfe çevirip yanlış hedef yazıyordu.
    target = tmp_path / "Programs" / "Çağrı'nın Ołga Ω a’; ni pwned; ’ Toolia"
    versioned = target / "simgeler" / "toolia-0.12.2.ico"  # sürüm adlı simge (önbellek)
    versioned.parent.mkdir(parents=True)
    versioned.write_bytes(b"ico")
    (target / "python").mkdir()  # kurulumda kısayoldan önce kopyalanır
    for exe in ("python.exe", "pythonw.exe"):
        (target / "python" / exe).write_bytes(b"MZ")
    kurulum.create_shortcuts(target)
    assert not (tmp_path / "pwned").exists(), "yol PowerShell komutu olarak çalıştı"
    assert refreshed == [1]  # Windows simge önbelleği yenilendi
    assert not links["eski_masaustu"].exists()
    assert all(p.is_file() for k, p in links.items() if not k.startswith("eski_"))
    # Kısayolu dosya biçiminden (MS-SHLLINK) oku: WScript.Shell okurken de kod sayfasına çevirir.
    lnk = links["gonder_jpg"].read_bytes()
    show_cmd = int.from_bytes(lnk[0x3C:0x40], "little")

    def has(text: str) -> bool:
        return text.encode("utf-16-le") in lnk

    # .cmd değil, doğrudan python.exe: dosya yolları cmd.exe'den geçmez (güvenlik adım 1)
    assert has(str(target / "python" / "python.exe")), "hedef Unicode olarak yazılmadı"
    assert has("-I -m toolia.gonder_menu jpg")
    assert show_cmd == 7  # simge durumunda, etkinleştirmeden
    assert has(str(versioned))
    assert has("Seçili resimleri JPG'ye çevirir")
    desktop = links["masaustu"].read_bytes()
    assert str(target / "python" / "pythonw.exe").encode("utf-16-le") in desktop
    kurulum.remove_shortcuts()
    assert not any(p.exists() for p in links.values())


@pytest.mark.skipif(os.name != "nt", reason="kurulum yalnızca Windows")
def test_update_install_recreates_shortcuts(tmp_path, monkeypatch):
    """Eski sürümün üzerine kurulum da kısayolları baştan yazar (yeni "JPG'ye çevir" gelir)."""
    pkg = _fake_package(tmp_path)
    target = tmp_path / "Programs" / "Toolia"
    _old_install(target)
    calls = []
    monkeypatch.setattr(kurulum, "_running_app", lambda t: False)
    monkeypatch.setattr(kurulum, "create_shortcuts", lambda t: calls.append(("kisayol", t)))
    monkeypatch.setattr(kurulum, "register_uninstall", lambda t, v: calls.append(("kayit", v)))
    assert kurulum.install(pkg, target, launch=False) == 0
    assert calls == [("kisayol", target), ("kayit", "0.9.0")]


def test_package_writes_launchers(tmp_path):
    import importlib.util

    spec = importlib.util.spec_from_file_location("derle", ROOT / "paket" / "derle.py")
    derle = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(derle)
    derle.write_launchers(tmp_path)
    assert {p.name for p in tmp_path.iterdir()} == {"Kur.cmd", "Kaldir.cmd"}
    raw = (tmp_path / "Kur.cmd").read_bytes()
    text = raw.decode("ascii")  # cmd.exe için ASCII, BOM'suz
    assert "\r\n" in text and "\n" not in text.replace("\r\n", "")
    assert text.startswith("@echo off\r\nchcp 65001 >nul\r\n")
    assert '"%~dp0python\\python.exe" -I -m toolia.kurulum kur\r\n' in text
    # Hiçbir başlatıcı argüman aktarmaz: cmd.exe argümandaki `&`'yi komut ayırıcı sayar
    for name in ("Kur.cmd", "Kaldir.cmd"):
        body = (tmp_path / name).read_text(encoding="ascii")
        assert "%*" not in body and "%1" not in body, name


# --- LibreOffice kurulumu ve güncelleme ----------------------------------------------------------


@pytest.fixture
def app(settings_fixture=None):  # noqa: PT004
    return None


def _client(tmp_path, monkeypatch, host="127.0.0.1"):
    from toolia.settings import Settings

    monkeypatch.setattr(engines, "detect_all", lambda _s: [])
    s = Settings(data_dir=tmp_path / "veri", allowed_hosts=["127.0.0.1", "localhost",
                                                           "testserver"])
    return TestClient(app_module.create_app(s, start_background=False), client=(host, 5000))


def test_libreoffice_install_job(tmp_path, monkeypatch):
    calls = []

    def fake_run(args, *, timeout, **kw):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, b"Successfully installed", b"")

    monkeypatch.setattr(workers.engines, "find_on_path", lambda name: r"C:\winget.exe")
    from toolia import proc
    monkeypatch.setattr(proc, "run", fake_run)
    with _client(tmp_path, monkeypatch) as c:
        c.get("/api/session")
        r = c.post("/api/jobs", json={"type": "install_engine", "engine": "libreoffice"})
        assert r.status_code == 200, r.text
        job = c.app.state.jobs.wait(r.json()["id"], 10)
        assert job.status == "bitti", job.error
    assert calls and "TheDocumentFoundation.LibreOffice" in calls[0]
    assert "--silent" in calls[0] and "--accept-package-agreements" in calls[0]


def test_libreoffice_install_failure_is_reported(tmp_path, monkeypatch):
    from toolia import proc
    monkeypatch.setattr(workers.engines, "find_on_path", lambda name: r"C:\winget.exe")
    monkeypatch.setattr(proc, "run", lambda args, **kw: subprocess.CompletedProcess(
        args, 5, b"", b"Installer failed with exit code: 1603"))
    with _client(tmp_path, monkeypatch) as c:
        c.get("/api/session")
        job_id = c.post("/api/jobs", json={"type": "install_engine",
                                           "engine": "libreoffice"}).json()["id"]
        job = c.app.state.jobs.wait(job_id, 10)
    assert job.status == "hata" and "1603" in job.error


def test_install_job_rejected_from_other_devices(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch, host="192.168.1.50") as c:
        r = c.post("/api/jobs", json={"type": "install_engine", "engine": "libreoffice"},
                   cookies={})
        assert r.status_code in (400, 403)


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.mark.parametrize(("tag", "newer"), [("v1.0.0", True), ("v0.9.0", False),
                                            ("0.8.5", False)])
def test_update_check(monkeypatch, tag, newer):
    body = json.dumps({"tag_name": tag, "html_url": "https://example/r"}).encode()
    seen = []

    def fake_urlopen(req, timeout):
        seen.append(req.full_url)
        return _Resp(body)

    monkeypatch.setattr(update.urllib.request, "urlopen", fake_urlopen)
    r = update.check("0.9.0")
    assert r["newer"] is newer and r["latest"] == tag.lstrip("v")
    assert seen == [update.LATEST_URL]


@pytest.mark.parametrize(("current", "tag", "newer"), [("0.9.1", "v0.10.0", True),
                                                       ("0.10.0", "v0.9.1", False),
                                                       ("0.10.0", "v0.10.0", False)])
def test_update_check_compares_numbers_not_text(monkeypatch, current, tag, newer):
    """Metin olarak "0.10" < "0.9" olurdu: 0.9.1 kuranlar 0.10.0'ı göremezdi."""
    body = json.dumps({"tag_name": tag}).encode()
    monkeypatch.setattr(update.urllib.request, "urlopen", lambda req, timeout: _Resp(body))
    assert update.check(current)["newer"] is newer


def test_update_check_offline(monkeypatch):
    def offline(req, timeout):
        raise OSError("ağ yok")

    monkeypatch.setattr(update.urllib.request, "urlopen", offline)
    r = update.check("0.9.0")
    assert r["newer"] is False and "ulaşılamadı" in r["message"]


def test_installer_output_survives_cp1252_pipe():
    """Kurulum çıktısı boruya giderse (cp1252) "→", "ı" yazdırmak çöktürmemeli (denemede oldu)."""
    env = dict(os.environ, PYTHONIOENCODING="cp1252", TOOLIA_KURULUM_BEKLEME="0")
    r = subprocess.run([sys.executable, "-m", "toolia.kurulum"], capture_output=True,
                       env=env, timeout=60)
    assert r.returncode == 2, r.stderr.decode("utf-8", "replace")
    assert "Kullanım" in r.stdout.decode("utf-8")


@pytest.mark.skipif(os.name != "nt", reason="kurulum yalnızca Windows")
def test_install_removes_legacy_pdf_atolyesi(tmp_path, monkeypatch):
    """0.12.0: "PDF Atölyesi" kurulumu (Programs\PdfAtolyesi) yenisi kurulunca kaldırılır;
    yalnız eski işaret dosyasını taşıyan klasör silinir."""
    pkg = _fake_package(tmp_path)
    programs = tmp_path / "Programs"
    old = programs / kurulum.LEGACY_DIR_NAME
    old.mkdir(parents=True)
    (old / kurulum.LEGACY_MARKER).write_text("{}", encoding="utf-8")
    (old / "eski.txt").write_text("x", encoding="utf-8")
    calls = []
    monkeypatch.setattr(kurulum, "create_shortcuts", lambda t: calls.append("kisayol"))
    monkeypatch.setattr(kurulum, "register_uninstall", lambda t, v: calls.append("kayit"))
    monkeypatch.setattr(kurulum, "unregister_uninstall",
                        lambda key=kurulum.UNINSTALL_KEY: calls.append(key))
    monkeypatch.setattr(kurulum, "_running_app", lambda t: False)
    assert kurulum.install(pkg, programs / "Toolia", launch=False) == 0
    assert not old.exists()
    assert calls == ["kisayol", "kayit", kurulum.LEGACY_UNINSTALL_KEY]

    # İşaret dosyası olmayan aynı adlı klasör (başka bir şey) silinmez
    stranger = programs / kurulum.LEGACY_DIR_NAME
    stranger.mkdir()
    (stranger / "baska.txt").write_text("x", encoding="utf-8")
    assert kurulum.install(pkg, programs / "Toolia", launch=False) == 0
    assert (stranger / "baska.txt").exists()


@pytest.mark.skipif(os.name != "nt", reason="kurulum yalnızca Windows")
def test_install_waits_while_legacy_app_runs(tmp_path, monkeypatch):
    pkg = _fake_package(tmp_path)
    old = tmp_path / "Programs" / kurulum.LEGACY_DIR_NAME
    old.mkdir(parents=True)
    (old / kurulum.LEGACY_MARKER).write_text("{}", encoding="utf-8")
    monkeypatch.setattr(kurulum, "_running_app", lambda t: t == old)
    assert kurulum.install(pkg, tmp_path / "Programs" / "Toolia", launch=False,
                           shortcuts=False) == 1
    assert old.exists() and not (tmp_path / "Programs" / "Toolia").exists()


def test_prune_removes_only_unused_parts(tmp_path):
    """Paketten çıkarılan parçalar: yalnız PRUNE'dakiler; aynı kütüphanenin geri kalanı kalır."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("derle", ROOT / "paket" / "derle.py")
    derle = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(derle)
    site = tmp_path / "site-packages"
    gone = ["pymupdf/layout/model.onnx", "pymupdf/mupdf-devel/include/x.h",
            "onnxruntime/capi/x.dll", "onnxruntime-1.31.1.dist-info/METADATA",
            "networkx/__init__.py", "google/protobuf/__init__.py", "google/_upb/x.pyd",
            "protobuf-7.36.2.dist-info/METADATA", "cv2/opencv_videoio_ffmpeg500_64.dll",
            "numpy/lib/tests/test_x.py", "numpy/lib/a.pyi", "PIL/_avif.cp311-win_amd64.pyd",
            "pymupdf4llm/__init__.py", "playwright/driver/package/lib/vite/x.js"]
    kept = ["pymupdf/__init__.py", "pymupdf/_mupdf.pyd", "cv2/cv2.pyd", "numpy/__init__.py",
            "playwright/driver/package/lib/server/x.js"]
    for rel in gone + kept:
        (site / rel).parent.mkdir(parents=True, exist_ok=True)
        (site / rel).write_bytes(b"x" * 10)
    assert derle.prune_unused(site) == 10 * len(gone)
    assert not any((site / rel).exists() for rel in gone)
    assert all((site / rel).exists() for rel in kept)
    assert not (site / "google").exists()  # boş kalan ad alanı klasörü de gider
    assert derle.prune_unused(site) == 0  # ikinci kez: yapacak iş yok


def test_package_bytecode_survives_installation(tmp_path):
    """Zip'e giren `.pyc`ler kaynağın değişiklik zamanına bağlıydı; kurulum zamanı korumadığı için
    hepsi geçersiz kalıyor, ilk açılış ~3 sn uzuyordu."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("derle", ROOT / "paket" / "derle.py")
    derle = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(derle)
    site = tmp_path / "site"
    site.mkdir()
    (site / "modul.py").write_text("x = 1\n", encoding="utf-8")
    (site / "hic_yuklenmeyen.py").write_text("y = 1\n", encoding="utf-8")
    code = f"import sys; sys.path.insert(0, {str(site)!r}); import modul"
    subprocess.run([sys.executable, "-c", code], check=True,
                   env={k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"})
    derle.freeze_bytecode(Path(sys.executable), site)
    cached = list((site / "__pycache__").glob("*.pyc"))
    assert len(cached) == 1  # yalnız denemede yüklenenler: paket büyümesin
    data = cached[0].read_bytes()
    assert int.from_bytes(data[4:8], "little") == 0b01  # özete bağlı, denetlenmeyen
    assert str(tmp_path).encode() not in data  # derleyenin klasörü pakete yazılmaz


def test_icon_path_prefers_versioned_icon(tmp_path):
    """0.12.1'de simge yolu sabitti; Windows önbelleği güncellemeden sonra eski simgeyi
    gösterdi. Sürüm adlı simge varsa o kullanılır, yoksa (eski paket) toolia.ico."""
    target = tmp_path / "Toolia"
    (target / "simgeler").mkdir(parents=True)
    assert kurulum.icon_path(target) == target / "simgeler" / "toolia.ico"
    (target / "simgeler" / "toolia-0.12.2.ico").write_bytes(b"x")
    assert kurulum.icon_path(target) == target / "simgeler" / "toolia-0.12.2.ico"


def test_make_icon_names_icon_with_version(tmp_path):
    import importlib.util

    spec = importlib.util.spec_from_file_location("derle", ROOT / "paket" / "derle.py")
    derle = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(derle)
    derle.make_icon(tmp_path / "simgeler", "9.9.9")
    assert [p.name for p in (tmp_path / "simgeler").iterdir()] == ["toolia-9.9.9.ico"]
    assert kurulum.icon_path(tmp_path) == tmp_path / "simgeler" / "toolia-9.9.9.ico"


# --- Linux masaüstü, yerel bütünleşme ve kurulum ----------------------------------------------


def test_linux_window_command_sets_wm_class(tmp_path, monkeypatch):
    monkeypatch.setattr(engines, "on_windows", lambda: False)
    cmd = desktop.window_command("/usr/bin/google-chrome", "http://127.0.0.1:8790", tmp_path / "p")
    assert "--class=Toolia" in cmd
    assert "--disable-features=msEdgeStartupBoost" not in cmd
    edge_cmd = desktop.window_command("/usr/bin/microsoft-edge", "http://127.0.0.1:8790",
                                      tmp_path / "p")
    assert "--disable-features=msEdgeStartupBoost" in edge_cmd and "--class=Toolia" in edge_cmd


def test_linux_open_window_falls_back_to_xdg_open(tmp_path, monkeypatch):
    from toolia.settings import Settings

    monkeypatch.setattr(engines, "on_windows", lambda: False)
    monkeypatch.setattr(desktop.engines, "detect_browser",
                        lambda s: engines.EngineStatus("browser", "Chrome", False, ""))
    monkeypatch.setattr(desktop.engines, "find_on_path",
                        lambda n: Path("/usr/bin/xdg-open") if n == "xdg-open" else None)
    spawned = []
    monkeypatch.setattr(kurulum, "spawn_detached", lambda args, **kw: spawned.append(args))
    assert desktop.open_window(Settings(data_dir=tmp_path), "http://127.0.0.1:8790") is None
    assert spawned == [[str(Path("/usr/bin/xdg-open")), "http://127.0.0.1:8790"]]


def test_linux_message_box_uses_zenity(monkeypatch):
    calls = []
    monkeypatch.setattr(engines, "on_windows", lambda: False)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(desktop.engines, "find_on_path",
                        lambda n: Path("/usr/bin/zenity") if n == "zenity" else None)
    monkeypatch.setattr(desktop.subprocess, "run", lambda args, **kw: calls.append(args))
    desktop.message_box("Hata oluştu", title="Toolia", error=True)
    assert calls and "--error" in calls[0] and "--text=Hata oluştu" in calls[0]


def test_windows_pick_folder_passes_values_outside_the_script(monkeypatch):
    """Klasör seçme betiği sabittir; başlangıç klasörü ve açıklama ortam değişkeniyle geçer.
    Önceden `'` ikilenerek gömülüyordu, `’` (U+2019) dizeden çıkıp komut çalıştırıyordu
    (GUVENLIK_DENETIM_RAPORU.md, G-01)."""
    import base64

    from toolia import native

    monkeypatch.setattr(engines, "on_windows", lambda: True)
    calls = []

    def fake_run(cmd, **kw):
        calls.append((cmd, kw["env"]))
        return subprocess.CompletedProcess(cmd, 0, b"C:\\Notlar\r\n", b"")

    monkeypatch.setattr(native.subprocess, "run", fake_run)
    evil = r"C:\a’; ni pwned; ’"
    assert native.pick_folder(evil, "Kasa’yı seç") == r"C:\Notlar"
    cmd, env = calls[0]
    script = base64.b64decode(cmd[cmd.index("-EncodedCommand") + 1]).decode("utf-16-le")
    assert script == native._PICK_SCRIPT and "pwned" not in script
    assert env["TOOLIA_BASLANGIC"] == evil and env["TOOLIA_ACIKLAMA"] == "Kasa’yı seç"
    assert "PSModulePath" not in env


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
def test_pick_folder_script_reads_values_as_data(tmp_path, monkeypatch):
    """Betiğin değer okuyan kısmı gerçek PowerShell'de: `’` içeren klasör adı veri kalır."""
    from toolia import native

    head = native._PICK_SCRIPT.split("if ($d.ShowDialog")[0]  # pencere açılmadan
    script = head + '"$start|$($d.SelectedPath)|$($d.Description)"'
    folder = tmp_path / "a’; ni pwned; ’"
    folder.mkdir()
    monkeypatch.chdir(tmp_path)
    env = native._clean_env()
    env.update(TOOLIA_BASLANGIC=str(folder), TOOLIA_ACIKLAMA="Kasa’yı seç")
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                         capture_output=True, encoding="utf-8", env=env, check=True).stdout
    assert out.strip() == f"{folder}|{folder}|Kasa’yı seç"
    assert not (tmp_path / "pwned").exists()


def test_linux_kdialog_gets_an_absolute_start_folder(tmp_path, monkeypatch):
    """`-` ile başlayan göreli klasör adı kdialog'a seçenek olarak geçmez."""
    from toolia import native

    monkeypatch.setattr(engines, "on_windows", lambda: False)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(native.engines, "find_on_path",
                        lambda n: Path("/usr/bin/kdialog") if n == "kdialog" else None)
    calls = []
    monkeypatch.setattr(native.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or
                        subprocess.CompletedProcess(cmd, 1, b"", b""))
    (tmp_path / "--help").mkdir()
    monkeypatch.chdir(tmp_path)
    native.pick_folder("--help", "Seç")
    assert calls[0][2] == str((tmp_path / "--help").resolve())


def test_linux_native_pick_folder_and_reveal(tmp_path, monkeypatch):
    from toolia import native

    monkeypatch.setattr(engines, "on_windows", lambda: False)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(native.engines, "find_on_path",
                        lambda n: Path(f"/usr/bin/{n}") if n in ("zenity", "xdg-open") else None)
    monkeypatch.setattr(native.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(
        cmd, 0, b"/home/u/Notlar\n", b""))
    assert native.is_available() is True
    assert native.pick_folder(str(tmp_path), "Seç") == "/home/u/Notlar"

    monkeypatch.setattr(native.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(
        cmd, 1, b"", b""))
    assert native.pick_folder(str(tmp_path), "Seç") is None

    opened = []
    monkeypatch.setattr(native.subprocess, "Popen", lambda cmd, **kw: opened.append(cmd))
    target = tmp_path / "cikti.pdf"
    target.write_bytes(b"x")
    native.reveal(target)
    assert opened == [[str(Path("/usr/bin/xdg-open")), str(tmp_path)]]


def test_package_root_supports_linux_bin_layout(tmp_path, monkeypatch):
    py = tmp_path / "python" / "bin" / "python3"
    py.parent.mkdir(parents=True)
    py.write_bytes(b"")
    (tmp_path / kurulum.MARKER).write_text('{"version": "0.14.0"}', encoding="utf-8")
    monkeypatch.setattr(kurulum.sys, "executable", str(py))
    assert kurulum.package_root() == tmp_path


def test_linux_shortcuts_and_distro_commands(tmp_path, monkeypatch):
    home = tmp_path / "home"
    target = home / ".local" / "opt" / "toolia"
    (target / "simgeler").mkdir(parents=True)
    (target / "simgeler" / "toolia-256.png").write_bytes(b"PNG")
    monkeypatch.setattr(engines, "find_on_path", lambda n: None)

    kurulum.create_linux_shortcuts(target, home=home)
    links = kurulum.linux_shortcut_paths(home)
    assert links["bin"].is_file() and "-I -m toolia" in links["bin"].read_text(encoding="utf-8")
    desktop_text = links["desktop_entry"].read_text(encoding="utf-8")
    assert "StartupWMClass=Toolia" in desktop_text and "Icon=toolia" in desktop_text
    assert links["icon"].read_bytes() == b"PNG"

    kurulum.remove_linux_shortcuts(home=home)
    assert not links["bin"].exists() and not links["desktop_entry"].exists()
    assert not links["icon"].exists()

    assert kurulum.detect_linux_pkg_manager('ID=ubuntu\nID_LIKE=debian\n') == "apt"
    assert kurulum.detect_linux_pkg_manager('ID=fedora\n') == "dnf"
    assert kurulum.detect_linux_pkg_manager('ID=arch\n') == "pacman"

    missing = [
        engines.EngineStatus("libreoffice", "LibreOffice", False, ""),
        engines.EngineStatus(
            "tesseract", "Tesseract", True, "", problems=["Eksik dil paketi: tur"]
        ),
        engines.EngineStatus("ghostscript", "Ghostscript", True, ""),
    ]
    apt_cmd = kurulum.linux_missing_engine_command(missing, "apt")
    assert apt_cmd is not None and "libreoffice-writer" in apt_cmd
    assert "tesseract-ocr-tur" in apt_cmd and "ghostscript" not in apt_cmd
    dnf_cmd = kurulum.linux_missing_engine_command(missing, "dnf")
    assert dnf_cmd is not None and "tesseract-langpack-tur" in dnf_cmd


def test_package_writes_linux_launchers(tmp_path):
    import importlib.util

    spec = importlib.util.spec_from_file_location("derle", ROOT / "paket" / "derle.py")
    derle = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(derle)
    derle.write_linux_launchers(tmp_path)
    assert {p.name for p in tmp_path.iterdir()} == {"kur.sh", "kaldir.sh"}
    for name in ("kur.sh", "kaldir.sh"):
        raw = (tmp_path / name).read_bytes()
        assert b"\r\n" not in raw
        text = raw.decode("utf-8")
        assert text.startswith("#!/bin/sh\n") and "-I -m toolia.kurulum" in text
        assert '"$@"' not in text


def test_miktex_install_job_prepares_miktex(tmp_path, monkeypatch):
    from toolia import proc
    from toolia.convert import latex

    calls = []
    monkeypatch.setattr(workers.engines, "find_on_path", lambda name: r"C:\winget.exe")
    def fake_run(args, **kw):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, b"Successfully installed", b"")

    monkeypatch.setattr(proc, "run", fake_run)
    monkeypatch.setattr(workers.engines, "find_tex", lambda _o="": tmp_path / "pdflatex.exe")
    monkeypatch.setattr(latex, "configure_miktex", lambda tex: ["cm-super kurulamadı"])
    with _client(tmp_path, monkeypatch) as c:
        c.get("/api/session")
        r = c.post("/api/jobs", json={"type": "install_engine", "engine": "miktex"})
        job = c.app.state.jobs.wait(r.json()["id"], 10)
    assert job.status == "bitti", job.error
    assert "MiKTeX.MiKTeX" in calls[0]
    assert any("MiKTeX kuruldu" in w for w in job.warnings)
    assert "cm-super kurulamadı" in job.warnings


def _write_lock(tmp_path: Path, port: int) -> settings.Settings:
    s = settings.Settings(data_dir=tmp_path)
    (tmp_path / desktop.LOCK_NAME).write_text(json.dumps({"pid": 1, "port": port}),
                                              encoding="utf-8")
    return s


def test_stale_lock_does_not_delay_startup(tmp_path: Path):
    """Zorla kapatılan uygulamanın kilidi kalır. Windows kapalı porta bağlanmayı ~2 sn dener;
    pencere o kadar geç açılıyordu."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        closed = s.getsockname()[1]
    started = time.monotonic()
    assert desktop.running_url(_write_lock(tmp_path, closed)) is None
    assert time.monotonic() - started < 1


def test_running_app_in_phone_mode_is_found(tmp_path: Path, monkeypatch):
    """Telefon modunda sunucu 0.0.0.0'ı dinler. Windows'ta 127.0.0.1'e `bind` o sırada da
    başarılı olur, yani `port_free` True döner; karar ona dayansaydı ikinci uygulama açılırdı.
    (Test ağa port açmasın diye durum taklit edilir.)"""
    monkeypatch.setattr(desktop, "port_free", lambda _port: True)

    class Health(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"app": "toolia"}')

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Health) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.server_address[1]
        try:
            assert desktop.running_url(_write_lock(tmp_path, port)) == f"http://127.0.0.1:{port}"
        finally:
            srv.shutdown()


def test_window_opens_before_server_is_ready(tmp_path: Path, monkeypatch):
    """Pencere (Edge) sunucunun içe aktarılmasını beklemeden açılır: port önce dinlenir, sayfa
    isteği sunucu hazır olana kadar sırada bekler."""
    order: list[str] = []
    real_create = app_module.create_app

    def slow_create(s):
        order.append("sunucu")
        return real_create(s)

    class Window:
        def poll(self):
            return 0 if answered.is_set() else None

    answered = threading.Event()
    pages: list[int] = []

    def fake_open(_settings, url):
        order.append("pencere")

        def browse():
            with urllib.request.urlopen(url, timeout=30) as r:  # noqa: S310 — kendi sunucumuz
                pages.append(r.status)
            answered.set()

        threading.Thread(target=browse, daemon=True).start()
        return Window()

    monkeypatch.setattr(app_module, "create_app", slow_create)
    monkeypatch.setattr(desktop, "open_window", fake_open)
    monkeypatch.setattr(desktop, "kill_children_on_exit", lambda: False)
    cfg = tmp_path / "config.toml"
    cfg.write_text(f"data_dir = '{tmp_path / 'veri'}'\nport = {_free_port()}\n",
                   encoding="utf-8")
    assert desktop.run(cfg) == 0
    assert order == ["pencere", "sunucu"] and pages == [200]


def test_window_closes_if_server_cannot_start(tmp_path: Path, monkeypatch):
    killed, messages = [], []

    class Window:
        def poll(self):
            return None

        def terminate(self):
            killed.append(1)

    def broken(_settings):
        raise RuntimeError("bozuk kurulum")

    monkeypatch.setattr(app_module, "create_app", broken)
    monkeypatch.setattr(desktop, "open_window", lambda _s, _u: Window())
    monkeypatch.setattr(desktop, "message_box", lambda text, **k: messages.append(text))
    monkeypatch.setattr(desktop, "kill_children_on_exit", lambda: False)
    cfg = tmp_path / "config.toml"
    cfg.write_text(f"data_dir = '{tmp_path / 'veri'}'\nport = {_free_port()}\n",
                   encoding="utf-8")
    assert desktop.run(cfg) == 1
    assert killed == [1] and "başlatılamadı" in messages[0]
    assert not (tmp_path / "veri" / desktop.LOCK_NAME).exists()


def test_second_start_waits_for_the_one_still_starting(tmp_path: Path, monkeypatch):
    """İki kez çift tıklama: ikinci açılış, sunucusu daha hazırlanan ilkini bulur."""
    s = settings.Settings(data_dir=tmp_path, port=_free_port())
    sock = desktop._listen(s)
    desktop._write_lock(s)

    def answer_late():
        conn, _ = sock.accept()  # `_listening` denemesi
        conn.close()
        conn, _ = sock.accept()
        conn.recv(4096)
        time.sleep(2.5)
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 17\r\n\r\n{\"app\": \"toolia\"}")
        conn.close()

    t = threading.Thread(target=answer_late, daemon=True)
    t.start()
    try:
        assert desktop.running_url(s) == f"http://127.0.0.1:{s.port}"
    finally:
        sock.close()
        t.join(5)
