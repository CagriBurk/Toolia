"""Faz 6: sıkıştırma, şifreleme, meta temizliği, onarım, OCR."""

from pathlib import Path

import pikepdf
import pymupdf
import pytest

from tests.fixtures import make_fixtures as fx
from toolia import engines
from toolia.core import compress, ocr, security
from toolia.errors import EncryptedPdfError, TooliaError
from toolia.settings import Settings

TESSERACT = engines.detect_tesseract(Settings())
GHOSTSCRIPT = engines.detect_ghostscript(Settings())
needs_ocr = pytest.mark.skipif(not TESSERACT.ok, reason="Tesseract (tur+eng) yok")


# --- sıkıştırma -----------------------------------------------------------------------------


def test_balanced_shrinks_scans(tmp_path: Path):
    src = fx.scanned_turkish(tmp_path / "s.pdf", pages=2, dpi=300, noise=True)
    r = compress.compress(src, tmp_path / "o.pdf", "dengeli")
    assert not r.kept_original
    assert r.after < r.before * 0.6, (r.before, r.after)
    with pymupdf.open(r.output) as doc:
        assert doc.page_count == 2


def test_lossless_keeps_text_and_never_grows(tmp_path: Path):
    src = fx.numbered(tmp_path / "n.pdf", 3)
    r = compress.compress(src, tmp_path / "o.pdf", "kayipsiz")
    assert r.after <= r.before
    assert fx.labels(r.output) == ["Sayfa 1", "Sayfa 2", "Sayfa 3"]


def test_original_kept_when_not_smaller(tmp_path: Path):
    src = tmp_path / "k.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(src, garbage=4, deflate=True, use_objstms=1)
    r = compress.compress(src, tmp_path / "o.pdf", "guclu")
    assert r.kept_original and r.output.read_bytes() == src.read_bytes()
    assert "orijinal korundu" in r.warnings[-1]


@pytest.mark.skipif(not GHOSTSCRIPT.available, reason="Ghostscript yok")
def test_strong_with_ghostscript(tmp_path: Path):
    src = fx.scanned_turkish(tmp_path / "s.pdf", dpi=300, noise=True)
    r = compress.compress(src, tmp_path / "o.pdf", "guclu", ghostscript=GHOSTSCRIPT.path)
    assert r.after < r.before * 0.5


# --- şifreleme ------------------------------------------------------------------------------


def test_encrypt_is_aes256_with_permissions(tmp_path: Path):
    src = fx.numbered(tmp_path / "n.pdf", 2)
    out = tmp_path / "s.pdf"
    r = security.encrypt(src, out, "açılış1", owner_password="sahip-ş", allow_copy=False)
    assert any("kısıt" in n for n in r.notes)
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(out)
    with pikepdf.open(out, password="açılış1") as pdf:
        assert pdf.encryption.R == 6 and pdf.encryption.bits == 256
        assert not pdf.allow.extract and pdf.allow.print_highres
    assert fx.labels(out, password="açılış1") == ["Sayfa 1", "Sayfa 2"]


def test_encrypt_short_password(tmp_path: Path):
    with pytest.raises(TooliaError, match="en az 4"):
        security.encrypt(fx.numbered(tmp_path / "n.pdf", 1), tmp_path / "o.pdf", "abc")


def test_decrypt_needs_correct_password(tmp_path: Path):
    src = fx.numbered(tmp_path / "s.pdf", 2, password="gizli")
    with pytest.raises(EncryptedPdfError, match="yanlış"):
        security.decrypt(src, tmp_path / "o.pdf", "yanlis")
    security.decrypt(src, tmp_path / "o.pdf", "gizli")
    with pikepdf.open(tmp_path / "o.pdf") as pdf:
        assert not pdf.is_encrypted


def test_decrypt_plain_file_is_reported(tmp_path: Path):
    with pytest.raises(TooliaError, match="zaten şifresiz"):
        security.decrypt(fx.numbered(tmp_path / "n.pdf", 1), tmp_path / "o.pdf")


def test_owner_only_restrictions_removed(tmp_path: Path):
    src = fx.numbered(tmp_path / "n.pdf", 1)
    restricted = tmp_path / "k.pdf"
    with pikepdf.open(src) as pdf:
        pdf.save(restricted, encryption=pikepdf.Encryption(
            user="", owner="sahip", allow=pikepdf.Permissions(extract=False)))
    r = security.decrypt(restricted, tmp_path / "o.pdf")
    assert "Kısıtlar" in r.notes[0]


# --- meta veri ve onarım --------------------------------------------------------------------


def test_clean_metadata(tmp_path: Path):
    src = fx.with_metadata(tmp_path / "m.pdf")
    out = tmp_path / "o.pdf"
    r = security.clean_metadata(src, out)
    text = r.notes[0]
    for word in ("Author", "XMP", "gömülü dosyalar", "JavaScript"):
        assert word in text, text
    with pikepdf.open(out) as pdf:
        assert "/Author" not in pdf.docinfo
        assert "/Metadata" not in pdf.Root
        assert "/EmbeddedFiles" not in pdf.Root.get("/Names", {})
    assert fx.labels(out) == ["Sayfa 1", "Sayfa 2"]
    assert b"Gizli Yazar" not in out.read_bytes()


