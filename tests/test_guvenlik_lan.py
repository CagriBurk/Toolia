"""Güvenlik adım 5: telefon modu (GUVENLIK_PLANI.md, karar A).

Bağlantı HTTP'dir; aynı Wi-Fi'yi dinleyen biri cihazın çerezini görebilir. Önlemler bu çerezin
değerini sınırlar:
- cihaz oturumu eşleştiği IP'ye bağlı ve 8 saat sonra düşer; QR 10 dakika geçerli;
- bu bilgisayarın oturumu telefon modunda yalnızca loopback'ten geçerli;
- cihaz yalnızca kendi dosyalarını, imzalarını ve işlerini görür; Obsidian kasası ona kapalı.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from tests.fixtures import make_fixtures as fx
from toolia import access, engines, lan
from toolia.api import app as app_module
from toolia.api import security
from toolia.settings import Settings

PC = ("127.0.0.1", 5000)
PHONE = ("192.168.1.50", 5000)
PHONE2 = ("192.168.1.51", 5000)
SNIFFER = ("192.168.1.66", 5000)


@pytest.fixture
def lan_app(settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path):
    monkeypatch.setattr(lan, "lan_ips", lambda: ["192.168.1.10"])
    monkeypatch.setattr(engines, "detect_all", lambda _s: [])
    settings.lan = True
    vault = tmp_path / "kasa"
    vault.mkdir()
    Image.new("RGB", (8, 8), "blue").save(vault / "gizli-kasa-resmi.png")
    settings.vault_path = vault
    return app_module.create_app(settings, start_background=False)


def _pc(app) -> TestClient:
    c = TestClient(app, client=PC)
    assert c.get("/api/session").status_code == 200
    return c


def _phone(app, addr=PHONE) -> TestClient:
    c = TestClient(app, client=addr, follow_redirects=False)
    assert c.get(f"/?t={app.state.sessions.pair_token}").status_code == 303
    return c


def _upload(c: TestClient, path) -> dict:
    r = c.post("/api/files", files=[("files", (path.name, path.read_bytes()))])
    assert r.status_code == 200, r.text
    return r.json()[0]


# --- oturum ------------------------------------------------------------------------------------

def test_stolen_device_cookie_fails_from_another_address(lan_app):
    phone = _phone(lan_app)
    cookie = phone.cookies["pa_oturum"]
    assert phone.get("/api/files").status_code == 200
    with TestClient(lan_app, client=SNIFFER, follow_redirects=False) as thief:
        thief.cookies.set("pa_oturum", cookie)
        assert thief.get("/api/files").status_code == 403
        assert thief.get("/").status_code == 403


def test_computer_session_is_loopback_only_in_lan_mode(lan_app):
    local_token = lan_app.state.sessions.local
    with TestClient(lan_app, client=PHONE, follow_redirects=False) as phone:
        phone.cookies.set("pa_oturum", local_token)
        assert phone.get("/api/files").status_code == 403
        assert phone.get("/api/settings").status_code == 403


def test_device_session_and_pair_token_expire():
    now = [1000.0]
    s = security.Sessions(lan=True, clock=lambda: now[0])
    first = s.pair_token
    now[0] += security.PAIR_TTL_S + 1
    assert s.pair(first, "192.168.1.50") is None  # süresi doldu
    token = s.pair(s.pair_token, "192.168.1.50")
    assert s.identify(token, "192.168.1.50")[0]
    now[0] += security.DEVICE_TTL_S - 1
    assert s.identify(token, "192.168.1.50")[0]
    now[0] += 2
    assert s.identify(token, "192.168.1.50") == (False, None)
    assert s.devices() == []


def test_pair_token_is_refreshed_for_the_qr_screen(lan_app):
    pc = _pc(lan_app)
    sessions = lan_app.state.sessions
    old = sessions.pair_token
    sessions._pair_created -= security.PAIR_TTL_S + 1
    url = pc.get("/api/lan").json()["urls"][0]
    assert old not in url and sessions.pair_token in url


# --- dosya ve iş yalıtımı ------------------------------------------------------------------------

def test_device_sees_only_its_own_files(lan_app, tmp_path):
    pc = _pc(lan_app)
    phone = _phone(lan_app)
    secret = _upload(pc, fx.numbered(tmp_path / "pc-gizli.pdf", 2))
    mine = _upload(phone, fx.numbered(tmp_path / "telefon.pdf", 2))

    assert [f["id"] for f in phone.get("/api/files").json()] == [mine["id"]]
    assert {f["id"] for f in pc.get("/api/files").json()} == {secret["id"], mine["id"]}
    assert "owner" not in mine  # sahiplik istemciye gösterilmez

    sid = secret["id"]
    for method, url, kw in [
        ("get", f"/api/files/{sid}", {}),
        ("get", f"/api/files/{sid}/raw", {}),
        ("get", f"/api/files/{sid}/download", {}),
        ("get", f"/api/files/{sid}/info", {}),
        ("get", f"/api/files/{sid}/thumb/0", {}),
        ("get", f"/api/zip?ids={sid}", {}),
        ("post", f"/api/files/{sid}/rename", {"json": {"name": "x"}}),
        ("post", f"/api/files/{sid}/pin", {"json": {"pinned": True}}),
        ("post", f"/api/files/{sid}/undo", {}),
        ("delete", f"/api/files/{sid}", {}),
    ]:
        r = getattr(phone, method)(url, **kw)
        assert r.status_code == 404, (method, url, r.status_code)
    assert pc.get(f"/api/files/{sid}").status_code == 200  # hâlâ yerinde


def test_device_cannot_use_others_files_in_jobs(lan_app, tmp_path):
    pc = _pc(lan_app)
    phone = _phone(lan_app)
    secret = _upload(pc, fx.numbered(tmp_path / "pc.pdf", 2))
    mine = _upload(phone, fx.numbered(tmp_path / "tel.pdf", 2))
    r = phone.post("/api/jobs", json={"type": "merge", "files": [mine["id"], secret["id"]]})
    assert r.status_code == 404
    pc_job = pc.post("/api/jobs", json={"type": "merge", "files": [secret["id"], secret["id"]]})
    assert pc_job.status_code == 200

    r = phone.post("/api/jobs", json={"type": "merge", "files": [mine["id"], mine["id"]]})
    assert r.status_code == 200, r.text
    job = lan_app.state.jobs.wait(r.json()["id"])
    assert job.status == "bitti", job.error
    out = job.outputs[0]
    assert out in {f["id"] for f in phone.get("/api/files").json()}  # çıktı cihazın
    assert "owner" not in phone.get(f"/api/jobs/{job.id}").json()

    phone_jobs = {j["id"] for j in phone.get("/api/jobs").json()}
    assert phone_jobs == {job.id}
    assert phone.get(f"/api/jobs/{pc_job.json()['id']}").status_code == 400  # "İş bulunamadı"
    assert {j["id"] for j in pc.get("/api/jobs").json()} >= {job.id, pc_job.json()["id"]}

    other = _phone(lan_app, PHONE2)
    assert other.get("/api/files").json() == []
    assert other.get(f"/api/files/{out}").status_code == 404


def test_device_does_not_see_computer_signatures(lan_app, tmp_path):
    pc = _pc(lan_app)
    phone = _phone(lan_app)
    sig = fx.signature_jpeg(tmp_path / "imza.jpg")
    r = pc.post("/api/signatures", files=[("file", ("imza.jpg", sig.read_bytes()))])
    assert r.status_code == 200, r.text
    assert len(pc.get("/api/signatures").json()) == 1
    assert phone.get("/api/signatures").json() == []


def test_device_markdown_preview_cannot_read_the_vault(lan_app):
    pc = _pc(lan_app)
    phone = _phone(lan_app)
    body = {"text": "![[gizli-kasa-resmi.png]]\n"}
    pc_html = pc.post("/api/md/preview", json=body).json()["html"]
    assert 'src="/api/md/asset/' in pc_html  # bu bilgisayar kasayı kullanır
    phone_html = phone.post("/api/md/preview", json=body).json()["html"]
    assert 'src="/api/md/asset/' not in phone_html
    assert "bulunamadı" in phone_html


def test_no_request_context_means_full_access():
    assert access.current() is None and access.can_see("herhangi")
    with access.acting_as("cihaz"):
        assert access.is_device() and not access.can_see(None) and access.can_see("cihaz")
    assert access.current() is None


def test_phone_cannot_compile_latex(lan_app, tmp_path):
    """TeX bilgisayardaki herhangi bir dosyayı okuyup PDF'e koyabilir (MiKTeX engellemiyor);
    eşleşmiş cihaz LaTeX derleyemez, iş hiç başlamaz."""
    phone = _phone(lan_app)
    src = tmp_path / "oku.tex"
    src.write_text(r"\documentclass{article}\begin{document}\input{C:/Windows/win.ini}"
                   r"\end{document}", encoding="utf-8")
    mine = _upload(phone, src)
    r = phone.post("/api/jobs", json={"type": "tex_to_pdf", "files": [mine["id"]]})
    assert r.status_code == 400 and "yalnızca bu bilgisayardan" in r.text
    assert phone.get("/api/jobs").json() == []


def test_latex_worker_refuses_device_even_without_route_check(settings, tmp_path):
    from toolia.jobs import workers
    from toolia.jobs.models import TexToPdfRequest
    from toolia.storage import FileStore

    store = FileStore(settings.files_dir, settings.max_upload_mb)
    req = TexToPdfRequest(type="tex_to_pdf", files=["0" * 32])
    token = access._owner.set("cihaz-1")
    try:
        with pytest.raises(Exception, match="yalnızca bu bilgisayardan"):
            workers.tex_to_pdf(store, settings, req, lambda *_: None, tmp_path, "is")
    finally:
        access._owner.reset(token)


# --- şablonlar (G-11) -------------------------------------------------------------------------

def test_device_sees_only_its_own_snippets(lan_app):
    """G-11: şablon klasörü ortaktı; eşleşmiş cihaz bu bilgisayarın şablonlarını okuyup silebiliyor,
    host yolunu görüyordu. Artık her cihazın kendi klasörü var."""
    pc = _pc(lan_app)
    assert pc.post("/api/md/snippets", json={"name": "Gizli", "body": "bilgisayarın notu"}
                   ).status_code == 200
    phone, phone2 = _phone(lan_app), _phone(lan_app, PHONE2)
    listing = phone.get("/api/md/snippets").json()
    assert listing == {"folder": "", "items": []}  # host şablonu ve yolu görünmez
    assert phone.delete("/api/md/snippets/Gizli").status_code != 200
    assert phone.put("/api/md/snippets/Gizli", json={"body": "ezildi"}).status_code != 200
    assert phone.post("/api/md/snippets", json={"name": "Telefon", "body": "x"}).status_code == 200
    assert [i["name"] for i in phone.get("/api/md/snippets").json()["items"]] == ["Telefon"]
    assert phone2.get("/api/md/snippets").json()["items"] == []  # cihazlar birbirini görmez
    host = pc.get("/api/md/snippets").json()
    assert [i["name"] for i in host["items"]] == ["Gizli"] and host["folder"]
    gizli = next(Path(host["folder"]).glob("*.md")).read_text(encoding="utf-8")
    assert "bilgisayarın notu" in gizli
    # Bağlantılar kesilince cihaz şablonları silinir
    assert pc.delete("/api/lan/devices").status_code == 200
    assert not (Path(host["folder"]) / "_cihazlar").exists()
    assert [i["name"] for i in pc.get("/api/md/snippets").json()["items"]] == ["Gizli"]


# --- M-03: ara katman sırası, cihaza giden bilgi, günlük ---------------------------------------

def test_unauthenticated_request_learns_nothing_about_disk(lan_app, monkeypatch):
    """Boyut sınırı en dıştaydı: oturumsuz istemci 507 yanıtından sürücüyü ve boş alanı,
    güvenlik başlıkları olmadan öğreniyordu. Artık önce oturum."""
    from toolia.api import limits

    monkeypatch.setattr(limits, "free_bytes", lambda _p: 0)  # her yükleme "yer yok" olurdu
    with TestClient(lan_app, client=SNIFFER) as stranger:
        r = stranger.post("/api/files", files=[("files", ("a.pdf", b"%PDF-1.4"))])
    assert r.status_code == 403, r.status_code
    assert "MB" not in r.text and "sürücü" not in r.text
    assert r.headers.get("x-content-type-options") == "nosniff"


def _strings(value):
    """Yanıttaki bütün metin değerleri (iç içe sözlük ve listeler dahil)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def test_device_does_not_see_host_paths_or_trigger_host_work(lan_app, monkeypatch, tmp_path):
    from toolia import update

    checks = []
    monkeypatch.setattr(update, "check", lambda v: checks.append(v) or {"latest": v})
    pc, phone = _pc(lan_app), _phone(lan_app)
    host = str(tmp_path)
    eng = phone.get("/api/engines").json()
    assert not any(host in v for v in _strings(eng)), eng
    assert eng["data_dir"] == "" and eng["vault_path"] is None
    assert all(e["path"] is None for e in eng["engines"])
    settings = phone.get("/api/settings").json()
    assert settings["values"]["vault_path"] == "" and settings["config_file"] == ""
    assert not any(host in v for v in _strings(settings)), settings
    assert phone.get("/api/update").status_code == 400 and checks == []
    assert pc.get("/api/update").status_code == 200 and len(checks) == 1
    assert pc.get("/api/engines").json()["data_dir"].startswith(host)  # bilgisayar görür
    assert pc.get("/api/settings").json()["values"]["vault_path"]


