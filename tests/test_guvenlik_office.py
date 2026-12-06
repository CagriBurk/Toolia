"""Güvenlik adım 2: LibreOffice dönüşümünde belge dışarı uzanamaz, makro çalıştıramaz
(GUVENLIK_PLANI.md).

Kanıt denemesinde (LibreOffice 26.8) uzak resim, bağlı bölüm, dış ilişkili DOCX resmi ve
WEBSERVICE hiçbir istek üretmedi; makro da çalışmadı. Yine de bu, kurulu sürümün varsayılanlarına
dayanıyordu. Taze profile güvenlik ayarları açıkça yazılır (`office.harden_profile`). Bu testler:
1. ayar dosyasının her çağrıda LibreOffice açılmadan önce yazıldığını,
2. LibreOffice'in dosyayı kabul ettiğini (bozuk olsaydı değerleri atıp kendi dosyasını yazardı),
3. dış kaynaklı belgelerin 127.0.0.1'deki dinleyiciye istek göndermediğini ve yerel bir
   "kanarya" dosyasının içeriğinin PDF'e girmediğini denetler.
"""

from __future__ import annotations

import http.server
import subprocess
import threading
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pymupdf
import pytest

from toolia import engines
from toolia.convert import office
from toolia.settings import Settings

SOFFICE = engines.detect_libreoffice(Settings()).path
needs_lo = pytest.mark.skipif(not SOFFICE, reason="LibreOffice yok")
MARKER = "TOOLIA-KANARYA-7731"
OOR = "{http://openoffice.org/2001/registry}"


def _values(xcu: Path) -> dict[tuple[str, str], str]:
    root = ET.parse(xcu).getroot()
    out = {}
    for item in root.iter("item"):
        for prop in item.iter("prop"):
            value = prop.find("value")
            out[(item.get(f"{OOR}path"), prop.get(f"{OOR}name"))] = (
                value.text if value is not None else None)
    return out


EXPECTED = {(p, n): v for p, n, _t, v in office.HARDENING}


def test_hardening_covers_macros_links_and_recalc():
    keys = {n for _p, n, _t, _v in office.HARDENING}
    assert {"DisableMacrosExecution", "MacroSecurityLevel", "BlockUntrustedRefererLinks",
            "Link", "OOXMLRecalcMode", "ODFRecalcMode"} <= keys
    assert EXPECTED[("/org.openoffice.Office.Common/Security/Scripting",
                     "DisableMacrosExecution")] == "true"


def test_g12_profile_and_environment_point_to_a_dead_proxy(tmp_path, monkeypatch):
    """G-12: LibreOffice'in ağ yalıtımı yalnız bağlantı ayarlarına dayanıyordu; bir filtre açığı
    eski bir sürüm ağa çıkabilirdi. Profilde ve ortamda ölü vekil var (LibreOffice kabul
    ettiği ayarları saklıyor: test_libreoffice_accepts_hardened_profile)."""
    inet = "/org.openoffice.Inet/Settings"
    assert EXPECTED[(inet, "ooInetProxyType")] == "2"
    for proto in ("HTTP", "HTTPS"):
        assert EXPECTED[(inet, f"ooInet{proto}ProxyName")] == "127.0.0.1"
        assert EXPECTED[(inet, f"ooInet{proto}ProxyPort")] == "9"
    seen = {}

    class Done:
        stdout = stderr = b""

    monkeypatch.setenv("HTTPS_PROXY", "http://gercek-vekil:8080")
    monkeypatch.setattr(office.proc, "run", lambda args, **kw: seen.update(kw) or Done())
    office._run_soffice("soffice", [tmp_path / "a.docx"], tmp_path, "pdf", 10)
    env = seen["env"]
    assert env["HTTPS_PROXY"] == env["http_proxy"] == office.DEAD_PROXY and env["NO_PROXY"] == ""


def test_harden_profile_writes_valid_registry(tmp_path):
    xcu = office.harden_profile(tmp_path)
    assert xcu == tmp_path / "user" / "registrymodifications.xcu"
    assert _values(xcu) == EXPECTED


