"""Obsidian not gömme, belge içi bağlantılar, baskı CSS ve çevrimdışı Mermaid testleri."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pymupdf
import pytest

from toolia import engines
from toolia.convert.markdown import MarkdownPrinter
from toolia.convert.markdown import document as md_doc
from toolia.convert.markdown.document import (
    ASSETS,
    KATEX_SCRIPT,
    MERMAID_ASSETS,
    MdOptions,
    build_html,
    has_mermaid,
    mermaid_script_path,
    print_csp,
    resolve_options,
)
from toolia.convert.markdown.parser import (
    AssetResolver,
    _highlight,
    parse_markdown,
    slugify,
)
from toolia.settings import Settings

BROWSER = engines.detect_browser(Settings()).path
needs_browser = pytest.mark.skipif(not BROWSER, reason="Edge/Chrome yok")


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# --- 1. AssetResolver.resolve_note & güvenlik --------------------------------------------


def test_resolve_note_base_vault_index_and_attachments(tmp_path):
    vault = tmp_path / "kasa"
    note_dir = vault / "dersler"
    n_base = _write(note_dir / "yerel.md", "yerel")
    n_md_ext = _write(vault / "alt" / "derin.markdown", "derin")
    n_attach = _write(tmp_path / "yuklenen" / "ek_not.md", "ek")

    resolver = AssetResolver(
        note_dir,
        vault=vault,
        attachments={"ek_not.md": n_attach},
        confine=True,
    )
    assert resolver.resolve_note("yerel") == n_base.resolve()
    assert resolver.resolve_note("yerel.md") == n_base.resolve()
    assert resolver.resolve_note("derin") == n_md_ext.resolve()
    assert resolver.resolve_note("derin.markdown") == n_md_ext.resolve()
    assert resolver.resolve_note("ek_not") == n_attach


@pytest.mark.parametrize(
    "bad_name",
    [
        "../dis.md",
        "..\\dis.md",
        "alt/../../dis.md",
        "//server/share/a.md",
        "\\\\server\\share\\a.md",
        "C:/Windows/win.md",
        "C:\\Windows\\win.md",
        "C:rel.md",
        "/etc/passwd.md",
        "gizli.txt",
        "not.pdf",
        "bad\x00.md",
    ],
)
def test_resolve_note_confine_rejects_traversal_unc_and_non_md(tmp_path, bad_name):
    vault = tmp_path / "kasa"
    sub = vault / "notlar"
    sub.mkdir(parents=True)
    _write(tmp_path / "dis.md", "gizli")
    _write(sub / "gizli.txt", "metin")

    resolver = AssetResolver(sub, vault=vault, confine=True)
    assert resolver.resolve_note(bad_name) is None


def test_resolve_note_rejects_syntactically_before_filesystem(tmp_path, monkeypatch):
    vault = tmp_path / "kasa"
    vault.mkdir()
    resolver = AssetResolver(vault, vault=vault, confine=True)

    called = False

    def fail_fs(*_a, **_kw):
        nonlocal called
        called = True
        raise AssertionError("Dosya sistemine erişilmemeliydi")

    monkeypatch.setattr(Path, "is_file", fail_fs)
    monkeypatch.setattr(Path, "resolve", fail_fs)

    for bad in ("../dis.md", "//server/share/a.md", "\\\\server\\share\\a.md", "C:/a.md", "/a.md"):
        assert resolver.resolve_note(bad) is None
    assert called is False


def test_resolve_note_unc_rejected_even_when_unconfined(tmp_path, monkeypatch):
    resolver = AssetResolver(tmp_path, confine=False)

    def fail_fs(*_a, **_kw):
        raise AssertionError("UNC yolunda dosya sistemine erişilmemeliydi")

    monkeypatch.setattr(Path, "is_file", fail_fs)
    assert resolver.resolve_note("//server/share/a.md") is None
    assert resolver.resolve_note("\\\\server\\share\\a.md") is None


# --- 2. Obsidian Not Gömme (![[Not]], ![[Not#Başlık]], derinlik, döngü) ------------------


def test_embed_note_strips_frontmatter_and_wraps_section(tmp_path):
    _write(
        tmp_path / "alt.md",
        "---\ntitle: Gizli Ön Bilgi\nauthor: Ali\n---\n\n# Alt Başlık\n\nMerhaba **dünya**.\n",
    )
    r = parse_markdown("# Ana\n\n![[alt]]\n", base_dir=tmp_path)
    assert r.warnings == []
    assert '<section class="embedded-note"' in r.body_html
    assert "Gizli Ön Bilgi" not in r.body_html
    assert "Alt Başlık" in r.body_html
    assert "<strong>dünya</strong>" in r.body_html


def test_embed_note_heading_section_and_subheadings(tmp_path):
    _write(
        tmp_path / "konu.md",
        (
            "---\ntitle: Konu\n---\n"
            "# Giriş\nGiriş paragrafı.\n\n"
            "## Yöntem\nYöntem açıklaması.\n\n"
            "### Alt Adım\nAlt adım detayı.\n\n"
            "```python\n## Bu yorum başlık değildir\n```\n\n"
            "## Sonuç\nSonuç paragrafı.\n"
        ),
    )
    r = parse_markdown("![[konu#Yöntem]]", base_dir=tmp_path)
    assert r.warnings == []
    assert "Yöntem açıklaması." in r.body_html
    assert "Alt adım detayı." in r.body_html
    assert "Bu yorum başlık değildir" in r.body_html
    assert "Giriş paragrafı." not in r.body_html
    assert "Sonuç paragrafı." not in r.body_html


def test_embed_note_missing_heading_warns(tmp_path):
    _write(tmp_path / "konu.md", "# Var Olan\n\nİçerik.\n")
    r = parse_markdown("![[konu#Olmayan Başlık]]", base_dir=tmp_path)
    assert any("başlık bulunamadı" in w.lower() for w in r.warnings)
    assert 'class="embed-note"' in r.body_html


def test_embed_note_depth_limit_3(tmp_path):
    _write(tmp_path / "n1.md", "Seviye 1\n\n![[n2]]")
    _write(tmp_path / "n2.md", "Seviye 2\n\n![[n3]]")
    _write(tmp_path / "n3.md", "Seviye 3\n\n![[n4]]")
    _write(tmp_path / "n4.md", "Seviye 4 görünmemeli")

    r = parse_markdown("Kök\n\n![[n1]]", base_dir=tmp_path)
    assert "Seviye 1" in r.body_html
    assert "Seviye 2" in r.body_html
    assert "Seviye 3" in r.body_html
    assert "Seviye 4 görünmemeli" not in r.body_html
    assert any("derinlik sınırı" in w.lower() and "n4" in w for w in r.warnings)
    assert 'class="embed-note"' in r.body_html


def test_embed_note_cycle_protection_a_b_a(tmp_path):
    a = _write(tmp_path / "A.md", "Not A\n\n![[B]]")
    _write(tmp_path / "B.md", "Not B\n\n![[A]]")

    # source_path verilmeden de döngü yakalanmalı
    r1 = parse_markdown(a.read_text(encoding="utf-8"), base_dir=tmp_path)
    assert "Not A" in r1.body_html and "Not B" in r1.body_html
    assert any("döngüsel" in w.lower() for w in r1.warnings)

    # source_path verildiğinde ilk dönüşte hemen yakalanmalı
    r2 = parse_markdown(a.read_text(encoding="utf-8"), base_dir=tmp_path, source_path=a)
    assert any("döngüsel" in w.lower() and "A" in w for w in r2.warnings)


def test_embed_note_propagates_child_warnings(tmp_path):
    _write(tmp_path / "alt.md", "İçerik\n\n![[olmayan.png]]")
    r = parse_markdown("![[alt]]", base_dir=tmp_path)
    assert any("olmayan.png" in w for w in r.warnings)


# --- 3. Belge İçi Bağlantılar ([[#Başlık]] ve [[#Başlık|etiket]]) ------------------------


def test_internal_heading_links_render_anchor_with_slugify():
    src = (
        "# Giriş & Özet\n\n"
        "Bakınız: [[#Giriş & Özet]] ve [[#Giriş & Özet|özete dön]] ve [[Dış Not]]"
    )
    r = parse_markdown(src, base_dir=Path("."))
    expected_slug = slugify("Giriş & Özet")
    assert f'<h1 id="{expected_slug}">' in r.body_html
    assert f'<a class="internal-link" href="#{expected_slug}">Giriş &amp; Özet</a>' in r.body_html
    assert f'<a class="internal-link" href="#{expected_slug}">özete dön</a>' in r.body_html
    assert '<span class="wikilink">Dış Not</span>' in r.body_html


# --- 4. Mermaid ayrıştırma & document.py betik ekleme ------------------------------------


def test_mermaid_fence_renders_escaped_div_not_pygments():
    src = "Giriş\n\n```mermaid\nflowchart TD\n  A[Başla <x>] --> B[Bitiş & Son]\n```\n"
    r = parse_markdown(src, base_dir=Path("."))
    assert '<div class="mermaid" data-line="3">' in r.body_html
    assert "A[Başla &lt;x&gt;] --&gt; B[Bitiş &amp; Son]" in r.body_html
    assert 'class="code highlight"' not in r.body_html

    direct = _highlight("graph LR\n  A --> B\n", "mermaid", "")
    assert direct.startswith('<div class="mermaid"')
    assert "A --&gt; B" in direct


def test_build_html_loads_mermaid_script_only_when_needed():
    opts = resolve_options(MdOptions(), {}, [])
    nonce = "testnonce123"

    plain = parse_markdown("# Merhaba\n\nDüz metin.", base_dir=Path("."))
    assert not has_mermaid(plain.body_html)
    html_plain = build_html(plain, opts, csp=print_csp(nonce), nonce=nonce)
    assert "mermaid-offline.js" not in html_plain
    assert 'data-mermaid="' not in html_plain
    assert "renderFlowchart" not in html_plain

    diag = parse_markdown("```mermaid\nflowchart TD\n  A --> B\n```", base_dir=Path("."))
    assert has_mermaid(diag.body_html)
    html_inline = build_html(diag, opts, csp=print_csp(nonce), nonce=nonce)
    assert f'<script nonce="{nonce}" data-mermaid="mermaid-offline.js">' in html_inline
    assert "window.__tooliaMermaid" in html_inline

    html_linked = build_html(
        diag, opts, csp=print_csp(nonce), nonce=nonce, mermaid_dir="mermaid"
    )
    assert f'<script nonce="{nonce}" src="mermaid/mermaid-offline.js"></script>' in html_linked


def test_mermaid_uses_only_bundled_offline_script(tmp_path, monkeypatch):
    """Sabitlenmemiş bir `mermaid.min.js` klasöre konsa da kullanılmaz (innerHTML ile SVG)."""
    _write(tmp_path / "mermaid-offline.js", "/* offline */")
    monkeypatch.setattr(md_doc, "MERMAID_ASSETS", tmp_path)
    assert mermaid_script_path() == tmp_path / "mermaid-offline.js"

    _write(tmp_path / "mermaid.min.js", "/* full mermaid */")
    assert mermaid_script_path() == tmp_path / "mermaid-offline.js"
    assert "window.mermaid" not in KATEX_SCRIPT
    assert "innerHTML" not in KATEX_SCRIPT


def test_mermaid_offline_asset_exists_and_has_no_external_urls():
    js_path = MERMAID_ASSETS / "mermaid-offline.js"
    assert js_path.is_file()
    js = js_path.read_text(encoding="utf-8")
    assert "https://" not in js
    # Yalnızca SVG XML ad alanı (http://www.w3.org/2000/svg) olabilir, başka http:// olmamalı.
    cleaned = js.replace("http://www.w3.org/2000/svg", "")
    assert "http://" not in cleaned
    assert "eval(" not in js
    assert "new Function" not in js


@pytest.mark.skipif(not shutil.which("node"), reason="node yok")
def test_mermaid_offline_js_renders_all_diagram_types_and_records_errors():
    js_path = MERMAID_ASSETS / "mermaid-offline.js"
    cases = [
        {
            "line": "3",
            "src": (
                "flowchart LR\n"
                "  A([Başla]) --> B{Kontrol}\n"
                "  B -->|Evet| C[İşle]\n"
                "  B -.->|Hayır| D(Atla)\n"
                "  C ==> E[Bitir]\n"
                "  E --> A\n"
            ),
        },
        {
            "line": "12",
            "src": (
                "sequenceDiagram\n"
                "  participant U as Kullanıcı\n"
                "  participant S as Sunucu\n"
                "  U->>S: İstek gönder\n"
                "  S-->>U: Yanıt dön\n"
            ),
        },
        {
            "line": "22",
            "src": 'pie title Dağılım\n  "Elma": 40\n  "Armut": 60\n',
        },
        {
            "line": "30",
            "src": (
                "stateDiagram-v2\n"
                "  [*] --> Hazır\n"
                "  Hazır --> Çalışıyor : başlat\n"
                "  Çalışıyor --> [*]\n"
            ),
        },
        {
            "line": "42",
            "src": "bilinmeyenDiyagram\n  a -> b\n",
        },
    ]
    harness = r"""