def test_client_error_log_is_single_line_and_rate_limited(lan_app, monkeypatch, caplog):
    from toolia.api import routes_settings

    monkeypatch.setattr(routes_settings, "_client_error_times", __import__("collections").deque())
    phone = _phone(lan_app)
    forged = "hata" + chr(10) + "2026-01-01 ERROR sahte kayıt"
    with caplog.at_level("ERROR", logger="toolia.arayuz"):
        for _ in range(routes_settings.CLIENT_ERRORS_PER_MINUTE + 10):
            assert phone.post("/api/client-error", json={
                "message": forged, "where": "a" + chr(13) + "b",
                "stack": "x" + chr(10) + "y"}).status_code == 200
    records = [r for r in caplog.records if r.name == "toolia.arayuz"]
    assert len(records) == routes_settings.CLIENT_ERRORS_PER_MINUTE
    first = records[0].getMessage().split(chr(10))
    assert "sahte kayıt" in first[0]  # ileti tek satırda kaldı
    assert all(line.startswith("    | ") for line in first[1:])


# --- M-03 kalanı: depo silme, önizleme resimleri, canlı iş akışı --------------------------------

def test_m03_store_delete_checks_owner_and_busy_under_lock(lan_app, tmp_path):
    """FileStore.delete sahibe bakmıyordu (yalnız uç `get` ile denetliyordu) ve "kullanımda mı"
    denetimiyle silme arasında bir iş dosyayı alabiliyordu."""
    from toolia.storage import FileInUseError, FileNotInStoreError

    store = lan_app.state.store
    pc_file = _upload(_pc(lan_app), fx.numbered(tmp_path / "pc.pdf", 1))
    with access.acting_as("cihaz-1"), pytest.raises(FileNotInStoreError):
        store.delete(pc_file["id"])
    assert store.get(pc_file["id"])  # bilgisayarın dosyası yerinde
    store.hold([pc_file["id"]])
    with pytest.raises(FileInUseError):
        store.delete(pc_file["id"])
    assert store.get(pc_file["id"])
    assert _pc(lan_app).delete(f"/api/files/{pc_file['id']}").status_code == 409
    store.release([pc_file["id"]])
    store.delete(pc_file["id"])
    with pytest.raises(FileNotInStoreError):
        store.get(pc_file["id"])


