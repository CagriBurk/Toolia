"""Güvenlik adım 8: yerel sunucu (GUVENLIK_PLANI.md).

1. Origin denetimi yalnızca sunucu adına bakıyordu: aynı bilgisayardaki başka bir yerel sitenin
   (`http://127.0.0.1:3000`) sayfası değiştirici istek atabilirdi (çerez SameSite açısından aynı
   site; port sayılmaz). Artık Origin, Host başlığıyla birebir (şema + sunucu + port) aynı olmalı.
2. Paylaşılan Windows bilgisayarında başka bir kullanıcı 127.0.0.1:8790'dan oturum çerezini
   alabilirdi. Artık bağlantının istemci ucundaki sürecin sahibi denetlenir.
3. Bu denetim `X-Forwarded-For: 127.0.0.1` ile atlatılıyordu (GUVENLIK_DENETIM_RAPORU.md, G-02):
   uvicorn istemciyi `("127.0.0.1", 0)` yapıyor, tabloda bulunmayan bağlantıya izin veriliyordu.
   Artık sunucu vekil başlıklarına bakmaz, denetim kapalı başarısızdır.
"""

from __future__ import annotations

import os
import socket
import sys

import httpx
import psutil
import pytest
from fastapi.testclient import TestClient

from toolia import native
from toolia.api import app as app_module
from toolia.settings import Settings

URL = "/api/md/snippets"


@pytest.fixture
def local(settings: Settings):
    app = app_module.create_app(settings, start_background=False)
    with TestClient(app, base_url="http://127.0.0.1:8790", client=("127.0.0.1", 5000)) as c:
        assert c.get("/api/session").status_code == 200
        yield c


@pytest.mark.parametrize(("origin", "ok"), [
    ("http://127.0.0.1:8790", True),
    ("http://127.0.0.1:3000", False),  # aynı bilgisayardaki başka yerel site
    ("http://localhost:8790", False),  # başka köken (Host 127.0.0.1:8790)
    ("https://127.0.0.1:8790", False),
    ("http://127.0.0.1", False),
    ("null", False),
    ("http://kotu-site.example", False),
])
def test_origin_must_match_exactly(local, origin, ok):
    r = local.post(URL, json={"name": f"ad {origin[-4:]}", "body": "x"},
                   headers={"Origin": origin})
    assert (r.status_code != 403) is ok, (origin, r.status_code, r.text)


def test_m03_changing_request_without_origin_is_refused(local):
    """Origin'siz değiştiren istek kabul ediliyordu. Güncel tarayıcılar GET/HEAD dışındaki her
    isteğe Origin koyar; uygulamayı çağıran tarayıcı dışı bir istemci yok."""
    r = local.post(URL, json={"name": "kökensiz", "body": "x"}, headers={"Origin": ""})
    assert r.status_code == 403
    assert local.get(URL).status_code == 200  # okuma isteği Origin taşımaz


@pytest.mark.parametrize(("site", "ok"), [("same-origin", True), ("none", True),
                                          ("same-site", False), ("cross-site", False)])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_m03_sec_fetch_site_must_be_same_origin(local, site, ok, method):
    """Aynı bilgisayardaki başka bir yerel sitenin (`127.0.0.1:3000`) sayfası SameSite açısından
    "aynı site"dir: Strict çerez gider. Oradan atılan GET (`<img src=…/api/engines?refresh=true>`)
    oturumla çalışıyordu. Chromium bunu `Sec-Fetch-Site: same-site` ile bildirir."""
    r = local.request(method, URL, headers={"Sec-Fetch-Site": site},
                      json={"name": f"ad {site}", "body": "x"} if method == "POST" else None)
    assert (r.status_code != 403) is ok, (site, method, r.status_code, r.text)


