"""Komut satırından basılan HTML de sanal kökenden sunulur (K6, K10; G-05'in kalanı).

Kanıt: `file://` kökenindeki belgenin betiği baskı sürerken `window.open('file://SUNUCU/...')`
açınca istek arada bir `context.route`'a hiç gelmeden çıkıyor, Windows 445'e bağlanmayı
deniyordu (açılan pencereye denetim takılmadan gezinme başlıyor). http kökenindeki belge
`file:` adresini hiç açamaz; Chromium isteği başlatmadan durdurur. Kardeş dosyalar (resim, CSS)
yalnız belgenin klasöründen, sanal köken üzerinden verilir.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import psutil
import pymupdf
import pytest
from PIL import Image

from toolia import engines
from toolia.convert import browser as br
from toolia.convert.html import print_html
from toolia.settings import Settings

BROWSER = engines.detect_browser(Settings()).path
needs_browser = pytest.mark.skipif(not BROWSER, reason="Edge/Chrome yok")
NET = "198.51.100."  # RFC 5737 belgeleme ağı: internette yönlendirilmez


def _print(src: Path, body: str | bytes, **kw):
    src.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
    res = print_html(src, src.parent / "cikti.pdf", browser_path=BROWSER, **kw)
    with pymupdf.open(res.output) as doc:
        text = " ".join(page.get_text() for page in doc)
        links = [link for page in doc for link in page.get_links()]
        colors = {span["color"] for page in doc for block in page.get_text("dict")["blocks"]
                  for line in block.get("lines", []) for span in line["spans"]}
        images = sum(len(page.get_images()) for page in doc)
    return res, text, links, colors, images


@needs_browser
def test_cli_document_does_not_run_at_a_file_address(tmp_path):
    folder = tmp_path / "GizliKlasorAdi"
    folder.mkdir()
    _, text, *_ = _print(folder / "belge.html", '<!doctype html><meta charset="utf-8"><p id=p>x</p>'
                         "<script>p.textContent = 'KONUM=' + location.href</script>")
    assert "KONUM=http" in text, text
    assert "file:" not in text and "GizliKlasorAdi" not in text, text


@needs_browser
def test_popups_during_print_cannot_open_smb_connection(tmp_path):
    """Pencereler baskı boyunca aralıklarla açılır, her birinin adresi ayrı."""
    seen: set = set()
    stop = threading.Event()

    def watch() -> None:
        while not stop.is_set():
            seen.update((c.raddr.ip, c.raddr.port) for c in psutil.net_connections(kind="inet")
                        if c.raddr and c.raddr.ip.startswith(NET))
            time.sleep(0.2)

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    try:
        for turn in range(3):
            first = 1 + turn * 12
            res, *_ = _print(tmp_path / "belge.html", f"""<!doctype html><p>x</p><script>
                let i = {first};
                const f = () => {{ if (i < {first + 12}) {{
                    window.open('file://{NET}' + i++ + '/p/a.html'); setTimeout(f, 40); }} }};
                f();</script>""")
        time.sleep(2)
    finally:
        stop.set()
        thread.join()
    assert seen == set()
    assert any("Başka bir bilgisayardaki dosya" in w for w in res.warnings), res.warnings


@needs_browser
def test_sibling_files_still_load(tmp_path):
    folder = tmp_path / "Çalışma 100% #1"
    (folder / "alt klasör").mkdir(parents=True)
    Image.new("RGB", (40, 40), "red").save(folder / "alt klasör" / "şekil 1.png")
    (folder / "stil.css").write_text("p { color: #0000ff }", encoding="utf-8")
    (folder / "betik.js").write_text("ek.textContent = 'BETIK'", encoding="utf-8")
    res, text, _, colors, images = _print(folder / "belge ğ.html", """<!doctype html>
        <meta charset="utf-8"><link rel="stylesheet" href="stil.css?v=2"><p>yazı</p>
        <p id="ek"></p><img src="alt klasör/şekil 1.png"><script src="betik.js"></script>""",
        page_numbers=False)
    assert "yazı" in text and "BETIK" in text, text
    assert colors == {0x0000FF}
    assert images == 1
    assert not res.warnings, res.warnings


@needs_browser
def test_files_outside_the_folder_stay_closed(tmp_path):
    folder = tmp_path / "belge"
    folder.mkdir()
    for place in (tmp_path, folder):  # üst klasördeki ad, klasördeki aynı adla karışmasın
        (place / "gizli.html").write_text("<p>GIZLI METIN</p>", encoding="utf-8")
    outside = (tmp_path / "gizli.html").as_uri()
    res, text, *_ = _print(folder / "a.html", f"""<!doctype html><meta charset="utf-8"><p>x</p>
        <iframe src="../gizli.html"></iframe><iframe src="%2e%2e%5cgizli.html"></iframe>
        <iframe src="..%2fgizli.html"></iframe><iframe src="{outside}"></iframe>""")
    assert "GIZLI" not in text, text
    assert any("gizli.html" in w for w in res.warnings), res.warnings


@needs_browser
def test_script_cannot_fetch_sibling_contents(tmp_path):
    """`file://` kökeninde `fetch` zaten kapalıydı; sanal köken bunu açmasın."""
    (tmp_path / "not.txt").write_text("OKUNAN", encoding="utf-8")
    _, text, *_ = _print(tmp_path / "a.html", """<!doctype html><p id=p>x</p><script>
        const x = new XMLHttpRequest(); x.open('GET', 'not.txt', false);
        try { x.send(); p.textContent = 'S:' + x.responseText } catch { p.textContent = 'KAPALI' }
        </script>""")
    assert "KAPALI" in text and "OKUNAN" not in text, text


@needs_browser
def test_missing_sibling_is_not_reported_as_blocked(tmp_path):
    res, *_ = _print(tmp_path / "a.html", '<!doctype html><p>x</p><img src="yok.png">')
    assert not res.warnings, res.warnings


@needs_browser
@pytest.mark.parametrize("confine", [False, True])
@pytest.mark.parametrize(("head", "encoding"), [
    ("", "utf-8"), ("", "utf-8-sig"), ('<meta charset="windows-1254">', "cp1254")])
def test_turkish_text_survives_without_a_server_charset(tmp_path, head, encoding, confine):
    """`file:` belgesinde Chromium bildirilmemiş UTF-8'i kendisi tanır, http'de tanımaz."""
    _, text, *_ = _print(tmp_path / "a.html",
                         f"<!doctype html>{head}<p>ığüşöç İĞÜŞÖÇ</p>".encode(encoding),
                         confine=confine)
    assert "ığüşöç İĞÜŞÖÇ" in text, text


@needs_browser
def test_links_to_siblings_point_at_the_real_file(tmp_path):
    _, _, links, *_ = _print(tmp_path / "a.html", """<!doctype html><meta charset="utf-8">
        <p><a href="ek bölüm.html#iki">ek</a> <a href="https://example.com/x">site</a></p>""")
    targets = " ".join(str(link.get("uri") or link.get("file")) for link in links)
    assert "toolia.invalid" not in targets, links
    assert "https://example.com/x" in targets, links
    assert "ek b" in targets or "ek%20b" in targets, links


@pytest.mark.parametrize("rel", [
    "../a.png", "%2e%2e/a.png", "..%5ca.png", "%2F%2F198.51.100.1/p/a",
    "%5C%5C198.51.100.1%5Cp%5Ca", "C:/Windows/win.ini", "a.png%00.html", "a.html:gizli", "CON",
    "%7E/a",
])
def test_folder_lookup_rejects_before_touching_the_disk(tmp_path, monkeypatch, rel):
    find = br.serve_folder(tmp_path / "a.html")
    touched: list = []
    monkeypatch.setattr(Path, "resolve", lambda self, **k: touched.append(self) or self)
    assert find(br.FOLDER_URL + rel) is None
    assert touched == []
    assert find(br.VIRTUAL_ORIGIN + "a.png") is None