def test_m03_preview_asset_tokens_are_per_owner(lan_app, tmp_path):
    """Önizleme resim belirteçleri tek tablodaydı: cihaz bilgisayarın belirtecini çözebiliyor,
    2.000 ekli tek istekle bilgisayarın önbelleğini boşaltabiliyordu. Anahtar oturum
    belirteciydi."""
    from toolia.api import routes_md

    assets = lan_app.state.preview_assets
    assert assets._secret != lan_app.state.sessions.local.encode()
    secret_img = tmp_path / "pc-resmi.png"
    Image.new("RGB", (4, 4), "red").save(secret_img)
    url = assets.url_for(secret_img)  # bilgisayar
    token = url.rsplit("/", 1)[1]
    with access.acting_as("cihaz-1"):
        assert assets.get(token) is None
        for i in range(routes_md.MAX_ASSETS + 5):
            assets.url_for(tmp_path / f"cihaz-{i}.png")
    assert assets.get(token) == secret_img  # bilgisayarın önbelleği boşalmadı
    phone = _phone(lan_app)
    assert phone.get(url).status_code in (403, 404)
    assert _pc(lan_app).get(url).status_code == 200


def test_m03_job_events_stop_when_session_is_revoked(lan_app):
    """Canlı iş akışı (SSE) oturumu yalnız başta denetliyordu; cihaz bağlantısı kesildikten
    sonra da iş durumunu almaya devam ediyordu."""
    import threading
    import time

    from toolia.jobs.manager import Job

    phone = _phone(lan_app)
    owner = lan_app.state.sessions.identify(phone.cookies["pa_oturum"], PHONE[0])[1]
    assert owner
    job = Job(id="a" * 32, type="split", status="calisiyor", created=time.time(), request={},
              owner=owner)
    lan_app.state.jobs._jobs[job.id] = job
    revoked = threading.Event()
    after = []

    def tick():
        for _ in range(40):  # ~2 sn boyunca iş ilerler
            time.sleep(0.05)
            job.rev += 1
            if _ == 4:
                lan_app.state.sessions.revoke_devices()
                revoked.set()
        job.status = "bitti"
        job.rev += 1

    threading.Thread(target=tick, daemon=True).start()
    with phone.stream("GET", f"/api/jobs/{job.id}/events") as s:
        for chunk in s.iter_text():
            if revoked.is_set() and chunk.strip():
                after.append(chunk)
    assert len(after) <= 1, f"oturum kesildikten sonra {len(after)} olay gitti"