def test_repair_broken_xref(tmp_path: Path):
    src = fx.broken(tmp_path / "b.pdf")
    out = tmp_path / "o.pdf"
    r = security.repair(src, out)
    assert r.notes
    assert fx.labels(out) == ["Sayfa 1", "Sayfa 2", "Sayfa 3"]
    with pikepdf.open(out) as pdf:  # artık uyarısız açılır
        assert not pdf.get_warnings()


def test_repair_garbage_fails_clearly(tmp_path: Path):
    junk = tmp_path / "cop.pdf"
    junk.write_bytes(b"%PDF-1.7\nbu bir pdf degil")
    with pytest.raises(TooliaError, match="cop.pdf"):
        security.repair(junk, tmp_path / "o.pdf")


# --- OCR ------------------------------------------------------------------------------------


@needs_ocr
def test_ocr_turkish_scan(tmp_path: Path):
    src = fx.scanned_turkish(tmp_path / "s.pdf", pages=2)
    steps: list[str] = []
    r = ocr.ocr(src, tmp_path / "o.pdf", tesseract=TESSERACT.path,
                ghostscript=GHOSTSCRIPT.path, on_progress=lambda f, m: steps.append(m))
    assert r.page_count == 2 and r.pages_with_text == 2
    assert any(s.startswith("Metin tanınıyor") for s in steps)
    with pymupdf.open(r.output) as doc:
        # Ctrl+F ile ğ/ş/İ içeren kelimeler bulunur.
        assert doc[0].search_for("öğrenciler") and doc[0].search_for("yaşıyor")
        assert "Sayfa 2" in doc[1].get_text()


@needs_ocr
def test_ocr_skips_text_pages_and_handles_password(tmp_path: Path):
    src = fx.numbered(tmp_path / "n.pdf", 2, password="gizli")
    r = ocr.ocr(src, tmp_path / "o.pdf", password="gizli", tesseract=TESSERACT.path)
    assert r.pages_with_text == 2
    assert any("atlandı" in w for w in r.warnings)


@needs_ocr
def test_ocr_cancel(tmp_path: Path):
    src = fx.scanned_turkish(tmp_path / "s.pdf", pages=3)
    with pytest.raises(ocr.OcrCancelled):
        ocr.ocr(src, tmp_path / "o.pdf", tesseract=TESSERACT.path, should_cancel=lambda: True)
    assert not (tmp_path / "o.pdf").exists()


def test_ocr_child_ignores_modules_in_working_directory(tmp_path: Path, monkeypatch):
    """G-07: `python -m` çalışma klasörünü modül yolunun başına koyar; komut satırı
    İndirilenler'de çalışırken oraya bırakılmış `ocrmypdf.py` yüklenirdi. Alt süreç `-P` ile ve
    geçici klasörde başlar; göreli girdi yolu yine tam yola çevrilir."""
    import json
    import subprocess
    import sys

    fx.numbered(tmp_path / "a.pdf", 1)
    monkeypatch.chdir(tmp_path)
    seen = {}

    class Stop(Exception):
        pass

    def fake_spawn(args, **kw):
        seen.update(args=args, **kw)
        raise Stop

    monkeypatch.setattr(ocr.proc, "spawn", fake_spawn)
    with pytest.raises(Stop):
        ocr.ocr(Path("a.pdf"), tmp_path / "b.pdf")
    assert seen["args"][:4] == [sys.executable, "-P", "-m", "toolia.core._ocr_run"]
    assert Path(seen["cwd"]) != tmp_path and Path(seen["cwd"]).name.startswith("pa-ocr-")
    assert seen["env"]["PYTHONSAFEPATH"] == "1"
    assert json.loads(seen["args"][4])["input"] == str(tmp_path / "a.pdf")
    # -P gerçekten işe yarıyor: çalışma klasöründeki modül yüklenmez
    (tmp_path / "zz_ocr_kacirma.py").write_text("raise SystemExit(7)", encoding="utf-8")
    r = subprocess.run([sys.executable, "-P", "-c", "import zz_ocr_kacirma"], cwd=tmp_path,
                       capture_output=True)
    assert r.returncode == 1 and b"ModuleNotFoundError" in r.stderr


@pytest.mark.skipif(not GHOSTSCRIPT.path, reason="Ghostscript yok")
@pytest.mark.parametrize("name", ["@belge.pdf", "-dNOSAFER.pdf", "yuzde%d.pdf"])
def test_g08_ghostscript_takes_odd_names_as_files(tmp_path: Path, monkeypatch, name: str):
    """G-08: girdi `str(src)` olarak veriliyordu: `@belge.pdf` seçenek dosyası, `-dNOSAFER.pdf`
    seçenek sayılırdı. Çıktı yolundaki `%` da biçim belirtecidir. Artık `-f` ve tam yol."""
    work = tmp_path / "yuzde%d klasor"
    out_dir = tmp_path / "cikti"
    work.mkdir()
    out_dir.mkdir()
    fx.numbered(work / name, 2)
    monkeypatch.chdir(work)
    seen = []
    real = compress.proc.run_lines
    monkeypatch.setattr(compress.proc, "run_lines",
                        lambda args, **kw: seen.append((args, kw)) or real(args, **kw))
    assert compress._ghostscript(GHOSTSCRIPT.path, Path(name), out_dir / "gs.pdf")
    args, kw = seen[0]
    assert args[-2:] == ["-f", str(work / name)] and "-sOutputFile=gs.pdf" in args
    assert kw["cwd"] == out_dir
    with pymupdf.open(out_dir / "gs.pdf") as doc:
        assert doc.page_count == 2
