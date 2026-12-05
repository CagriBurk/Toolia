"""Obsidian gömmeleri, başlık bağlantıları ve çevrimdışı Mermaid: güvenlik ve doğruluk kanıtları.

Not ve kasa güvenilmez (paylaşılan not, zip); `/api/md/preview` eşleşmiş telefondan da çağrılır.
Ağ yolu testleri `tests/test_safepath.py::no_network_fs` casusunu kullanır: ağ yoluna dosya
sistemi çağrısı yapılırsa kaydeder ve durdurur (gerçek SMB isteği çıkmaz). Ağ adresi yalnız
yönlendirilmeyen 192.0.2.1 (RFC 5737).
"""

from __future__ import annotations

import contextlib
import html as html_lib
import json
import pathlib
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.test_safepath import no_network_fs  # noqa: F401  (fikstür)
from toolia import engines
from toolia.api import app as app_module
from toolia.convert.markdown import document as md_doc
from toolia.convert.markdown.document import (
    KATEX_SCRIPT,
    MERMAID_ASSETS,
    MdOptions,
    build_html,
    print_csp,
    resolve_options,
)
from toolia.convert.markdown.parser import (
    AssetResolver,
    _extract_heading_section,
    parse_markdown,
)
from toolia.settings import Settings

BROWSER = engines.detect_browser(Settings()).path
needs_browser = pytest.mark.skipif(not BROWSER, reason="Edge/Chrome yok")
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node yok")
IP = "192.0.2.1"


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# --- 1. Gömme yelpazesi: belge başına ortak bütçe ------------------------------------------------


def test_embed_fan_out_has_document_budget(tmp_path):
    """Her seviyede N gömme N³ ayrıştırma demekti (yalnız derinlik 3 ve yol döngüsü vardı)."""
    n = 8
    _write(tmp_path / "B.md", "![[C]]\n\n" * n)
    _write(tmp_path / "C.md", "![[D]]\n\n" * n)
    _write(tmp_path / "D.md", "Yaprak **not**\n")
    started = time.perf_counter()
    r = parse_markdown("![[B]]\n\n" * n, base_dir=tmp_path, confine=True)
    assert time.perf_counter() - started < 10
    assert r.body_html.count('class="embedded-note"') <= 50
    assert any("en çok 50" in w for w in r.warnings), r.warnings
    # Aynı uyarı yüzlerce kez yinelenmez.
    assert len(r.warnings) == len(set(r.warnings)) <= 5, r.warnings


def test_embed_reads_each_note_once(tmp_path, monkeypatch):
    _write(tmp_path / "D.md", "Yaprak\n")
    opened: list[str] = []
    real_open = pathlib.Path.open

    def spy(self, *a, **k):
        if self.name == "D.md":
            opened.append(str(self))
        return real_open(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "open", spy)
    r = parse_markdown("![[D]]\n\n" * 10, base_dir=tmp_path, confine=True)
    assert r.body_html.count("Yaprak") == 10
    assert len(opened) == 1, opened


def test_embed_total_size_budget(tmp_path):
    big = "a" * 3_000_000 + "\n"
    _write(tmp_path / "B1.md", "Birinci " + big)
    _write(tmp_path / "B2.md", "İkinci " + big)
    r = parse_markdown("![[B1]]\n\n![[B2]]\n", base_dir=tmp_path, confine=True)
    assert "Birinci" in r.body_html
    assert "İkinci" not in r.body_html
    assert any("çok büyük" in w for w in r.warnings), r.warnings


def test_embed_oversized_note_is_not_read_whole(tmp_path, monkeypatch):
    _write(tmp_path / "dev.md", "x" * 6_000_000)
    reads: list[int] = []

    class Spy:
        def __init__(self, f):
            self.f = f

        def read(self, size=-1):
            data = self.f.read(size)
            reads.append(len(data))
            return data

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.f.close()

    real_open = pathlib.Path.open
    real_read_bytes = pathlib.Path.read_bytes

    def no_unbounded_read(self):
        assert self.name != "dev.md", "sınırsız okuma"
        return real_read_bytes(self)

    monkeypatch.setattr(pathlib.Path, "open", lambda self, *a, **k: (
        Spy(real_open(self, *a, **k)) if self.name == "dev.md" else real_open(self, *a, **k)))
    monkeypatch.setattr(pathlib.Path, "read_bytes", no_unbounded_read)
    r = parse_markdown("![[dev]]", base_dir=tmp_path, confine=True)
    assert any("çok büyük" in w for w in r.warnings), r.warnings
    assert sum(reads) <= 5_000_001


# --- 2. ATX başlık düzenli ifadesi doğrusal ------------------------------------------------------


