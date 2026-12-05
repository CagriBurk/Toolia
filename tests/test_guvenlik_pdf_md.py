"""PDF → Markdown güvenliği: görsel bombası, sınırlar, süre ve Markdown/HTML enjeksiyonu.

Girdi PDF'i saldırgan denetiminde (eşleşmiş telefondan da gelebilir). Testler zararsızdır:
"bomba" görseller sözlüğünde büyük boyut yazan ama birkaç yüz KB açılan küçük akışlardır ve
sınırlar küçültülerek denenir. Görselin çözülüp çözülmediği `pymupdf.Pixmap(doc, xref)` ve
`Document.extract_image` çağrıları izlenerek anlaşılır.
"""

from __future__ import annotations

import zipfile
import zlib

import pymupdf
import pytest

from tests.fixtures import make_fixtures as fx
from toolia.convert import to_markdown
from toolia.convert.to_markdown import pdf_to_markdown
from toolia.core import images
from toolia.errors import TooliaError

# --- yardımcılar -------------------------------------------------------------------------------


def _fake_image(doc, page, rect, w: int, h: int, *, seed: int = 0, smask: int = 0) -> int:
    """Sözlüğünde w×h yazan, sıfırlarla dolu Flate akışlı gri görsel (açılınca w*h bayt)."""
    pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 40, 40), 0)
    pix.clear_with(seed % 256)  # aynı akış tekilleştirilmesin
    xref = page.insert_image(rect, stream=pix.tobytes("png"))
    data = zlib.compress(bytes(w * h), 9)
    doc.update_stream(xref, data, compress=False)
    extra = f"/SMask {smask} 0 R" if smask else ""
    doc.update_object(
        xref,
        f"<</Type/XObject/Subtype/Image/Width {w}/Height {h}/ColorSpace/DeviceGray"
        f"/BitsPerComponent 8/Filter/FlateDecode{extra}/Length {len(data)}>>",
    )
    return xref


def _fake_mask(doc, w: int, h: int) -> int:
    data = zlib.compress(bytes(w * h), 9)
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.update_stream(xref, data, new=True, compress=False)
    doc.update_object(
        xref,
        f"<</Type/XObject/Subtype/Image/Width {w}/Height {h}/ColorSpace/DeviceGray"
        f"/BitsPerComponent 8/Filter/FlateDecode/Length {len(data)}>>",
    )
    return xref


@pytest.fixture
def decode_spy(monkeypatch):
    """`Pixmap(doc, xref)` ve `extract_image(xref)` ile çözülen xref'leri kaydeder."""
    decoded: list[int] = []
    real_pixmap = pymupdf.Pixmap
    real_extract = pymupdf.Document.extract_image

    class SpyPixmap(real_pixmap):
        def __init__(self, *args):
            if len(args) == 2 and isinstance(args[0], pymupdf.Document):
                decoded.append(int(args[1]))
            super().__init__(*args)

    def spy_extract(self, xref):
        decoded.append(int(xref))
        return real_extract(self, xref)

    monkeypatch.setattr(pymupdf, "Pixmap", SpyPixmap)
    monkeypatch.setattr(pymupdf.Document, "extract_image", spy_extract)
    return decoded


def _md(res) -> str:
    if res.is_zip:
        with zipfile.ZipFile(res.output) as zf:
            name = next(n for n in zf.namelist() if n.endswith(".md"))
            return zf.read(name).decode("utf-8")
    return res.output.read_text(encoding="utf-8")


def _html(md: str, tmp_path) -> str:
    """Toolia'nın kendi Markdown ekranındaki ayrıştırıcıyla (html=True, Obsidian, formül)."""
    from toolia.convert.markdown.parser import parse_markdown

    return parse_markdown(md, base_dir=tmp_path, confine=True).body_html


# --- 1. görsel bombası -------------------------------------------------------------------------


def test_md_oversized_image_is_never_decoded(tmp_path, monkeypatch, decode_spy):
    """Sözlüğünde dev boyut yazan görsel ne hash için ne de PNG için çözülmez; uyarıyla atlanır."""
    monkeypatch.setattr(to_markdown, "MAX_IMAGE_PIXELS", 100 * 100, raising=False)
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Bomba sayfasi", fontsize=11)
    ok = _fake_image(doc, page, pymupdf.Rect(72, 100, 140, 168), 60, 60, seed=1)
    bomb = _fake_image(doc, page, pymupdf.Rect(200, 100, 260, 160), 300, 300, seed=2)
    doc.save(tmp_path / "b.pdf")

    res = pdf_to_markdown(tmp_path / "b.pdf", tmp_path / "b.md")
    assert bomb not in decode_spy
    assert ok in decode_spy and res.image_count == 1
    assert any("çok büyük" in w for w in res.warnings)


