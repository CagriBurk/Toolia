"""PDF → Markdown: çekirdek dönüşüm, API işi, şifre gizliliği ve CLI testleri."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from typer.testing import CliRunner

from tests.fixtures import make_fixtures as fx
from toolia import engines, proc
from toolia.api import app as app_module
from toolia.api import routes_jobs
from toolia.cli import app as cli_app
from toolia.convert.to_markdown import pdf_to_markdown
from toolia.errors import EncryptedPdfError
from toolia.jobs.manager import LIMITS, JobManager
from toolia.storage import FileStore

runner = CliRunner()


@pytest.fixture
def client(settings, monkeypatch):
    monkeypatch.setattr(engines, "detect_all", lambda _s: [])
    with TestClient(app_module.create_app(settings, start_background=False)) as c:
        assert c.get("/api/session").status_code == 200
        yield c


def _upload(client: TestClient, path: Path) -> dict:
    r = client.post("/api/files", files=[("files", (path.name, path.read_bytes()))])
    assert r.status_code == 200, r.text
    return r.json()[0]


def _run_job(client: TestClient, payload: dict) -> dict:
    r = client.post("/api/jobs", json=payload)
    assert r.status_code == 200, r.text
    client.app.state.jobs.wait(r.json()["id"], timeout=120)
    return client.get(f"/api/jobs/{r.json()['id']}").json()


def _png_bytes(size: tuple[int, int], color: str = "royalblue") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def _styled_pdf(path: Path) -> Path:
    """Başlık seviyeleri, kalın/italik/kod, kod bloğu ve listeler içeren PDF."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    # 3 başlık seviyesi + uzun gövde metni (gövde boyutu 11 pt baskın).
    page.insert_text((72, 80), "Ana Baslik", fontsize=22, fontname="hebo")
    page.insert_text((72, 115), "Alt Bolum", fontsize=16, fontname="hebo")
    page.insert_text((72, 145), "Ucuncu Seviye", fontsize=13.5, fontname="hebo")

    # Gövde metni: mod 11 pt olsun diye yeterli karakter.
    body = (
        "Bu normal govde paragrafidir ve belge genelinde baskin yazi boyutunu belirler. "
        "Ikinci cumlede ek aciklama yer alir."
    )
    page.insert_textbox(pymupdf.Rect(72, 165, 520, 210), body, fontsize=11, fontname="helv")

    # Aynı satırda kalın, italik ve satır içi kod.
    y = 230
    page.insert_text((72, y), "Metinde ", fontsize=11, fontname="helv")
    page.insert_text((118, y), "kalin", fontsize=11, fontname="hebo")
    page.insert_text((150, y), " ve ", fontsize=11, fontname="helv")
    page.insert_text((170, y), "italik", fontsize=11, fontname="heit")
    page.insert_text((200, y), " ve ", fontsize=11, fontname="helv")
    page.insert_text((220, y), "my_func()", fontsize=11, fontname="cour")
    page.insert_text((285, y), " geciyor.", fontsize=11, fontname="helv")

    # Ardışık eş-aralıklı kod bloğu.
    page.insert_text((72, 270), "def topla(a, b):", fontsize=10, fontname="cour")
    page.insert_text((96, 286), "return a + b", fontsize=10, fontname="cour")

    # Madde ve numaralı listeler.
    page.insert_text((72, 330), "• Birinci madde", fontsize=11, fontname="helv")
    page.insert_text((72, 348), "– Ikinci madde", fontsize=11, fontname="helv")
    page.insert_text((72, 380), "1. Ilk adim", fontsize=11, fontname="helv")
    page.insert_text((72, 398), "2. Son adim", fontsize=11, fontname="helv")

    doc.save(path)
    doc.close()
    return path