const fs = require('fs');
const vm = require('vm');
const [jsFile, casesJson] = process.argv.slice(1);
const cases = JSON.parse(casesJson);
function mkEl(tag) {
  const el = {
    tag, attrs: {}, children: [], className: '', dataset: {}, _text: '',
    classList: { add(c){ el.className = (el.className ? el.className + ' ' : '') + c; } },
    setAttribute(k, v){ el.attrs[k] = String(v); },
    appendChild(c){ el.children.push(c); return c; },
    get textContent(){ return el._text; },
    set textContent(v){ el._text = String(v); el.children = []; },
    querySelectorAll(sel){ return sel === '.mermaid' ? containers : []; },
  };
  return el;
}
const containers = cases.map(c => {
  const d = mkEl('div');
  d.className = 'mermaid';
  d.dataset.line = c.line;
  d._text = c.src;
  return d;
});
const sandbox = {
  document: {
    createElementNS: (_ns, t) => mkEl(t),
    createElement: (t) => mkEl(t),
    querySelectorAll: (s) => (s === '.mermaid' ? containers : []),
  },
};
sandbox.window = sandbox;
vm.runInNewContext(fs.readFileSync(jsFile, 'utf8'), sandbox);
const errors = sandbox.__tooliaMermaid.renderAll(sandbox.document);
const out = {
  errors,
  items: containers.map(c => ({
    cls: c.className,
    firstTag: c.children[0] ? c.children[0].tag : null,
    viewBox: c.children[0] && c.children[0].attrs ? c.children[0].attrs.viewBox : null,
  })),
};
console.log(JSON.stringify(out));
"""
    proc = subprocess.run(
        ["node", "-e", harness, str(js_path), json.dumps(cases)],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    data = json.loads(proc.stdout)
    assert len(data["errors"]) == 1
    assert data["errors"][0]["line"] == "42"
    for idx in range(4):
        assert data["items"][idx]["firstTag"] == "svg"
        assert data["items"][idx]["viewBox"]
        assert "mermaid-diagram" in data["items"][idx]["cls"]
    assert data["items"][4]["cls"] == "mermaid-error"


# --- 5. Baskı CSS kuralları --------------------------------------------------------------


def test_print_css_rules_in_base_css():
    css = (ASSETS / "themes" / "base.css").read_text(encoding="utf-8")
    assert "break-inside: auto;" in css
    assert "break-after: avoid;" in css
    assert "@media print" in css
    assert "max-width: 100%;" in css
    assert "width: auto;" in css  # küçük tablo sayfa genişliğine yayılmaz
    assert "overflow-wrap: break-word;" in css
    assert ".embedded-note" in css
    assert ".mermaid-diagram" in css
    assert ".mermaid-error" in css
    # Eski .callout { ... break-inside: avoid; } kaldırılmış olmalı
    callout_block = css.split(".callout {", 1)[1].split("}", 1)[0]
    assert "break-inside: auto;" in callout_block
    assert "break-inside: avoid;" not in callout_block


# --- 6. Gerçek tarayıcı (Playwright) Mermaid & gömme baskı testi -------------------------


@needs_browser
def test_browser_renders_offline_mermaid_diagrams_and_reports_errors(tmp_path):
    _write(tmp_path / "alt_not.md", "## Gömülü Bölüm\n\nGömülü metin burada.\n")
    src = _write(
        tmp_path / "mermaid_test.md",
        (
            "# Diyagram Belgesi\n\n"
            "![[alt_not]]\n\n"
            "```mermaid\n"
            "flowchart LR\n"
            "  A([Başla]) --> B{Kontrol}\n"
            "  B -->|Evet| C[İşle]\n"
            "  B -.->|Hayır| D(Atla)\n"
            "  C ==> E[Bitir]\n"
            "```\n\n"
            "```mermaid\n"
            "sequenceDiagram\n"
            "  participant U as Kullanıcı\n"
            "  participant S as Sunucu\n"
            "  U->>S: İstek gönder\n"
            "  S-->>U: Yanıt dön\n"
            "```\n\n"
            "```mermaid\n"
            "pie title Dağılım\n"
            '  "Elma": 40\n'
            '  "Armut": 60\n'
            "```\n\n"
            "```mermaid\n"
            "stateDiagram-v2\n"
            "  [*] --> Hazır\n"
            "  Hazır --> Çalışıyor : başlat\n"
            "  Çalışıyor --> [*]\n"
            "```\n"
        ),
    )
    out = tmp_path / "mermaid_test.pdf"
    with MarkdownPrinter(BROWSER) as printer:
        res = printer.convert(src, out)
    assert res.warnings == []
    assert out.is_file()
    with pymupdf.open(out) as doc:
        full_text = "\n".join(p.get_text() for p in doc)
    assert "Gömülü metin burada." in full_text
    assert "Başla" in full_text
    assert "İstek gönder" in full_text
    assert "Dağılım" in full_text
    assert "Çalışıyor" in full_text


@needs_browser
def test_browser_reports_broken_mermaid_with_line_number(tmp_path):
    src = _write(
        tmp_path / "bozuk_mermaid.md",
        "# Başlık\n\n```mermaid\nbilinmeyenDiyagram\n  x -> y\n```\n",
    )
    out = tmp_path / "bozuk_mermaid.pdf"
    with MarkdownPrinter(BROWSER) as printer:
        res = printer.convert(src, out)
    assert any("Satır 3:" in w and "Mermaid" in w for w in res.warnings), res.warnings
    with pymupdf.open(out) as doc:
        full_text = "\n".join(p.get_text() for p in doc)
    assert "bilinmeyenDiyagram" in full_text
