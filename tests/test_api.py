import io
import zipfile

import pymupdf
import pytest
from fastapi.testclient import TestClient

from tests.fixtures import make_fixtures as fx
from toolia import engines
from toolia.api import app as app_module
from toolia.settings import Settings

BROWSER = engines.detect_browser(Settings()).path


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Gerçek motor taramasını sahtesiyle değiştirir ve kaç kez çağrıldığını sayar."""
    counter: list[int] = []
    real_browser = engines.EngineStatus(key="browser", name="Edge", available=True,
                                        needed_for="x", path=BROWSER)

    def fake_detect_all(_settings):
        counter.append(1)
        return [real_browser]

    monkeypatch.setattr(engines, "detect_all", fake_detect_all)
    return counter


@pytest.fixture
def anon(settings: Settings, calls):
    with TestClient(app_module.create_app(settings, start_background=False)) as c:
        yield c


@pytest.fixture
def client(anon: TestClient) -> TestClient:
    assert anon.get("/api/session").status_code == 200  # oturum çerezi
    return anon


def upload(client: TestClient, *paths, names=None) -> list[dict]:
    files = [("files", ((names or {}).get(p, p.name), p.read_bytes())) for p in paths]
    r = client.post("/api/files", files=files)
    assert r.status_code == 200, r.text
    return r.json()


def run_job(client: TestClient, payload: dict) -> dict:
    r = client.post("/api/jobs", json=payload)
    assert r.status_code == 200, r.text
    job = client.app.state.jobs.wait(r.json()["id"], timeout=120)
    return client.get(f"/api/jobs/{job.id}").json()


# --- temel ve güvenlik ------------------------------------------------------------------


def test_health_needs_no_session(anon):
    assert anon.get("/api/health").json()["status"] == "ok"


def test_api_requires_session_cookie(anon):
    r = anon.get("/api/files")
    assert r.status_code == 403
    assert "Oturum" in r.json()["detail"]


def test_index_page_sets_cookie(anon):
    assert anon.get("/").status_code == 200
    assert anon.get("/api/files").status_code == 200


def test_foreign_host_is_rejected(client):
    # DNS rebinding: kötü niyetli alan adı 127.0.0.1'e yönlendirilse bile reddedilmeli.
    r = client.get("/api/health", headers={"host": "kotu-site.example"})
    assert r.status_code == 400


def test_cross_origin_post_is_rejected(client, tmp_path):
    r = client.post("/api/jobs", json={}, headers={"origin": "https://kotu-site.example"})
    assert r.status_code == 403


def test_engines_are_cached_until_refresh(client, calls):
    first = client.get("/api/engines").json()
    assert first["engines"][0]["ok"] is True
    assert "pymupdf" in first["libraries"]
    client.get("/api/engines")
    assert len(calls) == 1
    client.get("/api/engines?refresh=true")
    assert len(calls) == 2


def test_unknown_api_path_is_404(client):
    assert client.get("/api/yok").status_code == 404


def test_spa_does_not_serve_files_outside_dist(client):
    r = client.get("/..%2F..%2Fpyproject.toml")
    assert "toolia" not in r.text


# --- dosyalar ---------------------------------------------------------------------------


def test_upload_list_download_turkish_name(client, tmp_path):
    pdf = fx.numbered(tmp_path / "a.pdf", 2, with_toc=False)
    [meta] = upload(client, pdf, names={pdf: "Çağrı ödev.pdf"})
    assert meta["page_count"] == 2 and meta["name"] == "Çağrı ödev.pdf"
    assert [m["id"] for m in client.get("/api/files").json()] == [meta["id"]]
    r = client.get(f"/api/files/{meta['id']}/download")
    assert r.content == pdf.read_bytes()
    assert "filename*=utf-8''%C3%87a%C4%9Fr%C4%B1" in r.headers["content-disposition"]
    assert client.get(f"/api/files/{meta['id']}/raw").headers["content-type"] == "application/pdf"


def test_missing_file_is_404(client):
    assert client.get(f"/api/files/{'a' * 32}").status_code == 404


def test_password_check(client, tmp_path):
    [meta] = upload(client, fx.numbered(tmp_path / "s.pdf", 2, password="gizli"))
    assert meta["encrypted"] is True
    bad = client.post(f"/api/files/{meta['id']}/password", json={"password": "x"})
    assert bad.status_code == 400
    assert bad.json()["detail"] == "'s.pdf' için girilen şifre yanlış."  # iç ad (v1.pdf) değil
    ok = client.post(f"/api/files/{meta['id']}/password", json={"password": "gizli"})
    assert ok.json() == {"ok": True, "page_count": 2}


def test_pin_rename_delete(client, tmp_path):
    [meta] = upload(client, fx.numbered(tmp_path / "a.pdf", 1, with_toc=False))
    fid = meta["id"]
    assert client.post(f"/api/files/{fid}/pin", json={"pinned": True}).json()["pinned"]
    assert client.post(f"/api/files/{fid}/rename", json={"name": "yeni"}).json()["name"] == \
        "yeni.pdf"
    assert client.delete(f"/api/files/{fid}").json() == {"ok": True}
    assert client.get(f"/api/files/{fid}").status_code == 404


# --- işler ------------------------------------------------------------------------------


def test_compose_as_new_version_then_undo(client, tmp_path):
    [a] = upload(client, fx.numbered(tmp_path / "a.pdf", 3, with_toc=False))
    [b] = upload(client, fx.numbered(tmp_path / "b.pdf", 1, label="Ek", with_toc=False))
    job = run_job(client, {
        "type": "compose", "target": "version", "base_file": a["id"],
        "items": [{"file": a["id"], "page": 2, "rotate": 90}, {"file": b["id"], "page": 0},
                  {"blank": True}],
    })
    assert job["status"] == "bitti", job
    assert job["outputs"] == [a["id"]]
    path = client.app.state.store.path(a["id"])
    assert fx.labels(path) == ["Sayfa 3", "Ek 1", ""]
    meta = client.post(f"/api/files/{a['id']}/undo").json()
    assert meta["version"] == 1 and meta["page_count"] == 3


def test_merge_uses_display_names_for_bookmarks(client, tmp_path):
    a = fx.numbered(tmp_path / "a.pdf", 1, with_toc=False)
    b = fx.numbered(tmp_path / "b.pdf", 1, label="Ek", with_toc=False)
    files = upload(client, a, b, names={a: "Birinci Ünite.pdf", b: "İkinci.pdf"})
    job = run_job(client, {"type": "merge", "files": [f["id"] for f in files],
                           "bookmark_per_file": True})
    out = job["files"][0]
    assert out["name"] == "Birinci Ünite_birlesik.pdf"
    with pymupdf.open(client.app.state.store.path(out["id"])) as doc:
        assert doc.get_toc() == [[1, "Birinci Ünite", 1], [1, "İkinci", 2]]


def test_split_then_zip(client, tmp_path):
    [a] = upload(client, fx.numbered(tmp_path / "x.pdf", 4, with_toc=False),
                 names={})
    job = run_job(client, {"type": "split", "file": a["id"], "mode": "n", "every": 2})
    names = [f["name"] for f in job["files"]]
    assert names == ["x_1-2.pdf", "x_3-4.pdf"]
    ids = ",".join(job["outputs"])
    r = client.get(f"/api/zip?ids={ids}&name=parcalar")
    assert r.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert sorted(zf.namelist()) == names


def test_encrypted_job_uses_password(client, tmp_path):
    [s] = upload(client, fx.numbered(tmp_path / "s.pdf", 2, password="gizli"))
    failed = run_job(client, {"type": "split", "file": s["id"]})
    assert failed["status"] == "hata"
    assert failed["error"] == "'s.pdf' şifreli. Açmak için şifresini gir."
    ok = run_job(client, {"type": "split", "file": s["id"], "passwords": {s["id"]: "gizli"}})
    assert ok["status"] == "bitti" and len(ok["outputs"]) == 2
    assert "gizli" not in str(ok["request"])  # şifre kayda geçmez


def test_images_roundtrip(client, tmp_path):
    files = upload(client, fx.photo_jpeg(tmp_path / "f.jpg", (400, 200)),
                   fx.transparent_png(tmp_path / "p.png"))
    job = run_job(client, {"type": "images_to_pdf", "files": [f["id"] for f in files],
                           "margin_mm": 5})
    pdf = job["files"][0]
    assert pdf["page_count"] == 2 and pdf["name"] == "resimler.pdf"
    job = run_job(client, {"type": "pdf_to_images", "file": pdf["id"], "dpi": 50, "fmt": "jpg"})
    assert [f["name"] for f in job["files"]] == ["resimler_1.jpg", "resimler_2.jpg"]


def test_wrong_kind_is_reported(client, tmp_path):
    [img] = upload(client, fx.transparent_png(tmp_path / "p.png"))
    job = run_job(client, {"type": "split", "file": img["id"]})
    assert job["status"] == "hata" and "PDF" in job["error"]


@pytest.mark.parametrize(
    ("payload", "fragment"),
    [
        ({"type": "yok"}, "type"),
        ({"type": "merge", "files": ["a" * 32]}, "files"),
        ({"type": "compose", "items": [{"page": 0}]}, "file"),
        ({"type": "compose", "items": [{"blank": True}], "target": "version"}, "base_file"),
        ({"type": "split", "file": "../../etc"}, "file"),
    ],
)
def test_invalid_payloads(client, payload, fragment):
    r = client.post("/api/jobs", json=payload)
    assert r.status_code == 422
    assert fragment in r.json()["detail"]


# --- içerik editörü ---------------------------------------------------------------------


def test_signature_then_apply_as_version(client, tmp_path):
    [pdf] = upload(client, fx.rotated(tmp_path / "r.pdf"))
    sig_src = fx.signature_jpeg(tmp_path / "imza.jpg")
    r = client.post("/api/signatures", files={"file": ("imza.jpg", sig_src.read_bytes())})
    assert r.status_code == 200, r.text
    sig = r.json()
    assert sig["pinned"] and sig["tag"] == "signature" and sig["name"].endswith(".png")
    assert [s["id"] for s in client.get("/api/signatures").json()] == [sig["id"]]

    job = run_job(client, {"type": "apply", "file": pdf["id"], "ops": [
        {"type": "text", "page": 1, "rect": [100, 450, 400, 480], "text": "Onaylandı – Çağrı"},
        {"type": "image", "page": 1, "rect": [100, 500, 250, 560], "asset": sig["id"]},
        {"type": "page_numbers", "format": "{n} / {N}"},
    ]})
    assert job["status"] == "bitti", job
    assert job["outputs"] == [pdf["id"]]
    meta = client.get(f"/api/files/{pdf['id']}").json()
    assert meta["version"] == 2 and meta["versions"][-1]["note"] == "İçerik düzenleme"
    with pymupdf.open(client.app.state.store.path(pdf["id"])) as doc:
        assert "Onaylandı – Çağrı" in doc[1].get_text()
        assert doc[1].get_images()
        assert "4 / 4" in doc[3].get_text()


def test_apply_watermark_as_new_file(client, tmp_path):
    [pdf] = upload(client, fx.numbered(tmp_path / "rapor.pdf", 2, with_toc=False))
    job = run_job(client, {"type": "apply", "file": pdf["id"], "target": "new",
                           "ops": [{"type": "watermark", "text": "GİZLİ"}]})
    assert job["status"] == "bitti", job
    out = job["files"][0]
    assert out["name"] == "rapor_duzenlenmis.pdf" and out["id"] != pdf["id"]
    assert client.get(f"/api/files/{pdf['id']}").json()["version"] == 1


def test_apply_errors(client, tmp_path):
    [pdf] = upload(client, fx.numbered(tmp_path / "a.pdf", 1, with_toc=False))
    job = run_job(client, {"type": "apply", "file": pdf["id"], "ops": [
        {"type": "redact", "page": 3, "rect": [0, 0, 50, 50]}]})
    assert job["status"] == "hata" and "4. sayfa yok" in job["error"]
    r = client.post("/api/jobs", json={"type": "apply", "file": pdf["id"], "ops": [
        {"type": "image", "page": 0, "rect": [0, 0, 50, 50], "asset": "../x"}]})
    assert r.status_code == 422
    r = client.post("/api/jobs", json={"type": "apply", "file": pdf["id"], "ops": [
        {"type": "text", "page": 0, "rect": [0, 0, 50, 50], "text": "x", "color": "kırmızı"}]})
    assert r.status_code == 422 and "color" in r.json()["detail"]


def test_blank_signature_rejected(client, tmp_path):
    blank = tmp_path / "bos.png"
    from PIL import Image

    Image.new("RGB", (100, 50), "white").save(blank)
    r = client.post("/api/signatures", files={"file": ("bos.png", blank.read_bytes())})
    assert r.status_code == 400 and "imza bulunamadı" in r.json()["detail"]


def test_fonts_endpoint(client):
    fonts_list = client.get("/api/fonts").json()
    keys = [f["key"] for f in fonts_list]
    # Gömülü Noto ailesi her bilgisayarda ve önce gelir; Windows fontları varsa ek seçenek.
    assert keys[:3] == ["noto-sans", "noto-serif", "noto-mono"]
    assert all(f["bold"] for f in fonts_list[:3])
    r = client.get("/api/fonts/noto-sans/file?bold=true")
    assert r.status_code == 200 and r.content[:4] == b"\x00\x01\x00\x00"
    assert client.get("/api/fonts/segoe/file").status_code == 400


# --- Markdown ---------------------------------------------------------------------------


def test_md_preview_with_attachment(client, tmp_path):
    [img] = upload(client, fx.transparent_png(tmp_path / "devre.png"))
    r = client.post("/api/md/preview", json={
        "text": "---\npdf:\n  tema: rapor\n---\n# Başlık $x$\n![[devre.png|200]]\n![[yok.png]]",
        "attachments": [img["id"]],
    })
    data = r.json()
    assert data["options"]["theme"] == "rapor"
    assert data["warnings"] == ["Resim bulunamadı: yok.png"]
    assert "/api/md/katex/katex.min.js" in data["html"]
    src = data["html"].split('<img src="')[1].split('"')[0]
    assert src.startswith("/api/md/asset/")
    assert client.get(src).content == (tmp_path / "devre.png").read_bytes()
    assert client.get("/api/md/katex/katex.min.css").status_code == 200


def test_md_preview_cannot_read_arbitrary_files(client):
    r = client.post("/api/md/preview", json={"text": "![](../../../../Windows/win.ini)"})
    assert 'src="/api/md/asset/' not in r.json()["html"]
    assert client.get("/api/md/asset/deadbeef").status_code == 400


@pytest.mark.skipif(not BROWSER, reason="Edge/Chrome yok")
def test_md_to_pdf_job_with_edited_text(client, tmp_path):
    md = tmp_path / "not.md"
    md.write_text("# Eski", encoding="utf-8")
    [m] = upload(client, md)
    [img] = upload(client, fx.photo_jpeg(tmp_path / "f.jpg"))
    job = run_job(client, {"type": "md_to_pdf", "file": m["id"],
                           # CRLF: Windows'ta \r\r\n'e dönüşüp satır numaralarını bozmamalı
                           "text": "# Yeni ğüş\r\n\r\n![[f.jpg]]\r\n\r\n$\\frac{1}{$",
                           "attachments": [img["id"]], "options": {"paper": "A5"}})
    assert job["status"] == "bitti", job
    out = job["files"][0]
    assert out["name"] == "not.pdf"
    assert len(job["warnings"]) == 1
    assert job["warnings"][0].startswith("Satır 5: formül")
    with pymupdf.open(client.app.state.store.path(out["id"])) as doc:
        assert "Yeni ğüş" in doc[0].get_text()
        assert len(doc[0].get_images()) == 1
        assert abs(doc[0].rect.width - 420) < 2


@pytest.mark.skipif(not engines.detect_libreoffice(Settings()).path, reason="LibreOffice yok")
def test_office_job_merges_and_reports_broken(client, tmp_path):
    a = fx.docx(tmp_path / "a.docx", ["Birinci belge"])
    bad = tmp_path / "bozuk.docx"
    bad.write_bytes(b"PK\x03\x04 bozuk")
    txt = tmp_path / "not.txt"
    txt.write_text("düz metin satırı", encoding="utf-8")
    files = upload(client, a, bad, txt, names={a: "Rapor Ödevi.docx"})
    job = run_job(client, {"type": "office_to_pdf", "files": [f["id"] for f in files],
                           "merge": True})
    assert job["status"] == "bitti", job
    [out] = job["files"]
    assert out["name"] == "Rapor Ödevi_birlesik.pdf" and out["page_count"] == 2
    assert any("'bozuk.docx' dönüştürülemedi" in w for w in job["warnings"])
    with pymupdf.open(client.app.state.store.path(out["id"])) as doc:
        assert doc.get_toc() == [[1, "Rapor Ödevi", 1], [1, "not", 2]]


def test_job_events_stream(client, tmp_path):
    [a] = upload(client, fx.numbered(tmp_path / "a.pdf", 2, with_toc=False))
    r = client.post("/api/jobs", json={"type": "split", "file": a["id"]})
    job_id = r.json()["id"]
    client.app.state.jobs.wait(job_id)
    with client.stream("GET", f"/api/jobs/{job_id}/events") as s:
        body = "".join(s.iter_text())
    assert body.startswith("data: ") and '"status": "bitti"' in body


# --- Faz 6 ------------------------------------------------------------------------------


def test_info_reports_missing_text(client, tmp_path):
    [scan] = upload(client, fx.scanned_turkish(tmp_path / "tarama.pdf"))
    info = client.get(f"/api/files/{scan['id']}/info").json()
    assert info["has_text"] is False and "path" not in info


def test_compress_job_reports_sizes(client, tmp_path):
    files = upload(client, fx.scanned_turkish(tmp_path / "a.pdf", dpi=300, noise=True),
                   fx.numbered(tmp_path / "b.pdf", 1, with_toc=False))
    job = run_job(client, {"type": "compress", "files": [f["id"] for f in files],
                           "level": "dengeli"})
    assert job["status"] == "bitti", job
    assert [f["name"] for f in job["files"]] == ["a_kucuk.pdf", "b_kucuk.pdf"]
    assert "küçüldü" in job["warnings"][0]


def test_encrypt_decrypt_jobs_keep_passwords_out_of_log(client, tmp_path):
    [pdf] = upload(client, fx.numbered(tmp_path / "a.pdf", 1, with_toc=False))
    job = run_job(client, {"type": "encrypt", "file": pdf["id"], "user_password": "çok-gizli",
                           "allow_print": False})
    assert job["status"] == "bitti", job
    enc = job["files"][0]
    assert enc["encrypted"] and enc["name"] == "a_sifreli.pdf"
    assert "çok-gizli" not in str(job["request"])
    job = run_job(client, {"type": "decrypt", "file": enc["id"],
                           "passwords": {enc["id"]: "çok-gizli"}})
    assert job["status"] == "bitti", job
    assert not job["files"][0]["encrypted"]


def test_clean_and_repair_as_version(client, tmp_path):
    [m] = upload(client, fx.with_metadata(tmp_path / "m.pdf"))
    job = run_job(client, {"type": "clean_metadata", "file": m["id"], "target": "version"})
    assert job["status"] == "bitti" and job["outputs"] == [m["id"]]
    [b] = upload(client, fx.broken(tmp_path / "b.pdf"))
    job = run_job(client, {"type": "repair", "file": b["id"]})
    assert job["status"] == "bitti", job
    assert job["files"][0]["page_count"] == 3


def test_ocr_job(client, tmp_path):
    if not engines.detect_tesseract(Settings()).ok:
        pytest.skip("Tesseract yok")
    [scan] = upload(client, fx.scanned_turkish(tmp_path / "tarama.pdf"))
    job = run_job(client, {"type": "ocr", "file": scan["id"]})
    assert job["status"] == "bitti", job
    assert job["warnings"][0] == "1 sayfanın 1 tanesinde metin var."
    out = job["files"][0]
    assert out["name"] == "tarama_ocr.pdf"
    assert client.get(f"/api/files/{out['id']}/info").json()["has_text"] is True


# --- biçim dönüştürme ---------------------------------------------------------------------


def test_convert_images_mixed_selection(client, tmp_path):
    """JPG + PNG → JPG: PNG çevrilir (saydamlık doldurulur), JPG olduğu gibi alınır; uyarılar
    dosya adıyla."""
    files = upload(client, fx.photo_jpeg(tmp_path / "Fotoğraf Şubat.jpeg"),
                   fx.transparent_png(tmp_path / "logo.png"))
    job = run_job(client, {"type": "convert", "files": [f["id"] for f in files],
                           "target": ".jpg", "quality": 80})
    assert job["status"] == "bitti", job
    assert [f["name"] for f in job["files"]] == ["Fotoğraf Şubat.jpg", "logo.jpg"]
    assert "Fotoğraf Şubat.jpeg: Zaten JPG; olduğu gibi alındı." in job["warnings"]
    assert any(w.startswith("logo.png: ") and "saydam" in w for w in job["warnings"])
    for f in job["files"]:
        data = client.get(f"/api/files/{f['id']}/download").content
        assert data[:3] == b"\xff\xd8\xff"  # JPEG


def test_convert_incompatible_file_does_not_stop_others(client, tmp_path):
    img, pdf = upload(client, fx.transparent_png(tmp_path / "p.png"),
                      fx.numbered(tmp_path / "belge.pdf", 1))
    job = run_job(client, {"type": "convert", "files": [img["id"], pdf["id"]],
                           "target": ".webp"})
    assert job["status"] == "bitti", job
    assert [f["name"] for f in job["files"]] == ["p.webp"]
    assert "'belge.pdf' WEBP biçimine çevrilemez." in job["warnings"]

    job = run_job(client, {"type": "convert", "files": [pdf["id"]], "target": ".png"})
    assert job["status"] == "hata" and "belge.pdf" in job["error"]


@pytest.mark.parametrize("target", [".exe", ".pdf", "png", ".JPG"])
def test_convert_rejects_unknown_target(client, target):
    r = client.post("/api/jobs", json={"type": "convert", "files": ["a" * 32], "target": target})
    assert r.status_code == 422


@pytest.mark.skipif(engines.detect_libreoffice(Settings()).path is None,
                    reason="LibreOffice kurulu değil")
def test_convert_office_job(client, tmp_path):
    files = upload(client, fx.docx(tmp_path / "Ödev Raporu.docx", ["Çağrı ığdır şüphe"]),
                   fx.docx(tmp_path / "ikinci.docx", ["İkinci belge"]))
    job = run_job(client, {"type": "convert", "files": [f["id"] for f in files],
                           "target": ".odt"})
    assert job["status"] == "bitti", job
    assert [f["name"] for f in job["files"]] == ["Ödev Raporu.odt", "ikinci.odt"]
    data = client.get(f"/api/files/{job['files'][0]['id']}/download").content
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert "Çağrı ığdır şüphe" in z.read("content.xml").decode("utf-8")