def _images_pdf(path: Path) -> Path:
    """Büyük gömülü resim, tekrarlanan aynı xref logo ve <32×32 küçük ikon içeren 2 sayfa."""
    big_png = _png_bytes((120, 90), "crimson")
    logo_png = _png_bytes((48, 48), "seagreen")
    tiny_png = _png_bytes((16, 16), "gold")

    doc = pymupdf.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((72, 72), "Gorselli Belge", fontsize=18, fontname="hebo")
    p1.insert_text((72, 110), "Asagida buyuk bir sekil ve kucuk bir ikon var.", fontsize=11)
    p1.insert_image(pymupdf.Rect(72, 140, 220, 250), stream=big_png)
    p1.insert_image(pymupdf.Rect(72, 260, 120, 308), stream=logo_png)
    p1.insert_image(pymupdf.Rect(200, 260, 216, 276), stream=tiny_png)

    # 2. sayfada aynı logo nesnesini xref ile yeniden ekle (tekilleştirilmeli).
    logo_xref = next(i[0] for i in doc.get_page_images(0) if i[2] == 48 and i[3] == 48)
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((72, 110), "Ikinci sayfada ayni logo tekrar ediyor.", fontsize=11)
    p2.insert_image(pymupdf.Rect(72, 140, 120, 188), xref=logo_xref)

    doc.save(path)
    doc.close()
    return path


def _header_footer_pdf(path: Path, pages: int = 4) -> Path:
    """Üstbilgi ve altbilgisi tekrarlanan çok sayfalı belge."""
    doc = pymupdf.open()
    for i in range(1, pages + 1):
        p = doc.new_page(width=595, height=842)
        p.insert_text((72, 42), "Sirket Yillik Raporu 2026", fontsize=9, fontname="helv")
        p.insert_text((72, 140), f"Bolum {i}", fontsize=18, fontname="hebo")
        body = (
            f"Bu {i}. sayfanin ozgun govde metnidir ve belgenin ana icerigini olusturur. "
            "Tekrarlanmayan metin korunmalidir."
        )
        p.insert_textbox(pymupdf.Rect(72, 170, 520, 250), body, fontsize=11, fontname="helv")
        p.insert_text((260, 810), f"Sayfa {i} / {pages}", fontsize=9, fontname="helv")
    doc.save(path)
    doc.close()
    return path


# --- çekirdek birim testleri -------------------------------------------------------------------


def test_headings_inline_styles_code_block_and_lists(tmp_path):
    pdf = _styled_pdf(tmp_path / "stil.pdf")
    res = pdf_to_markdown(pdf, tmp_path / "stil.md")
    assert not res.is_zip and res.image_count == 0 and res.page_count == 1
    assert res.output == tmp_path / "stil.md"
    assert res.warnings == []

    md = res.output.read_text(encoding="utf-8")
    assert "# Ana Baslik" in md
    assert "## Alt Bolum" in md
    assert "### Ucuncu Seviye" in md
    assert "**kalin**" in md
    assert "*italik*" in md
    assert "`my_func()`" in md
    assert "```\ndef topla(a, b):\n" in md and "return a + b\n```" in md
    assert "- Birinci madde\n- Ikinci madde" in md
    assert "1. Ilk adim\n2. Son adim" in md


def test_table_to_markdown_without_duplicate_text(tmp_path):
    rows = [
        ["Urun", "Adet", "Tutar"],
        ["Defter", "3", "120,00"],
        ["Kalem", "5", "45,50"],
    ]
    pdf = fx.table_pdf(tmp_path / "tablo.pdf", [rows], prose="Aylik kirtasiye harcama ozeti.")
    res = pdf_to_markdown(pdf, tmp_path / "tablo.md")
    md = res.output.read_text(encoding="utf-8")

    assert "Aylik kirtasiye harcama ozeti." in md
    assert "| Urun | Adet | Tutar |" in md
    assert "| --- | --- | --- |" in md
    assert "| Defter | 3 | 120,00 |" in md
    assert "| Kalem | 5 | 45,50 |" in md
    # Tablo metni normal paragraf akışında ikinci kez yazılmamalı.
    assert md.count("Defter") == 1
    assert md.count("120,00") == 1


def test_repeating_headers_and_footers_removed_on_multipage(tmp_path):
    pdf = _header_footer_pdf(tmp_path / "rapor.pdf", pages=4)
    res = pdf_to_markdown(pdf, tmp_path / "rapor.md")
    md = res.output.read_text(encoding="utf-8")

    assert "Sirket Yillik Raporu" not in md
    assert "Sayfa 1 / 4" not in md and "Sayfa 4 / 4" not in md
    for i in range(1, 5):
        assert f"# Bolum {i}" in md
        assert f"Bu {i}. sayfanin ozgun govde metnidir" in md