def test_md_oversized_smask_is_never_decoded(tmp_path, monkeypatch, decode_spy):
    monkeypatch.setattr(to_markdown, "MAX_IMAGE_PIXELS", 100 * 100, raising=False)
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Maske", fontsize=11)
    mask = _fake_mask(doc, 300, 300)
    _fake_image(doc, page, pymupdf.Rect(72, 100, 140, 168), 60, 60, seed=3, smask=mask)
    doc.save(tmp_path / "m.pdf")

    res = pdf_to_markdown(tmp_path / "m.pdf", tmp_path / "m.md")
    assert mask not in decode_spy
    assert any("çok büyük" in w for w in res.warnings)


def test_md_text_extraction_never_renders_images(tmp_path, monkeypatch):
    """`get_text("dict")` öntanımlı bayraklarla sayfadaki her görseli çözüp PNG yapıyordu
    (resim çıkarma kapalıyken bile)."""
    flags_seen: list[int] = []
    real_textpage = pymupdf.Page.get_textpage

    def spy_textpage(self, clip=None, flags=0, matrix=None):
        flags_seen.append(flags)
        return real_textpage(self, clip=clip, flags=flags, matrix=matrix)

    monkeypatch.setattr(pymupdf.Page, "get_textpage", spy_textpage)
    pdf = fx.table_pdf(tmp_path / "t.pdf", [[["A", "B"], ["1", "2"]]], prose="Metin.")
    pdf_to_markdown(pdf, tmp_path / "t.md", extract_images=False)
    assert flags_seen
    assert all(not f & pymupdf.TEXT_PRESERVE_IMAGES for f in flags_seen)


def test_images_extract_does_not_decode_oversized_base_or_smask(tmp_path, monkeypatch,
                                                                decode_spy):
    """`core.images.extract_images`: taban boyutu `extract_image` (Flate'i çözer) çağrıldıktan
    sonra denetleniyordu, saydamlık maskesi hiç denetlenmiyordu."""
    monkeypatch.setattr(images, "MAX_RENDER_PIXELS", 100 * 100)
    doc = pymupdf.open()
    page = doc.new_page()
    mask = _fake_mask(doc, 300, 300)
    masked = _fake_image(doc, page, pymupdf.Rect(72, 100, 140, 168), 60, 60, seed=4, smask=mask)
    bomb = _fake_image(doc, page, pymupdf.Rect(200, 100, 260, 160), 300, 300, seed=5)
    doc.save(tmp_path / "e.pdf")

    outs = images.extract_images(tmp_path / "e.pdf", tmp_path / "ex")
    assert mask not in decode_spy
    assert bomb not in decode_spy
    assert masked in decode_spy and len(outs) == 1


# --- 2. görsel adedi ve toplam bayt ------------------------------------------------------------


def _many_images_pdf(path, n: int):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 60), "Cok gorsel", fontsize=11)
    for i in range(n):
        _fake_image(doc, page, pymupdf.Rect(72 + i * 70, 100, 132 + i * 70, 160), 40 + i, 40,
                    seed=10 + i)
    doc.save(path)
    return path


def test_md_image_count_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(to_markdown, "MAX_IMAGES", 2, raising=False)
    res = pdf_to_markdown(_many_images_pdf(tmp_path / "c.pdf", 4), tmp_path / "c.md")
    assert res.image_count == 2
    with zipfile.ZipFile(res.output) as zf:
        assert len([n for n in zf.namelist() if n.startswith("gorseller/")]) == 2
    assert any("sınır" in w for w in res.warnings)


def test_md_image_bytes_are_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(to_markdown, "MAX_IMAGE_BYTES", 1, raising=False)
    res = pdf_to_markdown(_many_images_pdf(tmp_path / "c.pdf", 3), tmp_path / "c.md")
    assert res.image_count == 0 and not res.is_zip
    assert any("sınır" in w for w in res.warnings)


# --- 3. süre ve tablo maliyeti -----------------------------------------------------------------


def test_md_has_deadline(tmp_path, monkeypatch):
    src = fx.numbered(tmp_path / "n.pdf", 3)
    monkeypatch.setattr(to_markdown, "BASE_SECONDS", -1, raising=False)
    monkeypatch.setattr(to_markdown, "PAGE_SECONDS", 0, raising=False)
    with pytest.raises(TooliaError, match="uzun sürdü"):
        pdf_to_markdown(src, tmp_path / "o.md")
    assert not (tmp_path / "o.md").exists()