# --- D-01: cihaza giden iletilerde bilgisayarın yolları ------------------------------------------

def test_d01_device_messages_hide_host_paths(lan_app, monkeypatch):
    """Hata ve iş iletileri bilgisayardaki tam yolu (kullanıcı adı dahil) cihaza gösteriyordu
    (K10). Bilgisayar tam iletiyi görmeye devam eder."""
    import getpass
    import time

    from toolia.errors import TooliaError
    from toolia.jobs.manager import Job

    data = str(lan_app.state.settings.data_dir)
    user = getpass.getuser()
    leaks = [data, r"C:\Users\Ayse\Desktop\gizli.pdf", "C:/Users/Ayse/Belgeler/x.pdf",
             "/home/ayse/belge.pdf", f"kullanici {user} burada"]
    text = " | ".join(leaks)

    def boom():
        raise TooliaError(text)

    from fastapi.routing import APIRoute

    lan_app.router.routes.insert(0, APIRoute("/api/deneme-hata", boom))  # SPA rotasından önce
    phone, pc = _phone(lan_app), _pc(lan_app)
    owner = lan_app.state.sessions.identify(phone.cookies["pa_oturum"], PHONE[0])[1]
    job = Job(id="b" * 32, type="split", status="hata", created=time.time(), request={},
              owner=owner, error=text, warnings=[text], message=text)
    lan_app.state.jobs._jobs[job.id] = job
    seen = [phone.get("/api/deneme-hata").json()["detail"],
            *(phone.get(f"/api/jobs/{job.id}").json()[k] for k in ("error", "message")),
            *phone.get(f"/api/jobs/{job.id}").json()["warnings"]]
    for shown in seen:
        for leak in (data, "Ayse", "ayse", user):
            assert leak not in shown, (leak, shown)
    assert pc.get("/api/deneme-hata").json()["detail"] == text
    assert pc.get(f"/api/jobs/{job.id}").json()["error"] == text


