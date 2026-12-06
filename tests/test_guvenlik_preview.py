"""Güvenlik G-06 (kalan) & D-01: Markdown ham HTML temizleyici ve sandbox önizleme (K5, K8, K12).

Kanıt testleri:
- `<meta http-equiv="refresh">`, `<base>`, `<script>`, `<iframe>`, `<object>`, `<embed>`,
  `<form>`, `<input>`, `<style>`, `<link>`, `<svg>`, `on*` olay öznitelikleri ve
  `javascript:` / `vbscript:` / `data:text/html` / `data:image/svg+xml` URL'leri temizlenir.
- Güvenli Markdown/Obsidian/KaTeX/Pygments/Mermaid çıktısı korunur.
- `PreviewFrame.tsx` yalnızca `sandbox="allow-scripts"` kullanır (`allow-same-origin` yok),
  `contentDocument` erişimi yapmaz ve `postMessage` kaynağını doğrular.
- `katex_script_hash()` önizleme birleşik betiğinin SHA-256 özetiyle eşleşir.
"""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from toolia.api.app import create_app
from toolia.convert.markdown.document import (
    ASSETS,
    KATEX_SCRIPT,
    katex_script_hash,
    mermaid_script_path,
    preview_csp,
    toc_html,
)
from toolia.convert.markdown.parser import parse_markdown, sanitize_html

ROOT = Path(__file__).resolve().parents[1]


# --- K5 / G-06: Ham HTML temizleyici kanıt testleri ---------------------------------------------


@pytest.mark.parametrize(
    ("payload", "forbidden"),
    [
        ('<meta http-equiv="refresh" content="0;url=https://saldirgan.invalid">', "<meta"),
        ('<base href="https://saldirgan.invalid/">', "<base"),
        ("<script>alert(1)</script>", "<script"),
        ("<script>alert(1)</script>", "alert(1)"),
        ("metin <script>gizli_kod()</script> devam", "gizli_kod"),
        ("<script>kapanmamis_kod()", "kapanmamis_kod"),
        ('<iframe src="https://saldirgan.invalid"></iframe>', "<iframe"),
        ('<object data="x.swf"></object>', "<object"),
        ('<embed src="x.swf">', "<embed"),
        ('<form action="https://saldirgan.invalid"><input name="x"></form>', "<form"),
        ('<input type="text" value="x">', "<input"),
        ("<style>body{background:url(https://saldirgan.invalid)}</style>", "<style"),
        ('<link rel="dns-prefetch" href="//saldirgan.invalid">', "<link"),
        ('<svg onload="alert(1)"><circle r="5"/></svg>', "<svg"),
        ('<img src="a.png" onerror="alert(1)" onload="alert(2)">', "onerror"),
        ('<div onmouseover="alert(1)" onclick="alert(2)">ok</div>', "onmouseover"),
        ('<a href="javascript:alert(1)">tıkla</a>', "javascript:"),
        ('<a href="JaVaScRiPt:alert(1)">tıkla</a>', "javascript:"),
        ('<a href="java&#x09;script:alert(1)">tıkla</a>', "javascript:"),
        ('<a href="&#106;avascript:alert(1)">tıkla</a>', "javascript:"),
        ('<a href="vbscript:msgbox(1)">tıkla</a>', "vbscript:"),
        ('<a href="data:text/html,<script>alert(1)</script>">tıkla</a>', "data:text/html"),
        ('<img src="data:image/svg+xml;base64,PHN2Zz4=">', "data:image/svg+xml"),
        ('<img src="data:text/html;base64,PHNjcmlwdD4=">', "data:text/html"),
        ('<img src="file://saldirgan.invalid/pay/x.png">', "saldirgan.invalid"),
        ('<img src="file:////192.0.2.1/pay/x.png">', "192.0.2.1"),
        ('<p style="background:url(https://saldirgan.invalid)">x</p>', "background:url"),
    ],
)
def test_sanitize_strips_dangerous_html(payload: str, forbidden: str):
    out = sanitize_html(payload)
    assert forbidden.lower() not in out.lower(), (payload, out)


def test_parse_markdown_sanitizes_body_and_headings():
    md = (
        '# Başlık <script>alert(1)</script><img src="x" onerror="boom()">\n\n'
        '<meta http-equiv="refresh" content="0;url=https://saldirgan.invalid">\n\n'
        'Normal metin <a href="javascript:alert(1)">bağ</a>.\n'
    )
    parsed = parse_markdown(md, base_dir=Path("."))
    assert "<meta" not in parsed.body_html.lower()
    assert "<script" not in parsed.body_html.lower()
    assert "onerror" not in parsed.body_html.lower()
    assert "javascript:" not in parsed.body_html.lower()
    assert "Normal metin" in parsed.body_html

    # Başlık HTML'i ve içindekiler (TOC) de temizlenmiş olmalı.
    assert parsed.headings
    assert "<script" not in parsed.headings[0].html.lower()
    assert "onerror" not in parsed.headings[0].html.lower()
    toc = toc_html(parsed.headings, 3)
    assert "<script" not in toc.lower()
    assert "onerror" not in toc.lower()