def test_md_skips_table_detection_on_hostile_grid(tmp_path, monkeypatch):
    """Çok hücreli ızgarada `find_tables` dakikalar sürüyordu; sayfa atlanır, metin kalır."""
    monkeypatch.setattr(to_markdown, "MAX_TABLE_CELLS", 4, raising=False)
    called: list[int] = []
    real = pymupdf.Page.find_tables

    def spy(self, *a, **k):
        called.append(self.number)
        return real(self, *a, **k)

    monkeypatch.setattr(pymupdf.Page, "find_tables", spy)
    rows = [["Urun", "Adet", "Tutar"], ["Defter", "3", "120"], ["Kalem", "5", "45"]]
    pdf = fx.table_pdf(tmp_path / "g.pdf", [rows])
    res = pdf_to_markdown(pdf, tmp_path / "g.md")
    assert called == []
    md = _md(res)
    assert "Defter" in md and "| --- |" not in md
    assert any("tablo" in w.lower() for w in res.warnings)


def test_md_table_cells_are_read_in_linear_time(tmp_path):
    """Hücre metni her hücre için tüm kelimeleri tarıyordu (hücre × kelime)."""
    rows = [[f"h{r}c{c}" for c in range(4)] for r in range(12)]
    pdf = fx.table_pdf(tmp_path / "t.pdf", [rows])
    md = _md(pdf_to_markdown(pdf, tmp_path / "t.md"))
    assert "| h0c0 | h0c1 | h0c2 | h0c3 |" in md
    assert "| h11c0 | h11c1 | h11c2 | h11c3 |" in md


# --- 4. metin hacmi ----------------------------------------------------------------------------


def test_md_page_text_volume_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(to_markdown, "MAX_PAGE_CHARS", 50, raising=False)
    src = fx.numbered(tmp_path / "n.pdf", 1)
    doc = pymupdf.open(src)
    doc[0].insert_textbox(pymupdf.Rect(72, 200, 520, 600), "uzun metin " * 40, fontsize=11)
    doc.save(tmp_path / "u.pdf")
    with pytest.raises(TooliaError, match="çok fazla metin"):
        pdf_to_markdown(tmp_path / "u.pdf", tmp_path / "u.md")
    assert not (tmp_path / "u.md").exists()


def test_md_total_text_volume_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(to_markdown, "MAX_TOTAL_CHARS", 30, raising=False)
    src = fx.numbered(tmp_path / "n.pdf", 6)
    with pytest.raises(TooliaError, match="çok fazla metin"):
        pdf_to_markdown(src, tmp_path / "u.md")


# --- 5. Markdown / HTML enjeksiyonu ------------------------------------------------------------


def test_md_pdf_text_cannot_inject_markup(tmp_path):
    lines = [
        "Merhaba <b onclick=x>kalin</b> <img src=/api/files> &amp; son",
        "Gizli ![[Sifreler]] ve [tikla](file://srv/a) ve [[Not]]",
        "Formul $x^2$ ve ==isaret== ve ~~cizik~~ ve %%yorum%% ve #etiket",
        "# Baslik degil",
        "> alinti degil",
        "| a | b |",
        "<!-- pagebreak -->",
    ]
    doc = pymupdf.open()
    page = doc.new_page()
    for i, text in enumerate(lines):
        page.insert_text((72, 80 + i * 40), text, fontsize=11)
    doc.save(tmp_path / "x.pdf")
    md = _md(pdf_to_markdown(tmp_path / "x.pdf", tmp_path / "x.md"))
    html = _html(md, tmp_path)

    for tag in ("<b", "<img", "<a ", "<h1", "<blockquote", "<mark", "<del", "<table",
                "math", "embed", "page-break", "<!--", "tag"):
        assert tag not in html, (tag, html)
    assert "&lt;b onclick=x&gt;" in html
    assert "%%yorum%%" in html.replace("\\", "")
    assert "![[Sifreler]]" in html


def test_md_table_cells_and_headings_are_escaped(tmp_path):
    rows = [["Ad", "Deger"], ["<img src=x>", "$a$"], ["[[gizli]]", "**k**"]]
    pdf = fx.table_pdf(tmp_path / "t.pdf", [rows])
    doc = pymupdf.open(pdf)
    doc[0].insert_text((50, 60), "<script>x</script>", fontsize=22)
    doc.save(tmp_path / "t2.pdf")
    md = _md(pdf_to_markdown(tmp_path / "t2.pdf", tmp_path / "t.md"))
    html = _html(md, tmp_path)
    assert "<img" not in html and "<script" not in html and "math" not in html
    assert "<strong>" not in html and "embed" not in html
    assert "<table>" in html  # tablonun kendisi bozulmadı


# --- 6. iki sütun ------------------------------------------------------------------------------


def test_md_two_columns_are_not_interleaved(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 60), "Iki Sutunlu Makale Basligi Burada Tam Genislikte", fontsize=18)
    left = ("SOL1 birinci paragraf sol sutun metni burada devam ediyor.\n\n"
            "SOL2 ikinci paragraf sol sutun.")
    right = "SAG1 birinci paragraf sag sutun.\n\nSAG2 ikinci paragraf sag sutun."
    page.insert_textbox(pymupdf.Rect(50, 100, 285, 400), left, fontsize=11)
    page.insert_textbox(pymupdf.Rect(310, 100, 545, 400), right, fontsize=11)
    doc.save(tmp_path / "c.pdf")
    md = _md(pdf_to_markdown(tmp_path / "c.pdf", tmp_path / "c.md"))
    order = [md.index(k) for k in ("Iki Sutunlu", "SOL1", "SOL2", "SAG1", "SAG2")]
    assert order == sorted(order), md