def test_every_soffice_call_gets_hardened_profile(tmp_path, monkeypatch):
    seen = []

    def fake_run(args, **kw):
        env = next(a for a in args if a.startswith("-env:UserInstallation="))
        from urllib.parse import urlparse
        from urllib.request import url2pathname

        profile = Path(url2pathname(urlparse(env.split("=", 1)[1]).path))
        seen.append(_values(profile / "user" / "registrymodifications.xcu"))
        return subprocess.CompletedProcess(args, 0, b"", b"")

    monkeypatch.setattr(office.proc, "run", fake_run)
    office._run_soffice("soffice", [tmp_path / "a.docx"], tmp_path, "pdf", 10)
    assert seen == [EXPECTED]


# --- gerçek LibreOffice ile ---------------------------------------------------------------------

class _Listener:
    def __init__(self) -> None:
        hits = self.hits = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                hits.append(self.path)
                self.send_response(404)
                self.end_headers()

            do_HEAD = do_GET

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def listener():
    lst = _Listener()
    yield lst
    lst.close()


ODT = "application/vnd.oasis.opendocument.text"
ODS = "application/vnd.oasis.opendocument.spreadsheet"


def _odf(path: Path, mime: str, body: str) -> Path:
    content = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
 xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
 xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
 xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
 xmlns:xlink="http://www.w3.org/1999/xlink" office:version="1.3">
<office:body>{body}</office:body></office:document-content>"""
    manifest = f"""<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
 manifest:version="1.3">
 <manifest:file-entry manifest:full-path="/" manifest:media-type="{mime}"/>
 <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
</manifest:manifest>"""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), mime)
        z.writestr("META-INF/manifest.xml", manifest, zipfile.ZIP_DEFLATED)
        z.writestr("content.xml", content, zipfile.ZIP_DEFLATED)
    return path


def _remote_image_odt(path: Path, url: str) -> Path:
    return _odf(path, ODT, f"""<office:text><text:p>
<draw:frame draw:name="r" svg:width="2cm" svg:height="2cm"><draw:image xlink:href="{url}"
 xlink:type="simple" xlink:show="embed" xlink:actuate="onLoad"/></draw:frame></text:p>
</office:text>""")


def _text(pdf: Path) -> str:
    with pymupdf.open(pdf) as doc:
        return "".join(p.get_text() for p in doc)


@needs_lo
def test_libreoffice_accepts_hardened_profile(tmp_path):
    """LibreOffice dosyayı okuyup kabul ederse çıkışta değerlerimizi korur."""
    profile = tmp_path / "profil"
    office.harden_profile(profile)
    src = _odf(tmp_path / "a.odt", ODT, "<office:text><text:p>merhaba</text:p></office:text>")
    subprocess.run([SOFFICE, f"-env:UserInstallation={profile.resolve().as_uri()}",
                    "--headless", "--norestore", "--nolockcheck", "--nodefault", "--nologo",
                    "--convert-to", "pdf", "--outdir", str(tmp_path), str(src)],
                   capture_output=True, timeout=180, check=True)
    assert (tmp_path / "a.pdf").is_file()
    assert _values(profile / "user" / "registrymodifications.xcu").items() >= EXPECTED.items()


@needs_lo
def test_office_documents_do_not_reach_out(tmp_path, listener):
    canary = tmp_path / "kanarya.txt"
    canary.write_text(f"{MARKER}\n", encoding="utf-8")
    docs = [
        _remote_image_odt(tmp_path / "uzak-resim.odt", f"{listener.base}/odt.png"),
        _odf(tmp_path / "bagli-bolum.odt", ODT, f"""<office:text><text:section text:name="S1">
<text:section-source xlink:href="{canary.as_uri()}" xlink:type="simple"
 text:filter-name="Text (encoded)"/><text:p>(bos)</text:p></text:section></office:text>"""),
        _odf(tmp_path / "webservice.ods", ODS, f"""<office:spreadsheet>
<table:table table:name="S"><table:table-row><table:table-cell
 table:formula="of:=WEBSERVICE(&quot;{listener.base}/ods&quot;)" office:value-type="string">