def test_images_extract_zip_and_deduplicate_and_skip_small(tmp_path):
    pdf = _images_pdf(tmp_path / "gorsel.pdf")
    res = pdf_to_markdown(pdf, tmp_path / "gorsel.md", extract_images=True)

    assert res.is_zip is True
    assert res.output == tmp_path / "gorsel.zip"
    assert res.image_count == 2  # büyük + logo (küçük 16×16 atlandı, 2. sayfadaki aynı xref tek)
    with zipfile.ZipFile(res.output) as zf:
        names = set(zf.namelist())
        assert "gorsel.md" in names
        assert "gorseller/sayfa-1-1.png" in names
        assert "gorseller/sayfa-1-2.png" in names
        assert len([n for n in names if n.startswith("gorseller/")]) == 2
        md = zf.read("gorsel.md").decode("utf-8")
        assert "![Sayfa 1 görsel 1](gorseller/sayfa-1-1.png)" in md
        assert "![Sayfa 1 görsel 2](gorseller/sayfa-1-2.png)" in md
        # Çıkarılan PNG gerçekten geçerli görsel olmalı.
        with Image.open(io.BytesIO(zf.read("gorseller/sayfa-1-1.png"))) as im:
            assert im.size == (120, 90)


def test_extract_images_false_outputs_plain_md(tmp_path):
    pdf = _images_pdf(tmp_path / "gorsel.pdf")
    res = pdf_to_markdown(pdf, tmp_path / "gorsel.md", extract_images=False)

    assert res.is_zip is False
    assert res.image_count == 0
    assert res.output == tmp_path / "gorsel.md"
    md = res.output.read_text(encoding="utf-8")
    assert "Gorselli Belge" in md
    assert "gorseller/" not in md


def test_requested_zip_without_images_is_a_real_zip(tmp_path):
    """`-o ad.zip` istendi ama görsel yok: düz metin `.zip` adıyla yazılmaz."""
    pdf = _images_pdf(tmp_path / "gorsel.pdf")
    res = pdf_to_markdown(pdf, tmp_path / "paket.ZIP", extract_images=False)

    assert res.is_zip is True and res.image_count == 0
    assert res.output == tmp_path / "paket.ZIP"
    with zipfile.ZipFile(res.output) as zf:
        assert zf.namelist() == ["paket.md"]
        assert "Gorselli Belge" in zf.read("paket.md").decode("utf-8")


def test_scanned_textless_pdf_warns_about_ocr(tmp_path):
    pdf = fx.scanned(tmp_path / "tarama.pdf")
    res = pdf_to_markdown(pdf, tmp_path / "tarama.md", extract_images=False)
    assert any(
        "Bu PDF'te seçilebilir metin yok; önce OCR yapıp sonra Markdown'a çevir." in w
        for w in res.warnings
    )


def test_page_ranges_password_progress_and_cancel(tmp_path):
    pdf = fx.numbered(tmp_path / "s.pdf", 4, with_toc=False, password="gizli")
    with pytest.raises(EncryptedPdfError):
        pdf_to_markdown(pdf, tmp_path / "o.md")

    seen: list[float] = []
    res = pdf_to_markdown(
        pdf,
        tmp_path / "o.md",
        spec="2, 4",
        password="gizli",
        on_progress=lambda f, _m: seen.append(f),
    )
    assert res.page_count == 2
    assert seen == sorted(seen) and seen[-1] == 1.0
    md = res.output.read_text(encoding="utf-8")
    assert "Sayfa 2" in md and "Sayfa 4" in md
    assert "Sayfa 1" not in md and "Sayfa 3" not in md

    # İptal: `proc.cancel_scope` ile yarıda durur ve çıktı dosyası yazılmaz.
    calls = 0

    def cancel_after_one() -> bool:
        nonlocal calls
        calls += 1
        return calls >= 2

    cancelled_out = tmp_path / "iptal.md"
    with proc.cancel_scope(cancel_after_one), pytest.raises(proc.Cancelled):
        pdf_to_markdown(pdf, cancelled_out, password="gizli")
    assert not cancelled_out.exists()