def test_atx_heading_scan_is_linear():
    """`# a` + çok boşluk + `x`: eski ifade O(n³) idi (2000 boşluk ≈ 10 sn)."""
    text = "# a" + " " * 2000 + "x\n\nGövde\n"
    started = time.perf_counter()
    assert _extract_heading_section(text, "yok") is None
    assert time.perf_counter() - started < 0.5


def test_atx_heading_long_line_through_embed(tmp_path):
    _write(tmp_path / "konu.md", "# a" + " " * 200_000 + "x\n\nGövde\n\n## Bölüm\n\nİçerik\n")
    started = time.perf_counter()
    r = parse_markdown("![[konu#Bölüm]]", base_dir=tmp_path, confine=True)
    assert time.perf_counter() - started < 5
    assert "İçerik" in r.body_html


@pytest.mark.parametrize(("line", "title"), [
    ("# Başlık\n", "Başlık"), ("## Başlık ##\n", "Başlık"), ("### C#\n", "C#"),
    ("  # Girintili #  \n", "Girintili"), ("#Bitişik\n", None), ("####### Yedi\n", None),
])
def test_atx_heading_semantics(line, title):
    text = line + "gövde\n"
    section = _extract_heading_section(text, title or "Bitişik")
    assert (section is not None) == (title is not None)


def test_heading_key_dollars_are_linear():
    text = "## " + "$" * 50_000 + "\nx\n"
    started = time.perf_counter()
    _extract_heading_section(text, "$" * 50_000)
    parse_markdown("[[#" + "$" * 50_000 + "]]", base_dir=Path("."))
    assert time.perf_counter() - started < 2


# --- 3. UNC: karışık eğik çizgi, kodlanmış ters eğik çizgi ----------------------------------------


UNC_NAMES = [
    "%5C/192.0.2.1/pay/not.md", r"\/192.0.2.1/pay/not", r"/\192.0.2.1/pay/not",
    "%2F%5C192.0.2.1%5Cpay%5Cnot.md", r"\\?\UNC\192.0.2.1\pay\not.md", "//192.0.2.1/pay/not",
    "%5C%5C192.0.2.1%5Cpay%5Cnot",
]


@pytest.mark.parametrize("name", UNC_NAMES)
@pytest.mark.parametrize("confine", [False, True])
def test_note_embed_network_path_is_never_touched(tmp_path, no_network_fs, name, confine):  # noqa: F811
    resolver = AssetResolver(tmp_path, vault=tmp_path, confine=confine)
    assert resolver.resolve_note(name) is None
    r = parse_markdown(f"![[{name}]]\n\n![[{name}#Başlık]]\n", base_dir=tmp_path, vault=tmp_path,
                       confine=confine)
    assert "embedded-note\"" not in r.body_html
    assert not no_network_fs, no_network_fs


# --- 6. Hapis: NTFS akışı, aygıt adı, `~` ---------------------------------------------------------


@pytest.mark.parametrize("confine", [False, True])
def test_note_embed_rejects_ads_device_and_tilde(tmp_path, confine):
    (tmp_path / "ab").write_text("ana", encoding="utf-8")
    with contextlib.suppress(OSError):  # NTFS alternatif akış (başka dosya sisteminde olmaz)
        (tmp_path / "ab:c.md").write_text("akış", encoding="utf-8")
    _write(tmp_path / "~x.md", "tilde")
    resolver = AssetResolver(tmp_path, vault=tmp_path, confine=confine)
    for bad in ("ab:c.md", "ab:c", "CON", "COM1.md", "nul.md", "alt/aux.md", "~x.md", "~x"):
        assert resolver.resolve_note(bad) is None, bad


# --- 7. Komut satırı (confine=False) da not klasörü / kasa dışından not gömemez ------------------


def test_cli_note_embed_stays_in_note_dir_and_vault(tmp_path):
    notes = tmp_path / "notlar"
    secret = _write(tmp_path / "baska" / "ozel.md", "ÖZEL İÇERİK")
    _write(notes / "alt" / "yerel.md", "yerel içerik")
    img = tmp_path / "baska" / "a.png"
    img.write_bytes(b"png")
    text = (f"![[{secret.as_posix()}]]\n\n![[{secret}]]\n\n![[../baska/ozel]]\n\n"
            "![[alt/yerel]]\n\n![[yerel]]\n")
    r = parse_markdown(text, base_dir=notes, vault=notes, confine=False)
    assert "ÖZEL İÇERİK" not in r.body_html
    assert r.body_html.count("yerel içerik") == 2
    # Resimlerin komut satırı davranışı değişmedi: kullanıcı kendi notunu basıyor.
    assert AssetResolver(notes, confine=False).resolve(img.as_posix()) == img.resolve()