<text:p>x</text:p></table:table-cell></table:table-row></table:table></office:spreadsheet>"""),
    ]
    # DOCX'teki dış ilişkili resim (TargetMode="External"): LibreOffice'in kendisine ürettir
    seed = _remote_image_odt(tmp_path / "docx-kaynak.odt", f"{listener.base}/docx.png")
    office._run_soffice(SOFFICE, [seed], tmp_path, "docx:MS Word 2007 XML", 180)
    docx = tmp_path / "docx-kaynak.docx"
    with zipfile.ZipFile(docx) as z:
        assert b'TargetMode="External"' in z.read("word/_rels/document.xml.rels")
    docs.append(docx)
    listener.hits.clear()

    for src in docs:
        out = tmp_path / f"{src.stem}-{src.suffix[1:]}.pdf"
        office.convert_office(src, out, soffice=SOFFICE, timeout=180)
        assert MARKER not in _text(out), src.name
    assert listener.hits == []


# --- M-05: CSV formül enjeksiyonu ---------------------------------------------------------------


@pytest.mark.parametrize("payload", [
    "=cmd|' /C calc'!A0",
    "=1+1",
    "+1+1",
    "+cmd|' /C calc'!A0",
    "-1+1",
    "-@SUM(1,1)",
    "-cmd|' /C calc'!A0",
    "@SUM(1+1)*cmd|' /C calc'!A0",
    "\t=1+1",
    "\r=1+1",
])
def test_m05_csv_formula_payloads_are_neutralized(payload):
    """M-05: =, +, -, @, \\t, \\r ile başlayan tehlikeli hücreler `'` önekiyle etkisizleşir."""
    assert office._sanitize_csv_cell(payload) == "'" + payload


@pytest.mark.parametrize("number", [
    "-12.5",
    "-12,5",
    "-42",
    "-0",
    "-1.234,56",
    "-1,234.56",
    "12,5",
    "normal metin",
    "",
])
def test_m05_csv_valid_negative_numbers_and_text_stay_intact(number):
    """M-05: geçerli negatif sayılar (-12.5, -12,5, -1.234,56) bozulmaz."""
    assert office._sanitize_csv_cell(number) == number


def test_m05_sanitize_csv_preserves_bom_semicolon_and_neutralizes_cells(tmp_path):
    """M-05: `_finish_format` CSV çıktısında BOM ve ';' ayracını koruyup formülleri
    etkisizleştirir."""
    import csv
    import io

    src = tmp_path / "tablo.csv"
    src.write_text("x\n", encoding="utf-8")
    produced = tmp_path / "girdi.csv"
    produced.write_bytes(
        'Başlık;Değer;Not\r\n=1+1;-12,5;"Iğdır; İzmir"\r\n'
        '+cmd|x;-12.5;\t=SUM(1)\r\n@SUM(1,2);-1+1;"\r=2+2"\r\n'.encode()
    )
    out = tmp_path / "cikti.csv"
    item = office.OfficeItem(src, out, "tablo.csv")
    office._finish_format(produced, item, ".csv")

    raw = out.read_bytes()
    assert raw.startswith(office._UTF8_BOM)
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), delimiter=";"))
    assert rows == [
        ["Başlık", "Değer", "Not"],
        ["'=1+1", "-12,5", "Iğdır; İzmir"],
        ["'+cmd|x", "-12.5", "'\t=SUM(1)"],
        ["'@SUM(1,2)", "'-1+1", "'\r=2+2"],
    ]


@needs_lo
def test_m05_xlsx_to_csv_neutralizes_formulas_and_keeps_negative_numbers(tmp_path):
    """M-05: gerçek LibreOffice .xlsx → .csv dönüşümünde formül metinleri etkisizleşir,
    gerçek negatif sayılar bozulmaz."""
    import csv
    import io

    import openpyxl

    book = tmp_path / "formul.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Ad", "Değer", "Metin"])
    # Metin olarak saklanan tehlikeli hücreler ve gerçek negatif sayı:
    c1 = ws.cell(row=2, column=1, value="=cmd|' /C calc'!A0")
    c1.data_type = "s"
    ws.cell(row=2, column=2, value=-12.5)
    c3 = ws.cell(row=2, column=3, value="@SUM(1,1)")
    c3.data_type = "s"
    wb.save(book)

    out = tmp_path / "formul.csv"
    res = office.convert_office_format([office.OfficeItem(book, out, book.name)],
                                       soffice=SOFFICE, target=".csv")
    assert res == [[]]
    raw = out.read_bytes()
    assert raw.startswith(office._UTF8_BOM)
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), delimiter=";"))
    assert rows[0] == ["Ad", "Değer", "Metin"]
    assert rows[1][0] == "'=cmd|' /C calc'!A0"
    assert rows[1][1] in ("-12,5", "-12.5")
    assert rows[1][2] == "'@SUM(1,1)"