# --- API ve CLI testleri -----------------------------------------------------------------------


def test_job_manager_pdf_to_md_pipeline_and_password_privacy(settings, tmp_path):
    """Pydantic JobRequest + JobManager + pdf_to_md işçisi + FileStore uçtan uca."""
    assert LIMITS["pdf_to_md"] == 1
    store = FileStore(settings.files_dir)
    manager = JobManager(store, settings)
    try:
        # 1. Metin PDF → .md (kind="markdown")
        text_meta = store.add_file(
            _styled_pdf(tmp_path / "ders notu.pdf"), "ders notu.pdf", source="upload"
        )
        req1 = routes_jobs._adapter.validate_python(
            {"type": "pdf_to_md", "file": text_meta.id, "extract_images": True}
        )
        j1 = manager.wait(manager.submit(req1).id, timeout=30)
        assert j1.status == "bitti", j1.error
        out1 = store.get(j1.outputs[0])
        assert out1.name == "ders notu.md" and out1.kind == "markdown"
        assert "# Ana Baslik" in store.path(out1.id).read_text(encoding="utf-8")

        # 2. Görselli PDF + extract_images=True → .zip; False → .md
        img_meta = store.add_file(
            _images_pdf(tmp_path / "sekiller.pdf"), "sekiller.pdf", source="upload"
        )
        req2 = routes_jobs._adapter.validate_python(
            {"type": "pdf_to_md", "file": img_meta.id, "extract_images": True}
        )
        j2 = manager.wait(manager.submit(req2).id, timeout=30)
        assert j2.status == "bitti", j2.error
        out2 = store.get(j2.outputs[0])
        assert out2.name == "sekiller.zip" and out2.kind == "zip"
        with zipfile.ZipFile(store.path(out2.id)) as zf:
            assert {"sekiller.md", "gorseller/sayfa-1-1.png"} <= set(zf.namelist())

        req3 = routes_jobs._adapter.validate_python(
            {"type": "pdf_to_md", "file": img_meta.id, "extract_images": False}
        )
        j3 = manager.wait(manager.submit(req3).id, timeout=30)
        assert j3.status == "bitti", j3.error
        out3 = store.get(j3.outputs[0])
        assert out3.name == "sekiller.md" and out3.kind == "markdown"

        # İstenen addaki .md/.zip, sonucun türüne göre değişir; çift uzantı olmaz.
        for asked, images, expected, inner in [("notlar.md", True, "notlar.zip", "notlar.md"),
                                               ("paket.zip", False, "paket.md", None),
                                               ("paket.zip", True, "paket.zip", "paket.md")]:
            req = routes_jobs._adapter.validate_python(
                {"type": "pdf_to_md", "file": img_meta.id, "extract_images": images,
                 "name": asked})
            job = manager.wait(manager.submit(req).id, timeout=30)
            assert job.status == "bitti", job.error
            out = store.get(job.outputs[0])
            assert out.name == expected, (asked, out.name)
            if inner:
                with zipfile.ZipFile(store.path(out.id)) as zf:
                    assert inner in zf.namelist(), zf.namelist()

        # 3. Şifreli PDF: `password` iş kaydına ve view'a sızmamalı.
        enc_meta = store.add_file(
            fx.numbered(tmp_path / "kilitli.pdf", 2, with_toc=False, password="cok-gizli-sifre"),
            "kilitli.pdf",
            source="upload",
        )
        req4 = routes_jobs._adapter.validate_python(
            {
                "type": "pdf_to_md",
                "file": enc_meta.id,
                "pages": "2",
                "password": "cok-gizli-sifre",
                "name": "ozel cikti",
            }
        )
        j4 = manager.wait(manager.submit(req4).id, timeout=30)
        assert j4.status == "bitti", j4.error
        out4 = store.get(j4.outputs[0])
        assert out4.name == "ozel cikti.md" and out4.kind == "markdown"
        assert any("şifre taşımaz" in w for w in j4.warnings)
        record = (settings.jobs_dir / f"{j4.id}.json").read_text(encoding="utf-8")
        assert "cok-gizli-sifre" not in record
        assert "cok-gizli-sifre" not in json.dumps(manager.view(j4))
    finally:
        manager.shutdown()