# --- 8. Cihaza giden uyarıda bilgisayarın dosya yolu yok ------------------------------------------


def test_embed_read_error_warning_has_no_host_path(tmp_path, monkeypatch):
    _write(tmp_path / "kilitli.md", "x")
    real_open = pathlib.Path.open

    def deny(self, *a, **k):
        if self.name == "kilitli.md":
            raise PermissionError(13, "Erişim engellendi", str(self))
        return real_open(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "open", deny)
    r = parse_markdown("![[kilitli]]", base_dir=tmp_path, confine=True)
    assert any("okunamadı" in w for w in r.warnings), r.warnings
    joined = " ".join(r.warnings)
    assert str(tmp_path) not in joined and tmp_path.as_posix() not in joined, joined


# --- 10–11. Başlık kimlikleri tekil, `![[#Başlık]]` --------------------------------------------


def test_embedded_heading_ids_are_unique_and_links_hit_main_note(tmp_path):
    _write(tmp_path / "alt.md", "# Giriş\n\nAlt giriş.\n\n## Sonuç\n")
    r = parse_markdown("# Giriş\n\n[[#Giriş]]\n\n![[alt]]\n\n![[alt]]\n\n## Sonuç\n",
                       base_dir=tmp_path)
    ids = [part.split('"', 1)[0] for part in r.body_html.split(' id="')[1:]]
    assert len(ids) == len(set(ids)), ids
    assert '<h1 id="giris">' in r.body_html
    assert 'href="#giris"' in r.body_html
    assert [h.id for h in r.headings] == ["giris", "sonuc"]
    # Belge sırasındaki bütün başlıklar (PDF yer imleriyle eşleşmek için).
    assert [(h.text, h.embedded) for h in r.outline] == [
        ("Giriş", False), ("Giriş", True), ("Sonuç", True), ("Giriş", True), ("Sonuç", True),
        ("Sonuç", False)]


def test_match_pages_with_embedded_headings():
    """Gömülü notun başlıkları da PDF yer imi olur: sayı tutmazsa metin eşleşmesine düşülüyor,
    aynı adlı gömülü başlık ana başlığın sayfasını alıyordu."""
    from toolia.convert.markdown.render import main_heading_pages

    r = parse_markdown("# A\n\n![[#B]]\n\n## B\n\nmetin\n", base_dir=Path("."))
    pdf_outline = [[1, "A", 1], [2, "B", 1], [2, "B", 2]]
    assert main_heading_pages(r.headings, r.outline, pdf_outline) == [1, 2]


def test_self_section_embed(tmp_path):
    r = parse_markdown("# Ana\n\n![[#Bölüm]]\n\n## Bölüm\n\nBölüm içeriği.\n\n## Son\n",
                       base_dir=tmp_path)
    assert not any("bulunamadı" in w for w in r.warnings), r.warnings
    assert r.body_html.count("Bölüm içeriği.") == 2


def test_self_section_embed_cycle_is_stopped(tmp_path):
    r = parse_markdown("## A\n\nmetin\n\n![[#A]]\n", base_dir=tmp_path)
    assert any("döngüsel" in w.lower() for w in r.warnings), r.warnings
    assert r.body_html.count("metin") == 2


# --- 4. Mermaid canlı önizlemede çalışır (uygulama CSP'si satır içi betiği engelliyordu) ---------


@pytest.fixture
def client(settings):
    with TestClient(app_module.create_app(settings, start_background=False)) as c:
        assert c.get("/api/session").status_code == 200
        yield c


def test_preview_serves_mermaid_script_by_fixed_route(client):
    html = client.post("/api/md/preview", json={
        "text": "```mermaid\nflowchart TD\n  A --> B\n```\n"}).json()["html"]
    url = "http://testserver/api/md/mermaid/mermaid-offline.js"
    assert f'src="{url}"' in html
    assert "window.__tooliaMermaid =" not in html  # satır içi değil
    def script_src(page: str) -> str:
        # Öznitelikte `'` → `&#x27;`: `;` ile bölmeden önce kaçış çözülür.
        raw = page.split('http-equiv="Content-Security-Policy" content="', 1)[1].split('"', 1)[0]
        return html_lib.unescape(raw).split("script-src", 1)[1].split(";", 1)[0]

    assert url in script_src(html)
    # Mermaid yoksa betik yüklenmez.
    plain = client.post("/api/md/preview", json={"text": "# Düz"}).json()["html"]
    assert "mermaid-offline.js" not in script_src(plain)
    assert "mermaid-offline.js" not in plain

    r = client.get("/api/md/mermaid/mermaid-offline.js")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/javascript")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.content == (MERMAID_ASSETS / "mermaid-offline.js").read_bytes()
    # İstekteki değer yola dönüşmez.
    assert client.get("/api/md/mermaid/..%2Fmermaid%2Fmermaid-offline.js").status_code == 404
    assert client.get("/api/md/mermaid/katex.min.js").status_code == 404


