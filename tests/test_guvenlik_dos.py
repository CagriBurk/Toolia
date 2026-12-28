"""Güvenlik adım 7: sıkıştırma bombası (GUVENLIK_PLANI.md).

Kanıt: 398 KB'lık bir docx'in belgeye bağlı olmayan bir parçası (`word/header9.xml`, 400 MB boşluk)
font denetiminde Toolia'nın kendi sürecinde belleğe açıldı (+401 MB); LibreOffice dönüşümü
sorunsuz bittiği için patlama dönüşümden SONRA oluyordu. Aynısı xlsx sayfa sayımında. Oran ~1000:1
olduğundan birkaç MB'lık dosya bilgisayarı kilitlerdi.

Testler sınırları küçülterek çalışır (gerçek boyutta dosya üretmek yavaş olurdu).
"""

from __future__ import annotations

import io
import sys
import threading
import time
import zipfile

import pytest

from toolia.convert import office

MB = 1024 * 1024


def _zip(path, members: dict[str, bytes], *, big: tuple[str, int] | None = None,
         compression=zipfile.ZIP_DEFLATED):
    with zipfile.ZipFile(path, "w", compression) as z:
        for name, data in members.items():
            z.writestr(name, data)
        if big:
            name, size = big
            with z.open(name, "w", force_zip64=True) as f:
                chunk = b" " * MB
                for _ in range(size // MB):
                    f.write(chunk)
    return path


@pytest.fixture
def small_limits(monkeypatch):
    monkeypatch.setattr(office, "MAX_XML_MEMBER", 1 * MB)
    monkeypatch.setattr(office, "MAX_UNPACKED", 8 * MB)


def test_font_check_skips_oversized_parts(tmp_path, small_limits):
    font = b'<w:rFonts w:ascii="GizliFont"/>'
    ok = _zip(tmp_path / "ok.docx", {"word/document.xml": font})
    assert office.requested_fonts(ok) == {"GizliFont"}
    # Aynı font, sınırı aşan bir parçanın içinde: parça belleğe açılmaz, atlanır
    big = _zip(tmp_path / "buyuk.docx", {"word/document.xml": b"<w:document/>",
                                         "word/header9.xml": font + b" " * (2 * MB)})
    assert office.requested_fonts(big) == set()


def test_sheet_count_and_password_check_are_bounded(tmp_path, small_limits):
    xlsx = _zip(tmp_path / "a.xlsx", {}, big=("xl/workbook.xml", 3 * MB))
    assert office._sheet_count(xlsx) is None
    odt = _zip(tmp_path / "a.odt", {"mimetype": b"application/vnd.oasis.opendocument.text"},
               big=("META-INF/manifest.xml", 2 * MB))
    assert office.is_password_protected(odt) is False


def test_zip_bomb_is_rejected_before_libreoffice(tmp_path, small_limits, monkeypatch):
    bomb = _zip(tmp_path / "bomba.docx", {"word/document.xml": b"<w:document/>"},
                big=("word/header9.xml", 20 * MB))
    assert bomb.stat().st_size < 200 * 1024
    with pytest.raises(office.OfficeConversionError, match="sıkıştırma bombası"):
        office.check_not_zip_bomb(bomb, "bomba.docx")

    def no_libreoffice(*a, **kw):
        raise AssertionError("LibreOffice çalıştırılmamalıydı")

    monkeypatch.setattr(office.proc, "run", no_libreoffice)
    # soffice yolu yalnızca var olan bir dosya olmalı; çağrılmadan önce reddedilir
    with pytest.raises(office.OfficeConversionError, match="sıkıştırma bombası"):
        office.convert_office(bomb, tmp_path / "b.pdf", soffice=sys.executable)
    item = office.OfficeItem(bomb, tmp_path / "b.odt", "bomba.docx")
    results = office.convert_office_format([item], soffice=sys.executable, target=".odt")
    assert isinstance(results[0], office.OfficeConversionError)
    assert "sıkıştırma bombası" in str(results[0])


def test_large_but_honest_files_are_not_rejected(tmp_path, small_limits):
    # Açılmış hâli büyük ama sıkışmamış (resimler gibi): oran 1, bomba değil
    stored = _zip(tmp_path / "resimli.docx", {"word/document.xml": b"<w:document/>"},
                  big=("word/media/video.bin", 10 * MB), compression=zipfile.ZIP_STORED)
    office.check_not_zip_bomb(stored, "resimli.docx")
    # Çok sıkışan ama küçük (olağan XML): sınırın altında
    xml = _zip(tmp_path / "metin.docx", {"word/document.xml": b"<w:t>a</w:t>" * 200_000})
    office.check_not_zip_bomb(xml, "metin.docx")
    # Zip olmayan eski biçim (.doc) ve bozuk dosya: denetim karışmaz
    (tmp_path / "eski.doc").write_bytes(b"\xd0\xcf\x11\xe0" + b"\0" * 100)
    office.check_not_zip_bomb(tmp_path / "eski.doc", "eski.doc")


# --- M-01: API'de bellek ve disk tüketme ---------------------------------------------------------
# Casuslar büyük ayırmayı yapmadan kaydedip durdurur: eski kodla da makine kilitlenmez.


def _client(settings):
    from fastapi.testclient import TestClient

    from toolia.api import app as app_module

    c = TestClient(app_module.create_app(settings, start_background=False))
    assert c.get("/api/session").status_code == 200
    return c


def _upload(c, name: str, data: bytes) -> str:
    r = c.post("/api/files", files=[("files", (name, data))])
    assert r.status_code == 200, r.text
    return r.json()[0]["id"]


def test_m01_thumbnail_height_is_bounded(settings, tmp_path, monkeypatch):
    """1 × 14.400 pt sayfa yalnız genişliğe göre ölçeklenince ~15 GB'lık resim isteniyordu."""
    import pymupdf

    from toolia.api import routes_files

    doc = pymupdf.open()
    doc.new_page(width=1, height=14400)
    data = doc.tobytes()
    asked = []
    real = pymupdf.Page.get_pixmap

    def spy(page, *a, matrix=None, **kw):
        w, h = page.rect.width * matrix.a, page.rect.height * matrix.d
        asked.append((w, h))
        if w * h > 50_000_000:
            raise AssertionError(f"çok büyük küçük resim istendi: {w:.0f} × {h:.0f}")
        return real(page, *a, matrix=matrix, **kw)

    monkeypatch.setattr(pymupdf.Page, "get_pixmap", spy)
    with _client(settings) as c:
        fid = _upload(c, "uzun.pdf", data)
        r = c.get(f"/api/files/{fid}/thumb/0?w=600")
    assert r.status_code == 200
    assert asked and asked[0][1] <= routes_files.THUMB_MAX_HEIGHT + 1


def test_m01_zip_dedupes_and_limits(settings, tmp_path, monkeypatch):
    """Aynı kimlik 1.200 kez verilince ZIP 1,2 TB'a kadar diske yazılıyordu."""
    import io
    import zipfile as zf

    from toolia.api import routes_files

    with _client(settings) as c:
        a = _upload(c, "a.txt", b"a" * 1000)
        b = _upload(c, "b.txt", b"b" * 1000)
        r = c.get(f"/api/zip?ids={','.join([a] * 500)}")
        assert r.status_code == 200
        assert zf.ZipFile(io.BytesIO(r.content)).namelist() == ["a.txt"]
        monkeypatch.setattr(routes_files, "ZIP_MAX_FILES", 1)
        assert c.get(f"/api/zip?ids={a},{b}").status_code == 400
        monkeypatch.setattr(routes_files, "ZIP_MAX_FILES", 1000)
        monkeypatch.setattr(routes_files, "ZIP_MAX_BYTES", 1500)
        r = c.get(f"/api/zip?ids={a},{b}")
        assert r.status_code == 400 and "çok büyük" in r.json()["detail"]


def test_m01_signature_upload_is_bounded_while_reading(settings, monkeypatch):
    """İmza gövdesi önce tamamen diske yazılıp sonra ölçülüyordu; ad NTFS akışına gidebiliyordu."""
    from toolia.api import routes_content

    monkeypatch.setattr(routes_content, "MAX_SIGNATURE_MB", 1)
    prepared = []
    monkeypatch.setattr(routes_content, "prepare_signature",
                        lambda src, out: prepared.append(src.name) or out)
    with _client(settings) as c:
        for bad in ("imza.png:akis", "imza.exe", "imza"):
            r = c.post("/api/signatures", files={"file": (bad, b"x")})
            assert r.status_code == 400, (bad, r.status_code)
        assert prepared == []  # resim çözücüsüne hiç gitmedi, diske yazılmadı
        r = c.post("/api/signatures", files={"file": ("buyuk.png", b"0" * (2 * 1024 * 1024))})
        assert r.status_code == 400 and "çok büyük" in r.json()["detail"], r.text
        assert prepared == []


def test_m01_stretched_image_pixels_are_bounded(tmp_path, monkeypatch):
    """Aşırı oranlı kutuya gerilen resim 80 milyon × 1.000 piksel ayırtıyordu."""
    from PIL import Image

    from tests.fixtures import make_fixtures as fx
    from toolia.core import content

    asked = []
    real = Image.Image.resize

    def spy(img, size, *a, **kw):
        asked.append(size)
        if size[0] * size[1] > content.MAX_STRETCH_PIXELS:
            raise AssertionError(f"çok büyük gerdirme: {size}")
        return real(img, size, *a, **kw)

    monkeypatch.setattr(Image.Image, "resize", spy)
    src = fx.numbered(tmp_path / "n.pdf", 1)
    img = fx.photo_jpeg(tmp_path / "foto.jpg")
    from pydantic import TypeAdapter

    ops = TypeAdapter(list[content.Op]).validate_python([
        {"type": "image", "page": 0, "rect": [-20000, 0, 20000, 0.5], "asset": "foto",
         "keep_aspect": False},
        {"type": "image", "page": 0, "rect": [10, 10, 20, 10.5], "asset": "foto",
         "keep_aspect": False}])
    content.apply_ops(src, tmp_path / "o.pdf", ops, assets={"foto": img})
    assert asked and all(w * h <= content.MAX_STRETCH_PIXELS for w, h in asked)


# --- M-02: çekirdek tüketme sınırları ----------------------------------------------------------

def test_m02_page_ranges_are_bounded():
    from toolia.core import ranges
    from toolia.errors import PageRangeError

    assert ranges.parse_ranges("1-3, 5, 2", 10) == [0, 1, 2, 4, 1]
    assert len(ranges.parse_ranges("tümü", 30_000)) == 30_000  # bütün belge her zaman olur
    with pytest.raises(PageRangeError, match="çok uzun"):
        ranges.parse_ranges(",".join(["*"] * 500), 100)  # 50.000 sayfa
    with pytest.raises(PageRangeError, match="çok uzun"):
        ranges.parse_range_groups(",".join(["1"] * 3000), 10)  # bölmede 3.000 dosya


def test_m02_multi_frame_images_are_bounded(tmp_path, monkeypatch):
    from PIL import Image

    from toolia.core import images
    from toolia.errors import ImageTooLargeError, TooliaError

    tif = tmp_path / "cok.tif"
    frames = [Image.new("L", (10, 10), i * 40) for i in range(5)]
    frames[0].save(tif, save_all=True, append_images=frames[1:])
    monkeypatch.setattr(images, "MAX_FRAMES", 3)
    with pytest.raises(TooliaError, match="kareli"):
        list(images._frames(tif))
    # Pillow bomba denetimini yalnız ilk karede yapar: ikinci kare dev olabilir
    monkeypatch.setattr(images, "MAX_FRAMES", 1000)
    dev = tmp_path / "dev.tif"
    Image.new("L", (10, 10)).save(dev, save_all=True, append_images=[Image.new("L", (100, 100))])
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    with pytest.raises(ImageTooLargeError):
        list(images._frames(dev))


def test_m02_office_zip_bomb_needs_only_one_condition(tmp_path, monkeypatch):
    """Önceden "çok büyük VE çok sıkıştırılmış" ikisi birden aranıyordu; başlıkta açık boyutu 0
    yazan üye de sayılmıyordu."""
    monkeypatch.setattr(office, "RATIO_FLOOR", 2 * MB)
    monkeypatch.setattr(office, "MAX_UNPACKED", 64 * MB)
    ratio = _zip(tmp_path / "oran.docx", {}, big=("word/document.xml", 4 * MB))
    with pytest.raises(office.OfficeConversionError, match="bombası"):
        office.check_not_zip_bomb(ratio, "oran.docx")  # 4 MB < sınır ama oran ~1000
    small = _zip(tmp_path / "normal.docx", {"word/document.xml": b"<w:document/>" * 100})
    office.check_not_zip_bomb(small, "normal.docx")
    # Merkezi dizindeki açık boyutu 0'a çeken sahte üye
    liar = _zip(tmp_path / "yalan.docx", {"word/document.xml": bytes(range(256)) * 400})
    data = bytearray(liar.read_bytes())
    cd = data.rfind(b"PK" + bytes([1, 2]))
    data[cd + 24:cd + 28] = bytes(4)  # uncompressed size
    liar.write_bytes(bytes(data))
    with pytest.raises(office.OfficeConversionError, match="bombası"):
        office.check_not_zip_bomb(liar, "yalan.docx")


# --- M-02 (kalan): OCR, PDF → Word, iş kuyruğu, istek şemaları ---------------------------------

class _FakeOcr:
    """OCR alt süreci yerine: stderr verilen satırlardan okunur, süreç hemen çıkar. `delay` her
    satırdan önce beklenir (uzun süren OCR taklidi)."""

    def __init__(self, data: bytes, delay: float = 0.0) -> None:
        self._buf = io.BytesIO(data)
        self._delay = delay
        self.stderr = self

    def readline(self, size: int = -1) -> bytes:
        if self._delay:
            time.sleep(self._delay)
        return self._buf.readline(size)

    def __iter__(self):
        return iter(self.readline, b"")

    def wait(self, timeout=None) -> int:
        return 0


def test_m02_ocr_log_is_bounded():
    """OCR'ın stderr'indeki her satır sınırsız bir listede tutuluyordu; tek satır da sınırsızdı."""
    from toolia.core import ocr

    data = b"".join(b"uyari %d\n" % i for i in range(5000)) + b"x" * (300 * 1024) + b"\nson\n"
    code, error, log, _ = ocr._follow(_FakeOcr(data), 1, lambda f, m: None, lambda: False)
    assert code == 0 and error is None
    assert len(log) <= 200, len(log)
    assert max(len(line) for line in log) <= 1000
    assert log[-1] == "son"


def test_m02_ocr_bad_progress_line_is_ignored():
    """Bozuk ilerleme satırı (`json.JSONDecodeError`, eksik alan) işi anlaşılmaz bir hatayla
    düşürüyordu."""
    from toolia.core import ocr

    p = ocr.PREFIX.encode()
    bad = [b"{bozuk", b"[1, 2]", b'{"step": "OCR", "total": "x", "done": 1}',
           b'{"step": "OCR", "total": 4}', b'{"step": "OCR", "total": 4, "done": NaN}',
           b'{"step": "OCR", "total": 4, "done": 2}']
    data = b"".join(p + line + b"\n" for line in bad)
    seen: list[str] = []
    code, error, _, _ = ocr._follow(_FakeOcr(data), 4, lambda f, m: seen.append(m), lambda: False)
    assert code == 0 and error is None
    assert "Metin tanınıyor: 2/4 sayfa" in seen


def test_m02_ocr_deadline_has_upper_bound(monkeypatch):
    """Süre sınırı sayfa sayısıyla sınırsız büyüyordu (1 milyon sayfa: ~2 yıl)."""
    from toolia.core import ocr

    monkeypatch.setattr(ocr, "MAX_TIMEOUT_S", 0.3, raising=False)
    child = _FakeOcr(b"satir\n" * 150, delay=0.02)  # ~3 sn sürer
    t0 = time.monotonic()
    with pytest.raises(ocr.OcrError, match="zaman aşımı"):
        ocr._follow(child, 1_000_000, lambda f, m: None, lambda: False)
    assert time.monotonic() - t0 < 2.5


def test_m02_pdf_to_word_has_deadline(tmp_path, monkeypatch):
    """pdf2docx kendi sürecimizde sınırsız süre çalışıyordu (genel havuzdaki bir işçiyi tutar)."""
    from tests.fixtures import make_fixtures as fx
    from toolia.convert import to_word
    from toolia.errors import TooliaError

    src = fx.numbered(tmp_path / "n.pdf", 3)
    monkeypatch.setattr(to_word, "BASE_SECONDS", -1, raising=False)
    monkeypatch.setattr(to_word, "PAGE_SECONDS", 0, raising=False)
    with pytest.raises(TooliaError, match="uzun sürdü"):
        to_word.pdf_to_word(src, tmp_path / "o.docx")
    assert not (tmp_path / "o.docx").exists()


def test_m02_pending_jobs_are_bounded(settings, tmp_path, monkeypatch):
    """Sıraya sınırsız iş girebiliyordu: her biri bellekte ve diskte kayıt, dosyaları tutuyor."""
    from tests.fixtures import make_fixtures as fx
    from toolia.jobs import manager, workers

    gate = threading.Event()

    def blocked_ocr(store, settings, req, report, tmp, job_id):
        gate.wait(30)
        return workers.WorkResult([])

    monkeypatch.setattr(workers, "ocr", blocked_ocr)
    monkeypatch.setattr(manager, "MAX_PENDING_JOBS", 3, raising=False)
    pdf = fx.numbered(tmp_path / "a.pdf", 1).read_bytes()
    with _client(settings) as c:
        fid = _upload(c, "a.pdf", pdf)
        try:
            rs = [c.post("/api/jobs", json={"type": "ocr", "file": fid}) for _ in range(5)]
            assert [r.status_code for r in rs] == [200, 200, 200, 400, 400], rs[-1].text
            assert "Sırada" in rs[-1].json()["detail"]
            # İptal edilen iş yer açar.
            c.post(f"/api/jobs/{rs[2].json()['id']}/cancel")
            assert c.post("/api/jobs", json={"type": "ocr", "file": fid}).status_code == 200
        finally:
            gate.set()


def test_m02_upload_file_count_is_bounded(settings):
    """Tek yüklemedeki dosya sayısı: Starlette'in `max_files` (1.000) sınırı. Sürüm yükseltmesi
    bu varsayılanı kaldırırsa yakalansın diye kilit testi."""
    with _client(settings) as c:
        r = c.post("/api/files", files=[("files", (f"{i}.txt", b"x")) for i in range(1001)])
        assert r.status_code == 400, r.status_code
        assert c.get("/api/files").json() == []


def test_m02_job_request_names_and_langs_are_bounded():
    """`name` ve `langs` sınırsızdı: 60 MB'lık ad iş kaydına yazılıp her güncellemede diske
    yeniden yazılıyordu; `langs` 1 milyon öğeyle Tesseract'a gidiyordu."""
    from pydantic import TypeAdapter, ValidationError

    from toolia.jobs import models

    adapter = TypeAdapter(models.JobRequest)
    fid = "0" * 32
    long = "a" * 100_000
    bad = [
        {"type": "compose", "items": [{"blank": True}], "name": long},
        {"type": "merge", "files": [fid, fid], "name": long},
        {"type": "images_to_pdf", "files": [fid], "name": long},
        {"type": "md_to_pdf", "text": "x", "name": long},
        {"type": "office_to_pdf", "files": [fid], "name": long},
        {"type": "apply", "file": fid, "ops": [{"type": "watermark", "text": "x"}], "name": long},
        {"type": "tex_to_pdf", "files": [fid], "name": long},
        {"type": "ocr", "file": fid, "langs": ["tur"] * 1000},
    ]
    for payload in bad:
        with pytest.raises(ValidationError):
            adapter.validate_python(payload)
    adapter.validate_python({"type": "merge", "files": [fid, fid], "name": "ç" * 300})
    adapter.validate_python({"type": "md_to_pdf", "text": "x", "name": "B" * 500 + ".md"})
    adapter.validate_python({"type": "ocr", "file": fid, "langs": ["tur", "eng"]})


def test_m02_content_angles_must_be_finite():
    """Açılarda NaN / sonsuz kabul ediliyordu: `math.cos(inf)` ve `Image.rotate(nan)` işi
    anlaşılmaz bir hatayla düşürüyor, NaN matrisi PDF'e yazılabiliyordu."""
    from pydantic import TypeAdapter, ValidationError

    from toolia.core import content

    adapter = TypeAdapter(content.Op)
    box = {"page": 0, "rect": [0, 0, 10, 10]}
    for value in (float("nan"), float("inf"), "-inf"):
        for op in ({**box, "type": "text", "text": "x", "rotation": value},
                   {**box, "type": "image", "asset": "ab", "rotation": value},
                   {**box, "type": "rect", "rotation": value},
                   {"type": "watermark", "text": "x", "angle": value}):
            with pytest.raises(ValidationError):
                adapter.validate_python(op)
    adapter.validate_python({**box, "type": "text", "text": "x", "rotation": 725.5})


# --- D-01 -------------------------------------------------------------------------------------

def test_d01_update_link_only_to_our_releases(monkeypatch):
    import io
    import json as _json

    from toolia import update

    def fake(answer):
        class R(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        monkeypatch.setattr(update.urllib.request, "urlopen",
                            lambda *a, **k: R(_json.dumps(answer).encode()))

    fake({"tag_name": "v99.0.0", "html_url": "https://kotu.example/toolia.exe"})
    assert update.check("0.15.0")["url"] == update.RELEASES_PAGE
    good = update.RELEASES_PAGE + "/tag/v99.0.0"
    fake({"tag_name": "v99.0.0", "html_url": good})
    assert update.check("0.15.0")["url"] == good


def test_d01_settings_file_survives_control_characters(tmp_path):
    import tomllib

    from toolia import settings

    text = settings.dump_toml({"vault_path": "a" + chr(0x7F) + "b" + chr(1)})
    assert tomllib.loads(text)["vault_path"] == "a" + chr(0x7F) + "b" + chr(1)


def test_d01_lock_with_bool_port_is_ignored(tmp_path, monkeypatch):
    from toolia import desktop
    from toolia.settings import Settings

    s = Settings(data_dir=tmp_path)
    for bad in (True, 0, 70000, "8790"):
        monkeypatch.setattr(desktop, "read_lock", lambda _s, b=bad: {"pid": 1, "port": b})
        assert desktop.running_url(s) is None


def _dense_page(path, rows: int, cols: int, *, lines: bool):
    """`rows` × `cols` hücreli tek sayfa; çizgisizde yalnız hizalı sayılar."""
    import pymupdf

    with pymupdf.open() as doc:
        page = doc.new_page()
        w, h = 550 / cols, 780 / rows
        if lines:
            shape = page.new_shape()
            for i in range(rows + 1):
                shape.draw_line((20, 20 + i * h), (570, 20 + i * h))
            for j in range(cols + 1):
                shape.draw_line((20 + j * w, 20), (20 + j * w, 800))
            shape.finish(width=0.2)
            shape.commit()
        writer = pymupdf.TextWriter(page.rect)
        for i in range(rows):
            for j in range(cols):
                writer.append((21 + j * w, 20 + (i + 0.7) * h), str(i * cols + j), fontsize=4)
        writer.write_text(page)
        doc.save(path)
    return path


@pytest.mark.parametrize("lines", [True, False], ids=["cizgili", "hizali"])
def test_k5_pdf_to_excel_skips_too_dense_page(tmp_path, monkeypatch, lines):
    """PDF → Markdown'daki ızgara sınırı Excel'de yoktu: `find_tables` tek sayfada dakikalarca
    sürebilir ve içi kesilemez. Öteki sayfaların tabloları yine çıkar, atlanan sayfa söylenir."""
    import pymupdf

    from tests.fixtures import make_fixtures as fx
    from toolia.convert import to_excel

    dense = _dense_page(tmp_path / "yogun.pdf", 12, 10, lines=lines)
    small = fx.table_pdf(tmp_path / "kucuk.pdf", [[["Ad", "Tutar"], ["Elma", "3"]]])
    src = tmp_path / "ikisi.pdf"
    with pymupdf.open(dense) as doc, pymupdf.open(small) as other:
        doc.insert_pdf(other)
        doc.save(src)
    searched: list[int] = []
    real = pymupdf.Page.find_tables

    def spy(page, *args, **kwargs):
        searched.append(page.number)
        return real(page, *args, **kwargs)

    monkeypatch.setattr(pymupdf.Page, "find_tables", spy)
    monkeypatch.setattr(to_excel, "MAX_TABLE_CELLS", 50, raising=False)
    r = to_excel.pdf_to_excel(src, tmp_path / "o.xlsx")
    assert 1 in searched and (0 not in searched if lines else searched.count(0) <= 1)
    assert r.table_count == 1
    assert any("Sayfa 1" in w for w in r.warnings), r.warnings


def test_k5_pdf_to_excel_only_dense_page_says_why(tmp_path, monkeypatch):
    from toolia.convert import to_excel
    from toolia.errors import TooliaError

    src = _dense_page(tmp_path / "yogun.pdf", 12, 10, lines=True)
    monkeypatch.setattr(to_excel, "MAX_TABLE_CELLS", 50, raising=False)
    with pytest.raises(TooliaError, match="çok yoğun"):
        to_excel.pdf_to_excel(src, tmp_path / "o.xlsx")
    assert not (tmp_path / "o.xlsx").exists()


def test_m02_pdf_to_excel_has_deadline(tmp_path, monkeypatch):
    from tests.fixtures import make_fixtures as fx
    from toolia.convert import to_excel
    from toolia.errors import TooliaError

    src = fx.table_pdf(tmp_path / "t.pdf", [[["a", "b"], ["1", "2"]]] * 2)
    monkeypatch.setattr(to_excel, "BASE_SECONDS", -1, raising=False)
    monkeypatch.setattr(to_excel, "PAGE_SECONDS", 0, raising=False)
    with pytest.raises(TooliaError, match="uzun sürdü"):
        to_excel.pdf_to_excel(src, tmp_path / "o.xlsx")
    assert not (tmp_path / "o.xlsx").exists()


def test_pdf_to_excel_keeps_real_dense_table(tmp_path):
    """Sınır gerçek tabloyu elemesin: 80 × 30 hücre bir sayfada (yoğun döküm) tam çıkar."""
    from openpyxl import load_workbook

    from toolia.convert import to_excel

    src = _dense_page(tmp_path / "dokum.pdf", 80, 30, lines=True)
    r = to_excel.pdf_to_excel(src, tmp_path / "o.xlsx")
    ws = load_workbook(r.output).active
    assert (ws.max_row, ws.max_column) == (80, 30) and not r.warnings
    assert ws.cell(row=80, column=30).value == 2399