def test_other_windows_user_gets_no_session(settings, monkeypatch):
    calls = []

    def other_user(ip, port):
        calls.append((ip, port))
        return False

    monkeypatch.setattr(native, "loopback_peer_is_same_user", other_user)
    app = app_module.create_app(settings, start_background=False)
    with TestClient(app, client=("127.0.0.1", 5000)) as c:
        r = c.get("/api/session")
        assert r.status_code == 403 and "başka bir kullanıcı hesabı" in r.json()["detail"]
        assert c.get("/").status_code == 403
        assert "pa_oturum" not in c.cookies
        assert c.get("/api/files").status_code == 403
    assert calls and calls[0] == ("127.0.0.1", 5000)


def test_lan_device_is_not_subject_to_the_windows_user_check(settings, monkeypatch):
    monkeypatch.setattr(native, "loopback_peer_is_same_user",
                        lambda ip, port: pytest.fail("yerel ağ isteğinde çağrılmamalı"))
    app = app_module.create_app(settings, start_background=False)
    with TestClient(app, client=("192.168.1.50", 5000)) as c:
        c.get("/api/session")


CHECKED = os.name == "nt" or sys.platform.startswith("linux")


@pytest.mark.gercek_soket
@pytest.mark.skipif(not CHECKED, reason="süreç sahibi denetimi yalnız Windows ve Linux'ta")
def test_real_loopback_peer_owner(monkeypatch):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    cli = socket.create_connection(srv.getsockname())
    conn, (ip, port) = srv.accept()
    try:
        assert native.loopback_peer_is_same_user(ip, port) is True  # bu süreç: aynı kullanıcı
        # Başka kullanıcının sürecinin sahibi okunamaz (erişim reddedilir) → reddedilir
        real = psutil.Process

        class Other(real):
            def username(self):
                if self.pid != os.getpid():
                    return super().username()
                raise psutil.AccessDenied(self.pid)

        monkeypatch.setattr(psutil, "Process", Other)
        assert native.loopback_peer_is_same_user(ip, port) is False
        monkeypatch.setattr(psutil, "Process", real)
        # Kapalı başarısız: tabloda olmayan bağlantı ve port 0 (sahte X-Forwarded-For) reddedilir
        assert native.loopback_peer_is_same_user(ip, 1) is False
        assert native.loopback_peer_is_same_user(ip, 0) is False
    finally:
        conn.close()
        cli.close()
        srv.close()


@pytest.mark.gercek_soket
@pytest.mark.skipif(not CHECKED, reason="süreç sahibi denetimi yalnız Windows ve Linux'ta")
@pytest.mark.parametrize("forwarded", ["127.0.0.1", "127.0.0.1:1", "1.2.3.4"])
def test_forwarded_header_cannot_spoof_the_peer(tmp_path, monkeypatch, forwarded):
    """Gerçek uvicorn sunucusu: `X-Forwarded-For` istemci adresini değiştirmez. Önceden
    `127.0.0.1` ile port 0'a düşüp denetim atlanıyor, `1.2.3.4` ile hiç yapılmıyordu."""
    from toolia import desktop

    seen = []
    real = native.loopback_peer_is_same_user

    def recording(ip, port):
        seen.append((ip, port))
        return real(ip, port)

    monkeypatch.setattr(native, "loopback_peer_is_same_user", recording)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = desktop._Server(Settings(data_dir=tmp_path / "veri", port=port), lock=False)
    assert server.server.config.proxy_headers is False
    assert server.start(timeout=60), "sunucu açılmadı"
    try:
        r = httpx.get(f"{server.url}/api/session", headers={"X-Forwarded-For": forwarded},
                      timeout=10)
        assert r.status_code == 200, r.text  # bu kullanıcının gerçek bağlantısı
        assert "server" not in r.headers
        assert seen and all(ip == "127.0.0.1" and p > 1 for ip, p in seen), seen
    finally:
        server.stop()