def test_sanitize_preserves_safe_markdown_obsidian_katex_pygments_mermaid(tmp_path):
    md = (
        "# Başlık 1\n\n"
        "> [!tip] İpucu\n> Callout içeriği ve ==vurgu==.\n\n"
        "Formül: $E = mc^2$ ve dipnot[^1].\n\n"
        "| Sol | Sağ |\n|:---|---:|\n| a | b |\n\n"
        "```python\ndef f(x):\n    return x + 1\n```\n\n"
        "```mermaid\ngraph TD\n    A --> B\n```\n\n"
        "<details><summary>Aç</summary><p><sub>alt</sub> <sup>üst</sup> "
        "<kbd>Ctrl</kbd> <mark>işaret</mark></p></details>\n\n"
        "Satır 1\nSatır 2\n\n---\n\n"
        '<a href="https://example.com" title="örnek">bağ</a>\n\n'
        '<img src="data:image/png;base64,iVBORw0KGgo=" alt="küçük" style="width:120px">\n\n'
        "[^1]: Dipnot metni.\n"
    )
    parsed = parse_markdown(md, base_dir=tmp_path)
    h = parsed.body_html
    assert '<h1 id="baslik-1">' in h
    assert 'class="callout callout-teal' in h
    assert '<div class="callout-title">İpucu</div>' in h
    assert "<mark>vurgu</mark>" in h
    assert 'class="math-inline"' in h
    assert 'class="footnotes"' in h
    assert "<table>" in h and 'style="text-align:right"' in h
    assert 'class="code highlight"' in h and 'class="language-python"' in h
    assert '<div class="mermaid"' in h and "A --&gt; B" in h
    assert "<details><summary>Aç</summary>" in h
    assert "<sub>alt</sub>" in h and "<sup>üst</sup>" in h
    assert "<kbd>Ctrl</kbd>" in h and "<mark>işaret</mark>" in h
    assert "<br />" in h and "<hr" in h
    assert 'href="https://example.com"' in h
    assert 'src="data:image/png;base64,iVBORw0KGgo="' in h
    assert 'style="width:120px"' in h


# --- K8 / G-06: PreviewFrame sandbox & postMessage & CSP kanıt testleri -------------------------


def test_preview_frame_has_no_allow_same_origin_and_uses_postmessage():
    src = (ROOT / "web" / "src" / "components" / "PreviewFrame.tsx").read_text(encoding="utf-8")
    sandboxes = re.findall(r'sandbox="([^"]*)"', src)
    assert sandboxes and all(s == "allow-scripts" for s in sandboxes)
    assert "contentDocument" not in src
    assert "e.source !== win" in src
    assert "e.source !== window.parent" in KATEX_SCRIPT


def test_katex_script_hash_matches_preview_bundle():
    parts = [
        (ASSETS / "katex" / "katex.min.js").read_text(encoding="utf-8").replace("\r\n", "\n"),
        (ASSETS / "katex" / "contrib" / "mhchem.min.js")
        .read_text(encoding="utf-8")
        .replace("\r\n", "\n"),
    ]
    mermaid = mermaid_script_path()
    assert mermaid is not None
    parts.append(mermaid.read_text(encoding="utf-8").replace("\r\n", "\n"))
    parts.append(KATEX_SCRIPT.replace("\r\n", "\n"))
    expected_bundle = "sha256-" + base64.b64encode(
        hashlib.sha256("\n;\n".join(parts).encode("utf-8")).digest()
    ).decode("ascii")
    expected_init = "sha256-" + base64.b64encode(
        hashlib.sha256(KATEX_SCRIPT.encode("utf-8")).digest()
    ).decode("ascii")
    assert katex_script_hash() == f"{expected_bundle}' '{expected_init}"


def test_preview_csp_allows_data_fonts_and_blocks_objects():
    csp = preview_csp("abc123", "http://127.0.0.1:8790/api/md/katex/",
                      "http://127.0.0.1:8790/api/md/asset/")
    assert "font-src http://127.0.0.1:8790/api/md/katex/ data:" in csp
    assert "img-src http://127.0.0.1:8790/api/md/asset/ data:" in csp
    assert "object-src 'none'" in csp


def test_preview_api_strips_meta_refresh_and_script(settings):
    app = create_app(settings, start_background=False)
    with TestClient(app) as client:
        assert client.get("/api/session").status_code == 200
        r = client.post(
            "/api/md/preview",
            json={
                "text": (
                    '# Not\n\n<meta http-equiv="refresh" content="0;url=https://evil.invalid">\n\n'
                    '<script>alert(1)</script>\n\n<img src="x.png" onerror="alert(1)">\n\n'
                    '<a href="javascript:alert(1)">x</a>\n'
                )
            },
        )
    assert r.status_code == 200
    html_out = r.json()["html"]
    assert 'http-equiv="refresh"' not in html_out.lower()
    assert "alert(1)" not in html_out
    assert "onerror=" not in html_out.lower()
    assert "javascript:" not in html_out.lower()