def test_api_pdf_to_md_job_md_and_zip_and_password_privacy(client, tmp_path):
    assert LIMITS["pdf_to_md"] == 1

    # 1. Görselsiz metin PDF → doğrudan .md (kind="markdown"), metin ucu okunabilir.
    text_pdf = _styled_pdf(tmp_path / "ders notu.pdf")
    meta = _upload(client, text_pdf)
    job = _run_job(client, {"type": "pdf_to_md", "file": meta["id"], "extract_images": True})
    assert job["status"] == "bitti", job
    out = job["files"][0]
    assert out["name"] == "ders notu.md" and out["kind"] == "markdown"
    body = client.get(f"/api/files/{out['id']}/text").json()
    assert "# Ana Baslik" in body["text"]

    # 2. Görselli PDF + extract_images=True → .zip; extract_images=False → .md.
    img_pdf = _images_pdf(tmp_path / "sekiller.pdf")
    img_meta = _upload(client, img_pdf)
    zip_job = _run_job(
        client, {"type": "pdf_to_md", "file": img_meta["id"], "extract_images": True}
    )
    assert zip_job["status"] == "bitti", zip_job
    assert zip_job["files"][0]["name"] == "sekiller.zip"
    assert zip_job["files"][0]["kind"] == "zip"
    zip_path = client.app.state.store.path(zip_job["files"][0]["id"])
    with zipfile.ZipFile(zip_path) as zf:
        assert "sekiller.md" in zf.namelist()
        assert "gorseller/sayfa-1-1.png" in zf.namelist()

    md_job = _run_job(
        client, {"type": "pdf_to_md", "file": img_meta["id"], "extract_images": False}
    )
    assert md_job["status"] == "bitti", md_job
    assert md_job["files"][0]["name"] == "sekiller.md"
    assert md_job["files"][0]["kind"] == "markdown"

    # 3. Şifreli PDF: `password` alanı iş kaydına ve API yanıtına sızmamalı.
    enc_pdf = fx.numbered(tmp_path / "kilitli.pdf", 2, with_toc=False, password="cok-gizli-sifre")
    enc_meta = _upload(client, enc_pdf)
    enc_job = _run_job(
        client,
        {
            "type": "pdf_to_md",
            "file": enc_meta["id"],
            "pages": "2",
            "password": "cok-gizli-sifre",
            "name": "ozel cikti",
        },
    )
    assert enc_job["status"] == "bitti", enc_job
    assert enc_job["files"][0]["name"] == "ozel cikti.md"
    assert any("şifre taşımaz" in w for w in enc_job["warnings"])
    record = (client.app.state.settings.jobs_dir / f"{enc_job['id']}.json").read_text("utf-8")
    assert "cok-gizli-sifre" not in record
    assert "cok-gizli-sifre" not in json.dumps(enc_job)


def test_cli_pdf_md_command(tmp_path):
    pdf = _images_pdf(tmp_path / "not.pdf")
    out_md = tmp_path / "sade.md"
    r1 = runner.invoke(cli_app, ["pdf-md", str(pdf), "--gorselsiz", "-o", str(out_md)])
    assert r1.exit_code == 0, r1.output
    assert out_md.is_file() and "Gorselli Belge" in out_md.read_text(encoding="utf-8")

    r2 = runner.invoke(cli_app, ["pdf-md", str(pdf), "--sayfalar", "1"])
    assert r2.exit_code == 0, r2.output
    assert (tmp_path / "not.zip").is_file()

    # Var olan not.zip'in üzerine yazılmaz (yalnız .md adı boş diye).
    before = (tmp_path / "not.zip").read_bytes()
    r3 = runner.invoke(cli_app, ["pdf-md", str(pdf)])
    assert r3.exit_code == 0, r3.output
    assert (tmp_path / "not.zip").read_bytes() == before
    assert (tmp_path / "not (2).zip").is_file()