# --- 7. sıra sayıları ve konuşma çizgileri -----------------------------------------------------


def test_md_ordinals_and_dashes_mid_sentence_are_not_lists(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_textbox(
        pymupdf.Rect(72, 72, 520, 200),
        "Osmanli Devleti savasa girdi ve\n1914. yilinda seferberlik ilan edildi. Ayni\n"
        "19. yuzyilda baslayan surec ve\n– ara soz – ile devam etti.",
        fontsize=11,
    )
    page.insert_textbox(pymupdf.Rect(72, 260, 520, 320),
                        "19. yuzyil imparatorluk icin zor bir donemdi.", fontsize=11)
    doc.save(tmp_path / "o.pdf")
    md = _md(pdf_to_markdown(tmp_path / "o.pdf", tmp_path / "o.md"))
    html = _html(md, tmp_path)
    assert "<ol" not in html and "<ul" not in html and "<li" not in html, md
    assert "ve 1914. yilinda" in md.replace("\\", "")
    assert "19. yuzyil imparatorluk" in md.replace("\\", "")


# --- 9. 12. 13. 14. ----------------------------------------------------------------------------


def test_md_reused_image_is_referenced_again(tmp_path):
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((72, 72), "Bir", fontsize=11)
    xref = _fake_image(doc, p1, pymupdf.Rect(72, 100, 140, 168), 60, 60, seed=20)
    p2 = doc.new_page()
    p2.insert_text((72, 72), "Iki", fontsize=11)
    p2.insert_image(pymupdf.Rect(72, 100, 140, 168), xref=xref)
    doc.save(tmp_path / "r.pdf")
    res = pdf_to_markdown(tmp_path / "r.pdf", tmp_path / "r.md")
    md = _md(res)
    assert res.image_count == 1
    assert md.count("(gorseller/sayfa-1-1.png)") == 2


def test_md_unreadable_image_is_skipped_not_fatal(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Bozuk gorsel", fontsize=11)
    good = _fake_image(doc, page, pymupdf.Rect(72, 100, 140, 168), 60, 60, seed=30)
    bad = _fake_image(doc, page, pymupdf.Rect(200, 100, 268, 168), 64, 64, seed=31)
    doc.update_stream(bad, b"bu flate degil" * 10, compress=False)
    doc.update_object(
        bad,
        "<</Type/XObject/Subtype/Image/Width 64/Height 64/ColorSpace/DeviceGray"
        "/BitsPerComponent 8/Filter/JPXDecode/Length 140>>",
    )
    doc.save(tmp_path / "k.pdf")
    assert good
    res = pdf_to_markdown(tmp_path / "k.pdf", tmp_path / "k.md")
    assert "Bozuk gorsel" in _md(res)
    assert res.image_count == 1
    assert any("okunamadı" in w for w in res.warnings)


def test_md_code_fence_is_longer_than_any_backtick_run(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    for i, text in enumerate(["a = 1", "````", "b = 2"]):
        page.insert_text((72, 80 + i * 14), text, fontsize=10, fontname="cour")
    page.insert_text((72, 200), "Sonraki paragraf.", fontsize=11)
    doc.save(tmp_path / "f.pdf")
    md = _md(pdf_to_markdown(tmp_path / "f.pdf", tmp_path / "f.md"))
    html = _html(md, tmp_path)
    assert html.count("<pre") == 1, md
    assert "b = 2" in html.split("</pre>")[0]
    assert "Sonraki paragraf." in html.split("</pre>")[1]


def test_md_header_footer_rule_keeps_captions_on_short_documents(tmp_path):
    doc = pymupdf.open()
    for i in range(1, 4):
        p = doc.new_page(width=595, height=842)
        body = f"Sayfa {i} govde metni yeterince uzun olsun diye yazilmis bir paragraftir."
        p.insert_textbox(pymupdf.Rect(72, 200, 520, 300), body, fontsize=11)
        if i < 3:  # 3 sayfanın 2'sinde, alt kenarda gövde boyutunda resim yazısı
            p.insert_text((72, 790), f"Tablo {i}: Gelir dagilimi", fontsize=11)
    doc.save(tmp_path / "h.pdf")
    md = _md(pdf_to_markdown(tmp_path / "h.pdf", tmp_path / "h.md"))
    assert "Tablo 1: Gelir dagilimi" in md and "Tablo 2: Gelir dagilimi" in md