def test_mermaid_script_needs_session(settings):
    with TestClient(app_module.create_app(settings, start_background=False)) as c:
        assert c.get("/api/md/mermaid/mermaid-offline.js").status_code == 403


@needs_browser
def test_preview_frame_renders_mermaid(tmp_path):
    """Gerçek sunucu ve tarayıcı: önizleme arayüzdeki gibi srcdoc çerçevesinde açılır; çerçeve
    uygulamanın CSP'sini de devralır."""
    from playwright.sync_api import sync_playwright

    from toolia import desktop

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = desktop._Server(Settings(data_dir=tmp_path / "veri", port=port), lock=False)
    assert server.start(timeout=60)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=BROWSER, headless=True)
            page = browser.new_page()
            page.goto(server.url + "/")
            text = "# Diyagram\n\n```mermaid\nflowchart LR\n  A[Başla] --> B[Bitir]\n```\n"
            html = page.request.post(server.url + "/api/md/preview", data={"text": text},
                                     headers={"Origin": server.url}).json()["html"]
            result = page.evaluate("""html => new Promise(done => {
                const f = document.createElement('iframe');
                f.setAttribute('sandbox', 'allow-scripts allow-same-origin');
                f.onload = () => setTimeout(() => {
                  const d = f.contentDocument;
                  const before = d.querySelectorAll('.mermaid-diagram svg').length;
                  // Yerinde güncelleme (PreviewFrame): gövde değişir, çizici yeniden çağrılır.
                  d.body.innerHTML = '<div class="mermaid">flowchart TD\\n  X --> Y</div>';
                  const w = f.contentWindow;
                  if (Object.prototype.hasOwnProperty.call(w, '__paRenderMermaid')) {
                    w.__paRenderMermaid(d.body);
                  }
                  done({before, after: d.querySelectorAll('.mermaid-diagram svg').length});
                }, 1500);
                f.srcdoc = html;
                document.body.appendChild(f);
            })""", html)
            browser.close()
    finally:
        server.stop()
    assert result == {"before": 1, "after": 1}, result


# --- 9. DOM clobbering: Mermaid çizicisi yoksa sonuç yine yazılır --------------------------------


def test_katex_script_uses_own_properties_only():
    assert "typeof window.__tooliaMermaid" not in KATEX_SCRIPT
    assert "typeof window.mermaid" not in KATEX_SCRIPT
    assert "hasOwnProperty.call(window, k)" in KATEX_SCRIPT


@needs_browser
def test_clobbered_mermaid_global_does_not_stall_print(tmp_path, monkeypatch):
    from toolia.convert.markdown import render
    from toolia.convert.markdown.render import MarkdownPrinter

    empty = tmp_path / "bos-mermaid"
    empty.mkdir()
    monkeypatch.setattr(md_doc, "MERMAID_ASSETS", empty)
    monkeypatch.setattr(render, "MERMAID_ASSETS", empty)
    monkeypatch.setattr(render, "RENDER_TIMEOUT_MS", 15_000)
    note = _write(tmp_path / "not.md", '# Not\n\n<a id="__tooliaMermaid"></a>\n\n'
                  "```mermaid\nflowchart TD\n  A --> B\n```\n")
    with MarkdownPrinter(BROWSER, confine=True) as printer:
        res = printer.convert(note, tmp_path / "not.pdf")
    assert any("Mermaid" in w for w in res.warnings), res.warnings


# --- 13. Sabitlenmemiş mermaid.min.js kullanılmaz -----------------------------------------------


def test_unpinned_mermaid_min_js_is_ignored(tmp_path, monkeypatch):
    _write(tmp_path / "mermaid-offline.js", "/* offline */")
    _write(tmp_path / "mermaid.min.js", "/* tam mermaid */")
    monkeypatch.setattr(md_doc, "MERMAID_ASSETS", tmp_path)
    assert md_doc.mermaid_script_path() == tmp_path / "mermaid-offline.js"
    diag = parse_markdown("```mermaid\nflowchart TD\n  A --> B\n```", base_dir=Path("."))
    out = build_html(diag, resolve_options(MdOptions(), {}, []), csp=print_csp("n"), nonce="n")
    assert "tam mermaid" not in out and "offline" in out