def test_id_version_and_zip_name_tampering(local, tmp_path):
    from tests.fixtures import make_fixtures as fx

    pdf = fx.numbered(tmp_path / "a.pdf", 2)
    meta = local.post("/api/files", files=[("files", ("a.pdf", pdf.read_bytes()))]).json()[0]
    fid = meta["id"]
    for bad in ["..", "..%2F..%2Fsettings", "%2e%2e", "A" * 32, fid.upper(), fid + "0",
                "../" + fid, "x" * 200]:
        r = local.get(f"/api/files/{bad}/download")
        assert r.status_code in (400, 404, 422), (bad, r.status_code)
    for v in ("-1", "2", "999999999999"):
        assert local.get(f"/api/files/{fid}/raw?v={v}").status_code in (400, 422), v
    r = local.get(f"/api/zip?ids={fid}&name=..%5C..%5Ckotu.bat")  # ..\..\kotu.bat
    assert r.status_code == 200
    disposition = r.headers["content-disposition"]
    # Yol bileşenleri atılır, ad her zaman .zip ile biter ("kotu.bat.zip" çalıştırılabilir değil)
    assert disposition.endswith('.zip"') and ".." not in disposition and "\\" not in disposition


@pytest.fixture
def fake_dist(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><p>ana sayfa", encoding="utf-8")
    (dist / "tema.js").write_text("// tema", encoding="utf-8")
    (dist / "assets" / "a.js").write_text("// varlık", encoding="utf-8")
    (tmp_path / "gizli.txt").write_text("gizli", encoding="utf-8")
    monkeypatch.setattr(app_module, "WEB_DIST", dist)
    return dist


@pytest.mark.parametrize("path", [
    "/%5c%5cevil%5cpay%5ca.png",  # \evil\pay\a.png
    "///evil/pay/a.png",          # //evil/pay/a.png
    "/%2f%2fevil%2fpay%2fa.png",
    "/assets/%5c%5cevil%5cpay%5ca.js",
    r"/\\evil\pay\a.png",
])
def test_spa_never_touches_untrusted_paths(settings, fake_dist, monkeypatch, path):
    """Oturumsuz SPA ucu, istekteki yolla dosya sistemine dokunmaz: Windows'ta UNC yolu SMB
    bağlantısı açıp NTLMv2 özetini sızdırıyordu (GUVENLIK_DENETIM_RAPORU.md, G-03)."""
    import pathlib

    app = app_module.create_app(settings, start_background=False)
    touched = []

    def spy(name, real):
        # Kaydedip durur: test başarısız olsa da gerçek SMB/LLMNR isteği çıkmasın.
        def wrapper(target, *a, **k):
            if "evil" in str(target):
                touched.append((name, str(target)))
                raise FileNotFoundError(str(target))
            return real(target, *a, **k)
        return wrapper

    for name in ("resolve", "is_file", "exists", "stat", "is_dir"):
        monkeypatch.setattr(pathlib.Path, name, spy(name, getattr(pathlib.Path, name)))
    monkeypatch.setattr(os.path, "realpath", spy("realpath", os.path.realpath))
    monkeypatch.setattr(os, "stat", spy("os.stat", os.stat))
    with TestClient(app, client=("127.0.0.1", 5000)) as c:
        r = c.get(path)
    assert not touched, touched
    assert r.status_code in (200, 404), r.status_code


def test_spa_serves_only_known_static_files(settings, fake_dist):
    app = app_module.create_app(settings, start_background=False)
    with TestClient(app, client=("127.0.0.1", 5000)) as c:
        assert c.get("/tema.js").text == "// tema"
        assert c.get("/assets/a.js").text == "// varlık"
        for path in ("/", "/pdf/birlestir", "/%2e%2e/gizli.txt", "/..%5cgizli.txt",
                     "/a%00b", "/C:/Windows/win.ini"):
            r = c.get(path)
            assert r.status_code == 200 and "ana sayfa" in r.text, (path, r.status_code)
