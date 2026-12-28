import os
import subprocess
import sys

from typer.testing import CliRunner

from tests.fixtures import make_fixtures as fx
from toolia.cli import app

runner = CliRunner()


def test_merge_with_default_output_name(tmp_path):
    a = fx.numbered(tmp_path / "a.pdf", 2, with_toc=False)
    b = fx.numbered(tmp_path / "b.pdf", 1, label="Ek", with_toc=False)
    r = runner.invoke(app, ["birlestir", str(a), str(b)])
    assert r.exit_code == 0, r.output
    assert fx.labels(tmp_path / "a_birlesik.pdf") == ["Sayfa 1", "Sayfa 2", "Ek 1"]
    # İkinci çalıştırma öncekinin üstüne yazmaz
    r = runner.invoke(app, ["birlestir", str(a), str(b)])
    assert (tmp_path / "a_birlesik (2).pdf").exists()


def test_select_and_rotate(tmp_path):
    a = fx.numbered(tmp_path / "a.pdf", 5, with_toc=False)
    out = tmp_path / "s.pdf"
    assert runner.invoke(app, ["sec", str(a), "5,1", "-o", str(out)]).exit_code == 0
    assert fx.labels(out) == ["Sayfa 5", "Sayfa 1"]
    assert runner.invoke(app, ["dondur", str(out), "90", "-o", str(out)]).exit_code == 0


def test_split_reports_count(tmp_path):
    a = fx.numbered(tmp_path / "a.pdf", 6)
    r = runner.invoke(app, ["bol", str(a), "--mod", "n", "--n", "3"])
    assert r.exit_code == 0, r.output
    assert "2 dosya" in r.output
    assert len(list((tmp_path / "a_parcalar").glob("*.pdf"))) == 2


def test_friendly_error_for_encrypted_pdf(tmp_path):
    a = fx.numbered(tmp_path / "a.pdf", 2, password="gizli")
    r = runner.invoke(app, ["sil", str(a), "1"])
    assert r.exit_code == 2
    assert "şifreli" in r.output
    assert "Traceback" not in r.output


def test_friendly_error_for_bad_range(tmp_path):
    a = fx.numbered(tmp_path / "a.pdf", 2, with_toc=False)
    r = runner.invoke(app, ["sec", str(a), "7"])
    assert r.exit_code == 2
    assert "7. sayfa yok" in r.output


def test_info_json(tmp_path):
    a = fx.numbered(tmp_path / "a.pdf", 3, with_toc=False)
    r = runner.invoke(app, ["bilgi", str(a), "--json"])
    assert r.exit_code == 0
    assert '"page_count": 3' in r.output


def test_images_roundtrip(tmp_path):
    jpg = fx.photo_jpeg(tmp_path / "foto.jpg")
    assert runner.invoke(app, ["resimden", str(jpg)]).exit_code == 0
    pdf = tmp_path / "foto_resimler.pdf"
    assert pdf.exists()
    r = runner.invoke(app, ["resme", str(pdf), "--dpi", "72"])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "foto_resimler_resimler" / "foto_resimler_1.png").exists()