# --- 5. mermaid-offline.js: doğrusal kenar ayrıştırma ve sınırlar --------------------------------

_NODE_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const [jsFile] = process.argv.slice(1);
const srcJson = fs.readFileSync(0, 'utf8');  // Windows komut satırı 32K ile sınırlı: stdin
function mkEl(tag) {
  const el = { tag, attrs: {}, children: [], className: '', dataset: {}, _text: '',
    classList: { add(c){ el.className = (el.className ? el.className + ' ' : '') + c; } },
    setAttribute(k, v){ el.attrs[k] = String(v); },
    appendChild(c){ el.children.push(c); return c; },
    get textContent(){ return el._text; }, set textContent(v){ el._text = String(v); } };
  return el;
}
const sandbox = { document: { createElementNS: (_ns, t) => mkEl(t), createElement: mkEl } };
sandbox.window = sandbox;
vm.runInNewContext(fs.readFileSync(jsFile, 'utf8'), sandbox);
const out = [];
for (const src of JSON.parse(srcJson)) {
  const t = Date.now();
  let ok = true, msg = '', edges = 0;
  try {
    const svg = sandbox.__tooliaMermaid.renderDiagram(src);
    edges = svg.children.length;
  } catch (e) { ok = false; msg = String(e.message); }
  out.push({ ok, msg, ms: Date.now() - t });
}
console.log(JSON.stringify(out));
"""


def _run_mermaid(sources: list[str], timeout: float = 20) -> list[dict]:
    proc = subprocess.run(
        ["node", "-e", _NODE_HARNESS, str(MERMAID_ASSETS / "mermaid-offline.js")],
        input=json.dumps(sources), capture_output=True, text=True, encoding="utf-8", check=True,
        timeout=timeout)
    return json.loads(proc.stdout)


@needs_node
def test_mermaid_edge_parsing_is_linear():
    """'A-- ' + 8000 boşluk + 'x': eski EDGE_OP_RE 72 sn sürüyordu."""
    pad = " " * 8000
    sources = [
        f"flowchart TD\nA-- {pad}x", f"flowchart TD\nA-. {pad}x", f"flowchart TD\nA== {pad}x",
        "flowchart TD\n" + "A-- " * 4000 + "B",
        f"sequenceDiagram\nNote over {pad}x",
        "sequenceDiagram\nA" + "-" * 8000 + "x",
        "stateDiagram-v2\nA" + "-" * 8000 + "x",
    ]
    for res in _run_mermaid(sources):
        assert res["ms"] < 1500, res


@needs_node
def test_mermaid_edge_labels_still_parse():
    sources = [
        "flowchart LR\n  A -- metin --> B\n  B -. kesik .-> C\n  C == kalın ==> D\n"
        "  D -->|boru| E\n  E ---|düz| F\n  F --- G\n  G -.-> H\n  H ==> I\n"
        "  I -.->|k| J\n  J ==>|t| K\n  K --> L --> M",
        "sequenceDiagram\n  Note over A,B: not\n  Note right of A : sağ\n  A->>B: selam",
    ]
    assert [r["ok"] for r in _run_mermaid(sources)] == [True, True], _run_mermaid(sources)


@needs_node
def test_mermaid_size_limits():
    many = "flowchart TD\n" + "\n".join(f"  N{i} --> N{i + 1}" for i in range(600))
    long = "flowchart TD\n  A --> B\n" + "%% yorum\n" * 4000
    res = _run_mermaid([many, long])
    assert not res[0]["ok"] and "500" in res[0]["msg"], res
    assert not res[1]["ok"] and "uzun" in res[1]["msg"], res
    for r in res:
        assert r["ms"] < 1500, r


# --- 12. Baskıda küçük tablolar sayfaya yayılmaz ---------------------------------------------


def test_print_css_does_not_stretch_small_tables():
    css = (md_doc.ASSETS / "themes" / "base.css").read_text(encoding="utf-8")
    table = css.split("\ntable {", 1)[1].split("}", 1)[0]
    assert "width: 100%" not in table.replace("max-width: 100%", "")
    printed = css.split("@media print", 1)[1].split("\n}\n", 1)[0]
    assert "table { width: 100%" not in printed
    assert ".callout-short" in css


def test_short_callout_is_marked():
    r = parse_markdown("> [!note] Kısa\n> Tek satır.\n", base_dir=Path("."))
    assert "callout-short" in r.body_html
    long = "> [!note] Uzun\n" + "> satır\n>\n" * 30
    assert "callout-short" not in parse_markdown(long, base_dir=Path(".")).body_html
