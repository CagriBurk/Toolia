"""Güvenlik adım 7: sıkıştırma bombası (GUVENLIK_PLANI.md).

Kanıt: 398 KB'lık bir docx'in belgeye bağlı olmayan bir parçası (`word/header9.xml`, 400 MB boşluk)
font denetiminde Toolia'nın kendi sürecinde belleğe açıldı (+401 MB); LibreOffice dönüşümü
sorunsuz bittiği için patlama dönüşümden SONRA oluyordu. Aynısı xlsx sayfa sayımında. Oran ~1000:1
olduğundan birkaç MB'lık dosya bilgisayarı kilitlerdi.

Testler sınırları küçülterek çalışır (gerçek boyutta dosya üretmek yavaş olurdu).
"""

from __future__ import annotations

import sys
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