def test_watermark_and_page_numbers(tmp_path):
    import pymupdf

    a = fx.numbered(tmp_path / "a.pdf", 3, with_toc=False)
    r = runner.invoke(app, ["filigran", str(a), "--yazi", "GİZLİ", "--sayfalar", "2"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(app, ["sayfa-no", str(tmp_path / "a_filigranli.pdf"), "--bicim",
                            "Sayfa {n} / {N}", "--kapak", "-o", str(tmp_path / "s.pdf")])
    assert r.exit_code == 0, r.output
    with pymupdf.open(tmp_path / "s.pdf") as doc:
        assert "GİZLİ" in doc[1].get_text() and "GİZLİ" not in doc[0].get_text()
        assert "Sayfa 2 / 2" in doc[2].get_text()
    r = runner.invoke(app, ["sayfa-no", str(a), "--bicim", "numara"])
    assert r.exit_code == 2 and "{n}" in r.output


def test_compress_encrypt_clean_repair(tmp_path):
    a = fx.numbered(tmp_path / "a.pdf", 2, with_toc=False)
    r = runner.invoke(app, ["sikistir", str(a), "--seviye", "kayipsiz"])
    assert r.exit_code == 0, r.output
    assert "MB" in r.output and (tmp_path / "a_kucuk.pdf").exists()
    r = runner.invoke(app, ["sifrele", str(a), "--yeni-sifre", "parola1"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(app, ["sifre-kaldir", str(tmp_path / "a_sifreli.pdf"), "--sifre", "yanlis"])
    assert r.exit_code == 2 and "yanlış" in r.output
    r = runner.invoke(app, ["meta-temizle", str(a)])
    assert r.exit_code == 0, r.output
    b = fx.broken(tmp_path / "b.pdf")
    r = runner.invoke(app, ["onar", str(b)])
    assert r.exit_code == 0 and fx.labels(tmp_path / "b_onarilmis.pdf")[2] == "Sayfa 3"


def test_send_to_dispatches_by_type(tmp_path):
    img1 = fx.photo_jpeg(tmp_path / "foto1.jpg")
    img2 = fx.transparent_png(tmp_path / "foto2.png")
    pdf = fx.numbered(tmp_path / "zaten.pdf", 1, with_toc=False)
    other = tmp_path / "veri.xyz"
    other.write_text("x")
    r = runner.invoke(app, ["gonder", str(img1), str(img2), str(pdf), str(other)])
    assert r.exit_code == 2, r.output  # .xyz çevrilemedi ama diğerleri bitti
    assert "zaten PDF" in r.output and "veri.xyz" in r.output
    import pymupdf

    with pymupdf.open(tmp_path / "foto1_resimler.pdf") as doc:
        assert doc.page_count == 2


def test_word_and_excel_commands(tmp_path):
    rows = [["Ürün", "Fiyat"], ["Çay", "12,50"], ["Simit", "15,00"]]
    pdf = fx.table_pdf(tmp_path / "liste.pdf", [rows])
    r = runner.invoke(app, ["excel", str(pdf)])
    assert r.exit_code == 0, r.output
    assert "1 sayfada 1 tablo bulundu." in r.output and (tmp_path / "liste.xlsx").is_file()
    r = runner.invoke(app, ["word", str(pdf)])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "liste.docx").is_file()
    r = runner.invoke(app, ["excel", str(fx.numbered(tmp_path / "yazi.pdf", 1, with_toc=False))])
    assert r.exit_code == 2 and "tablo bulunamadı" in r.output


def test_donustur_images(tmp_path):
    png = fx.transparent_png(tmp_path / "Şeffaf logo.png")
    jpg = fx.photo_jpeg(tmp_path / "foto.jpeg")
    r = runner.invoke(app, ["donustur", str(png), str(jpg), "--hedef", "JPEG", "-d",
                            str(tmp_path / "cikti")])
    # foto.jpeg zaten JPG (.jpeg = .jpg): hata değil, atlanır (Gönder > "JPG'ye çevir" karışık
    # seçimle çağrılır); logo çevrilir
    assert r.exit_code == 0, r.output
    assert (tmp_path / "cikti" / "Şeffaf logo.jpg").read_bytes()[:3] == b"\xff\xd8\xff"
    assert "saydam" in r.output and "Atlandı (zaten JPG): foto.jpeg" in r.output
    assert not (tmp_path / "cikti" / "foto.jpg").exists()
    # JPG'ye çevrilemeyen tür hata kalır; yanındaki resim yine çevrilir
    doc = tmp_path / "rapor.docx"
    doc.write_bytes(b"PK")
    r = runner.invoke(app, ["donustur", str(doc), str(png), "--hedef", "jpg"])
    assert r.exit_code == 2, r.output
    assert "'rapor.docx' JPG biçimine çevrilemez" in r.output
    assert (tmp_path / "Şeffaf logo.jpg").is_file()
    r = runner.invoke(app, ["donustur", str(png), "--hedef", "webp"])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "Şeffaf logo.webp").is_file()
    r = runner.invoke(app, ["donustur", str(png), "--hedef", "exe"])
    assert r.exit_code == 2 and "Desteklenmeyen hedef" in r.output


def _redirected(*args):
    """Komutu ayrı süreçte, çıktısı Türkçe Windows'ta boruya giderken olduğu gibi çalıştırır."""
    env = os.environ | {"PYTHONIOENCODING": "cp1254", "PYTHONUTF8": "0"}
    r = subprocess.run([sys.executable, "-P", "-m", "toolia", *map(str, args)],
                       capture_output=True, env=env, timeout=60)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def test_help_survives_redirected_output():
    code, out, err = _redirected("--help")
    assert code == 0, err
    assert "Çevrimdışı".casefold() in out.casefold() and "↔" in out


def test_compress_report_survives_redirected_output(tmp_path):
    a = fx.numbered(tmp_path / "ağaç.pdf", 2, with_toc=False)
    code, out, err = _redirected("sikistir", a, "--seviye", "kayipsiz")
    assert code == 0, err
    assert "ağaç.pdf" in out and "→" in out