# --- M-01 kalanı: cihaz dosyaları ve parçalı yükleme ---------------------------------------------

def test_m01_device_pins_do_not_outlive_the_device(lan_app, tmp_path, monkeypatch):
    """Cihaz oturumu en çok 8 saat yaşar, her eşleşmede yeni kimlik alır: oturum bitince
    sabitlediği dosyaları kimse kullanamaz ama temizlik onları hiç silmiyordu (disk dolar)."""
    from toolia import storage

    # Oturum hâlâ geçerliyken cihazın sabitlediği silinmesin.
    assert storage.DEVICE_FILE_TTL_S > security.DEVICE_TTL_S
    store = lan_app.state.store
    phone, pc = _phone(lan_app), _pc(lan_app)
    dev = _upload(phone, fx.numbered(tmp_path / "tel.pdf", 1))
    assert phone.post(f"/api/files/{dev['id']}/pin", json={"pinned": True}).status_code == 200
    adopted = _upload(phone, fx.numbered(tmp_path / "tel2.pdf", 1))
    assert pc.post(f"/api/files/{adopted['id']}/pin", json={"pinned": True}).status_code == 200
    mine = _upload(pc, fx.numbered(tmp_path / "pc.pdf", 1))
    assert pc.post(f"/api/files/{mine['id']}/pin", json={"pinned": True}).status_code == 200
    monkeypatch.setattr(storage, "DEVICE_FILE_TTL_S", 0)
    store.cleanup(retention_hours=1000)
    ids = {m.id for m in store.list()}
    assert dev["id"] not in ids
    assert {adopted["id"], mine["id"]} <= ids  # bilgisayarın sabitledikleri kalır


