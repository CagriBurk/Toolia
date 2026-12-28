"""Gereksiz işin geri gelmemesi. Süre ölçülmez (CI'da oynak): boşa yapılan çağrı sayılır."""

from __future__ import annotations

import subprocess
import sys
import zipfile
from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from tests.fixtures import make_fixtures as fx
from toolia.convert import office, to_markdown, to_word
from toolia.core import content, fonts, images, layout, pages


@pytest.fixture
def page_loads(monkeypatch):
    calls = []
    real = pymupdf.Document.load_page

    def spy(self, *args, **kwargs):
        calls.append(args)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(pymupdf.Document, "load_page", spy)
    return calls


def _with_field(path: Path, n: int) -> Path:
    fx.numbered(path, n)
    with pymupdf.open(path) as doc:
        for i, page in enumerate(doc):
            w = pymupdf.Widget()
            w.field_name, w.field_value = f"alan{i}", f"değer {i}"
            w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            w.rect = pymupdf.Rect(50, 300, 250, 330)
            page.add_widget(w)
        doc.saveIncr()
    return path


def test_reordering_does_not_reopen_every_page_for_each_page(tmp_path: Path, page_loads):
    """`insert_pdf(widgets=1)` her çağrıda kaynağın bütün sayfalarını açar: 1000 sayfayı ters
    sıralamak 17 sn sürüyordu (formsuz belgede 0,25)."""
    src = fx.numbered(tmp_path / "n.pdf", 40)
    page_loads.clear()
    pages.compose([src], [pages.PageRef(0, p) for p in reversed(range(40))], tmp_path / "o.pdf")
    assert fx.labels(tmp_path / "o.pdf") == list(reversed(fx.labels(src)))
    assert len(page_loads) < 40 * 6


def test_nup_does_not_reopen_every_page_for_each_page(tmp_path: Path, page_loads):
    src = fx.numbered(tmp_path / "n.pdf", 40)
    with pymupdf.open(src) as doc:  # yalnız kırpılmış + döndürülmüş sayfa kopyalanarak çizilir
        for page in doc:
            page.set_cropbox(pymupdf.Rect(20, 20, 500, 700))
            page.set_rotation(90)
        doc.saveIncr()
    page_loads.clear()
    layout.nup_pdf(src, tmp_path / "o.pdf", per_sheet=2)
    assert len(page_loads) < 40 * 10


def test_reordering_keeps_form_fields(tmp_path: Path):
    src = _with_field(tmp_path / "f.pdf", 3)
    pages.compose([src], [pages.PageRef(0, p) for p in (2, 0, 1)], tmp_path / "o.pdf")
    with pymupdf.open(tmp_path / "o.pdf") as doc:
        assert doc.is_form_pdf
        assert [[(w.field_name, w.field_value) for w in p.widgets()] for p in doc] == [
            [("alan2", "değer 2")], [("alan0", "değer 0")], [("alan1", "değer 1")]]


def test_markdown_skips_table_search_on_pages_without_drawings(tmp_path: Path, monkeypatch):
    """Çizgisiz sayfada çizgili tablo olamaz; `find_tables` yine de her harf için nesne kurup
    sürenin %96'sını alıyordu (200 sayfa 7 sn → 0,4)."""
    searched = []
    real = pymupdf.Page.find_tables

    def spy(page, *args, **kwargs):
        searched.append(page.number)
        return real(page, *args, **kwargs)

    monkeypatch.setattr(pymupdf.Page, "find_tables", spy)
    to_markdown.pdf_to_markdown(fx.text_full_font(tmp_path / "m.pdf", pages=2), tmp_path / "m.md")
    assert searched == []
    table = fx.table_pdf(tmp_path / "t.pdf", [[["Ad", "Tutar"], ["Elma", "3"]]])
    to_markdown.pdf_to_markdown(table, tmp_path / "t.md")
    assert searched == [0] and "| Elma | 3 |" in (tmp_path / "t.md").read_text(encoding="utf-8")


def test_libreoffice_does_not_probe_opencl(tmp_path: Path):
    """Taze profilde her açılışta OpenCL aygıtı aranıyordu: belge başına ~3 sn."""
    xcu = office.harden_profile(tmp_path).read_text(encoding="utf-8")
    assert 'oor:name="UseOpenCL" oor:op="fuse" oor:type="xs:boolean"><value>false<' in xcu


def test_subset_font_drops_layout_tables(tmp_path: Path):
    """PyMuPDF yazarken GSUB/GPOS'u kullanmaz; işlemek sürenin çoğuydu."""
    from fontTools.ttLib import TTFont

    data = fonts.subset_font(fonts.font_path("noto-sans"), "Sayfa 12 ğüşıöçİ")
    font = TTFont(BytesIO(data))
    assert not {"GSUB", "GPOS", "GDEF"} & set(font.keys())
    assert set(map(ord, "Sayfa12ğüşıöçİ ")) <= set(font.getBestCmap())


def test_missing_chars_opens_font_once(tmp_path: Path, monkeypatch):
    opened = []
    real = pymupdf.Font

    def spy(*args, **kwargs):
        opened.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(pymupdf, "Font", spy)
    src = fx.numbered(tmp_path / "n.pdf", 1)
    ops = [content.TextOp(type="text", page=0, rect=[50, 100 + i * 20, 400, 120 + i * 20],
                          text=f"satır {i} \u4e2d") for i in range(10)]
    content.apply_ops(src, tmp_path / "o.pdf", ops)
    assert len([k for k in opened if "fontfile" in k]) == 1


def _word_parts(path: Path) -> dict[str, bytes]:
    """Belgenin içeriği (oluşturma zamanını taşıyan `core.xml` hariç)."""
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist() if n != "docProps/core.xml"}


