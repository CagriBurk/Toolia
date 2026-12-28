"""HTML ve düz metin → PDF (kurulu Edge/Chrome ile, çevrimdışı).

Yazdırılan dosya güvenilir sayılmaz; ağ kapalıdır ve belgenin dışındaki yerel dosyalar açılmaz
(bkz. `browser.py`). Sayfadaki betikler çalışır (JS ile üretilen raporlar için) ama hiçbir yere
veri gönderemez.
"""

from __future__ import annotations

import html as html_lib
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from toolia import proc, tempdirs
from toolia.convert.browser import (
    FOLDER_URL,
    VIRTUAL_ORIGIN,
    OfflineBrowser,
    blocked_warnings,
    folder_url,
    new_offline_page,
    serve_folder,
)
from toolia.convert.markdown.render import BrowserNotFoundError
from toolia.core.pdfio import atomic_output
from toolia.core.textio import decode_text
from toolia.errors import MAX_TEXT_BYTES, TooliaError

TIMEOUT_MS = 60_000
# Bütün baskının üst süresi. Belgedeki betik `load`'dan sonra sonsuz döngüye girerse
# `evaluate`/`page.pdf` hiç dönmez; süre dolunca tarayıcı süreç ağacı öldürülür.
PRINT_TIMEOUT_S = 180
FOOTER = (
    '<div style="width:100%;font-size:8pt;color:#78716c;text-align:center;'
    "font-family:'Segoe UI',Arial,sans-serif;\">"
    '<span class="pageNumber"></span> / <span class="totalPages"></span></div>'
)

TEXT_TEMPLATE = """<!doctype html><html lang="tr"><head><meta charset="utf-8">
<title>{title}</title><style>
body {{ margin: 0; font: 10.5pt/1.45 "Segoe UI", Arial, sans-serif; color: #1c1917; }}
pre {{ margin: 0; font: inherit; white-space: pre-wrap; overflow-wrap: anywhere; }}
</style></head><body><pre>{body}</pre></body></html>"""


@dataclass
class HtmlResult:
    output: Path
    page_count: int
    warnings: list[str] = field(default_factory=list)


def read_text(path: Path, warnings: list[str], name: str) -> str:
    src = Path(path)
    if src.stat().st_size > MAX_TEXT_BYTES:
        raise TooliaError(
            f"'{name}' çok büyük (en fazla {MAX_TEXT_BYTES // (1024 * 1024)} MB).",
            code="INPUT_TOO_LARGE",
        )
    text, note = decode_text(src.read_bytes(), name)
    if note:
        warnings.append(note)
    return text


def _restore_links(doc: pymupdf.Document, folder: Path) -> None:
    """Komşu dosyaya verilen bağlantılar sanal adresi değil dosyanın kendisini göstersin."""
    for page in doc:
        for link in page.get_links():
            uri = link.get("uri") or ""
            if uri.startswith(FOLDER_URL):
                link["uri"] = f"{folder.as_uri()}/{uri[len(FOLDER_URL):]}"
                page.update_link(link)


def print_html(
    source: Path,
    output: Path,
    *,
    browser_path: str | None,
    paper: str = "A4",
    landscape: bool = False,
    margin_mm: float = 15,
    page_numbers: bool = True,
    display_name: str | None = None,
    confine: bool = False,
) -> HtmlResult:
    """HTML dosyasını basar. Göreli resim/CSS yolları dosyanın klasörüne göre çözülür ve yalnızca
    o klasörün altındaki dosyalar açılır. `confine=True` (arayüzden yüklenen dosya): yalnızca
    dosyanın kendisi açılır, deponun geri kalanı görünmez."""
    if not browser_path or not Path(browser_path).is_file():
        raise BrowserNotFoundError()
    name = display_name or Path(source).name
    warnings: list[str] = []
    blocked: list[str] = []
    source_path = Path(source).resolve()

    # Belge hep sanal kökenden sunulur, hiçbir `file:` adresi açılmaz: betik bilgisayardaki yolu
    # göremez (D-01), açtığı pencere ağ paylaşımına bağlanamaz (G-05). Yüklenen belge yalnız
    # kendisini, komut satırındaki belge kardeş dosyalarını da (resim, CSS) açar.
    if confine:
        url = VIRTUAL_ORIGIN + "belge" + source_path.suffix.lower()

        def serve(address: str) -> Path | None:
            return source_path if address.split("#", 1)[0] == url else None
    else:
        url, serve = folder_url(source_path), serve_folder(source_path)

    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    stuck = TooliaError(f"'{name}' {PRINT_TIMEOUT_S} saniyede basılamadı; belgedeki bir betik "
                           "takılmış (sonsuz döngü) olabilir.")
    try:
        with OfflineBrowser(browser_path) as ob, ob.guard(PRINT_TIMEOUT_S):
            page = new_offline_page(ob.browser, lambda _path: False, blocked, serve)
            page.goto(url, wait_until="load", timeout=TIMEOUT_MS)
            page.evaluate("document.fonts.ready.then(() => true)")
            pdf_bytes = page.pdf(
                format=paper, landscape=landscape, print_background=True, outline=True,
                tagged=True, display_header_footer=page_numbers,
                header_template="<span></span>", footer_template=FOOTER,
                margin={s: f"{margin_mm}mm" for s in ("top", "right", "left")}
                | {"bottom": f"{max(margin_mm, 14 if page_numbers else 0)}mm"},
            )
    except (proc.TimedOut, PlaywrightTimeout):
        raise stuck from None

    warnings.extend(blocked_warnings(blocked, f"'{name}': "))
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        pages = doc.page_count
        if not confine:
            _restore_links(doc, source_path.parent)
        doc.set_metadata({"title": Path(name).stem, "creator": "Toolia"})
        with atomic_output(Path(output)) as tmp:
            doc.save(tmp, garbage=3, deflate=True)
    return HtmlResult(Path(output), pages, warnings)


def print_text(source: Path, output: Path, *, browser_path: str | None,
               display_name: str | None = None, **kwargs) -> HtmlResult:
    """Düz metni satır sonlarını koruyarak basar (Markdown olarak yorumlamaz)."""
    name = display_name or Path(source).name
    warnings: list[str] = []
    text = read_text(Path(source), warnings, name).replace("\r\n", "\n")
    from toolia import engines

    with tempdirs.temp_dir(prefix="pa-txt-", dir=engines.snap_temp_base(browser_path)) as tmp:
        page = Path(tmp) / "metin.html"
        page.write_text(TEXT_TEMPLATE.format(title=html_lib.escape(Path(name).stem),
                                             body=html_lib.escape(text)), encoding="utf-8")
        result = print_html(page, output, browser_path=browser_path, display_name=name,
                            confine=True, **kwargs)
    result.warnings[:0] = warnings
    return result