def test_m01_revoking_devices_deletes_their_files(lan_app, tmp_path):
    store = lan_app.state.store
    phone, pc = _phone(lan_app), _pc(lan_app)
    dev = _upload(phone, fx.numbered(tmp_path / "tel.pdf", 1))
    phone.post(f"/api/files/{dev['id']}/pin", json={"pinned": True})
    mine = _upload(pc, fx.numbered(tmp_path / "pc.pdf", 1))
    assert pc.delete("/api/lan/devices").status_code == 200
    ids = {m.id for m in store.list()}
    assert dev["id"] not in ids and mine["id"] in ids


def test_m01_chunked_upload_checks_disk_space(lan_app, monkeypatch):
    """Uzunluk bildirmeyen (chunked) yükleme disk ön denetimini atlıyordu."""
    from toolia.api import limits

    monkeypatch.setattr(limits, "free_bytes", lambda _p: (limits.DISK_RESERVE_MB + 40) * limits.MB)
    pc = _pc(lan_app)
    boundary = "sinir"

    def body():
        yield (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; "
               f"filename=\"b.bin\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode()
        for _ in range(80):
            yield b"\0" * limits.MB
        yield f"\r\n--{boundary}--\r\n".encode()

    r = pc.post("/api/files", content=body(),
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    assert r.status_code == 507, (r.status_code, r.text[:200])
    assert lan_app.state.store.list() == []