def _complex_pdf(path: Path) -> Path:
    """Çizgili tablo, birleşik hücre, iki sütun, döndürülmüş yazı ve resim: yamaların dokunduğu
    bütün yollar."""
    grid = [[f"{r}.{c} değer" for c in range(5)] for r in range(12)]
    fx.table_pdf(path, [grid, grid[:4]])
    with pymupdf.open(path) as doc:
        page = doc.new_page()
        for x in (50, 200, 350, 500):
            page.draw_line((x, 80), (x, 200) if x != 200 else (x, 140))
        for y in (80, 140, 200):
            page.draw_line((50, y), (500, y))
        for x, y, text in ((60, 110, "A1"), (210, 110, "B1"), (360, 110, "C1"),
                           (60, 170, "birleşik"), (360, 170, "C2")):
            page.insert_text((x, y), text, fontsize=10)
        for i in range(12):
            page.insert_text((50, 260 + i * 14), f"Sol sütun satır {i} metin metin", fontsize=9)
            page.insert_text((320, 260 + i * 14), f"Sağ sütun satır {i} metin metin", fontsize=9)
        page.insert_text((560, 600), "dikey yazı", rotate=90, fontsize=11)
        fx.scanned(path.with_suffix(".tara.pdf"))
        with pymupdf.open(path.with_suffix(".tara.pdf")) as scan:
            doc.insert_pdf(scan)
        doc.saveIncr()
    return path


def test_pdf_to_word_output_is_same_as_unpatched_library(tmp_path: Path):
    src = _complex_pdf(tmp_path / "k.pdf")
    code = ("import sys; from pathlib import Path\n"
            "from toolia.convert import _pdf2docx_fast, to_word\n"
            "_pdf2docx_fast.apply = lambda: None\n"
            "to_word.pdf_to_word(Path(sys.argv[1]), Path(sys.argv[2]))\n")
    subprocess.run([sys.executable, "-c", code, str(src), str(tmp_path / "eski.docx")],
                   check=True, timeout=120)
    to_word.pdf_to_word(src, tmp_path / "yeni.docx")
    old, new = _word_parts(tmp_path / "eski.docx"), _word_parts(tmp_path / "yeni.docx")
    assert b"w:vMerge" in old["word/document.xml"] or b"w:gridSpan" in old["word/document.xml"]
    assert old == new


def test_pdf_to_word_does_not_rebuild_table_for_each_cell(tmp_path: Path, monkeypatch):
    from docx.oxml.table import CT_Tbl

    calls = []
    real = CT_Tbl.iter_tcs
    monkeypatch.setattr(CT_Tbl, "iter_tcs", lambda self: calls.append(1) or real(self))
    grid = [[f"{r}.{c}" for c in range(6)] for r in range(20)]
    to_word.pdf_to_word(fx.table_pdf(tmp_path / "t.pdf", [grid]), tmp_path / "o.docx")
    assert 0 < len(calls) < 20


@pytest.fixture
def mupdf_saves(monkeypatch):
    calls = []
    real = pymupdf.Pixmap.save

    def spy(self, *args, **kwargs):
        calls.append(args)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(pymupdf.Pixmap, "save", spy)
    return calls


@pytest.mark.parametrize("fmt", ["png", "jpg"])
def test_page_images_are_encoded_by_pillow(tmp_path: Path, mupdf_saves, fmt: str):
    """MuPDF'in PNG/JPEG kodlaması çizimden 3–15 kat uzun sürüyor ve GIL'i bırakmıyordu.
    Pikseller aynı kalır, çözünürlük bilgisi dosyada durur."""
    src = fx.scanned_turkish(tmp_path / "s.pdf", pages=1, dpi=150)
    out = images.pdf_to_images(src, tmp_path / "r", dpi=100, fmt=fmt)
    assert mupdf_saves == []
    with pymupdf.open(src) as doc:
        pix = doc[0].get_pixmap(dpi=100, alpha=False)
        expected = Image.open(BytesIO(pix.tobytes(fmt, jpg_quality=90))).tobytes()
    with Image.open(out[0]) as img:
        assert img.tobytes() == expected
        assert [round(v) for v in img.info["dpi"]] == [100, 100]


def test_huge_page_image_is_not_copied_to_pillow(tmp_path: Path, mupdf_saves, monkeypatch):
    """Pillow kopyası piksel başına 4 bayt ekler: sınırın üstünde MuPDF yazar (K5)."""
    monkeypatch.setattr(images, "MAX_PILLOW_PIXELS", 1000, raising=False)
    images.pdf_to_images(fx.numbered(tmp_path / "n.pdf", 1), tmp_path / "r", dpi=72)
    assert len(mupdf_saves) == 1


def test_embedded_images_are_not_compressed_twice(tmp_path: Path, monkeypatch):
    """PDF'e gömülen PNG'yi MuPDF açıp kendisi sıkıştırır: `optimize` boşa giden süreydi."""
    saved = []
    real = Image.Image.save

    def spy(self, fp, format=None, **kwargs):
        saved.append(kwargs)
        return real(self, fp, format, **kwargs)

    png = fx.transparent_png(tmp_path / "t.png")
    src = fx.numbered(tmp_path / "n.pdf", 1)
    monkeypatch.setattr(Image.Image, "save", spy)
    images.images_to_pdf([png], tmp_path / "o.pdf")
    content.apply_ops(src, tmp_path / "o2.pdf", [content.ImageOp(
        type="image", page=0, rect=[50, 50, 150, 150], asset="r", opacity=0.5)],
        assets={"r": png})
    assert len(saved) == 2 and not any(k.get("optimize") for k in saved)
