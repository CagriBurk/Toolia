"""Güvenilmeyen yol başvuruları dosya sistemine verilmeden elenir (safepath).

Windows'ta UNC yolunda `is_file()`, `resolve()` ya da `stat()` bile SMB bağlantısı açar ve
kullanıcının NTLMv2 parola özetini gönderir (GUVENLIK_DENETIM_RAPORU.md: G-04, G-10, L-01,
L-02, L-03). Testlerdeki casus, ağ yoluna dokunulursa kaydeder ve hata verir: test başarısız
olsa da gerçek SMB/LLMNR isteği çıkmaz.
"""

from __future__ import annotations

import base64
import os
import pathlib
import subprocess
from pathlib import Path

import pytest

from toolia import engines, native
from toolia.convert import browser, latex
from toolia.convert.markdown.parser import AssetResolver
from toolia.safepath import is_network_path, safe_relative

MARKERS = ("evil", "192.0.2.1")


@pytest.fixture
def no_network_fs(monkeypatch):
    """Ağ yoluna dosya sistemi çağrısı yapılırsa kaydeder ve durdurur."""
    touched: list[tuple[str, str]] = []

    def spy(name, real):
        def wrapper(target, *a, **k):
            text = str(target)
            if any(m in text for m in MARKERS):
                touched.append((name, text))
                raise FileNotFoundError(text)
            return real(target, *a, **k)
        return wrapper

    for name in ("resolve", "is_file", "exists", "stat", "is_dir", "is_symlink", "open",
                 "read_text", "read_bytes"):
        monkeypatch.setattr(pathlib.Path, name, spy(name, getattr(pathlib.Path, name)))
    monkeypatch.setattr(os.path, "realpath", spy("realpath", os.path.realpath))
    monkeypatch.setattr(os, "stat", spy("os.stat", os.stat))
    return touched


# --- safepath -----------------------------------------------------------------------------------

@pytest.mark.parametrize("raw", [
    r"\\sunucu\pay\a", "//sunucu/pay/a", r"/\sunucu\pay", r"\/sunucu/pay", r"\\?\UNC\s\p\a",
    r"\\?\C:\x", r"\\.\pipe\x", "  //sunucu/pay",
])
def test_network_paths(raw):
    assert is_network_path(raw)


@pytest.mark.parametrize("raw", ["a.png", "resim/a.png", "C:/x/a.png", r"C:\x", "/home/u/a",
                                 r"\kök\a", ""])
def test_local_paths(raw):
    assert not is_network_path(raw)


@pytest.mark.parametrize(("raw", "rel"), [
    ("bolum/giris", "bolum/giris"), (r"bolum\giris.tex", "bolum/giris.tex"),
    ("./a.tex", "a.tex"), ("a//b", "a/b"), (" kaynak ", "kaynak"), ("ad soyad.bib", "ad soyad.bib"),
])
def test_safe_relative_accepts_project_refs(tmp_path, raw, rel):
    assert safe_relative(tmp_path, raw) == tmp_path.joinpath(*rel.split("/"))


@pytest.mark.parametrize("raw", [
    "", "  ", "//sunucu/pay/x", r"\\sunucu\pay\x", "/etc/passwd", r"\Windows\x", "C:/x", "C:x",
    "a/../../b", "..", "a/..", "~/x", "a.tex:gizli", "http://x/y", "a\x00b", "a\nb", "NUL",
    "con.tex", "sub/aux.bib", "COM1.txt", "nul .tex",
])
def test_safe_relative_rejects(tmp_path, raw):
    assert safe_relative(tmp_path, raw) is None


# --- Markdown resimleri (G-04) --------------------------------------------------------------------

@pytest.mark.parametrize("name", ["//evil/pay/a.png", r"\\evil\pay\a.png", "%5C%5Cevil%5Cp%5Ca.png",
                                  "%2F%2Fevil%2Fp%2Fa.png", r"\\?\UNC\evil\p\a.png"])
@pytest.mark.parametrize("confine", [True, False])
def test_markdown_image_network_path_is_never_touched(tmp_path, no_network_fs, name, confine):
    resolver = AssetResolver(tmp_path, vault=tmp_path, confine=confine)
    assert resolver.resolve(name) is None
    assert not no_network_fs, no_network_fs


def test_markdown_local_images_still_resolve(tmp_path):
    (tmp_path / "resim").mkdir()
    (tmp_path / "resim" / "a.png").write_bytes(b"png")
    resolver = AssetResolver(tmp_path, confine=True)
    assert resolver.resolve("resim/a.png") == (tmp_path / "resim" / "a.png").resolve()
    assert resolver.resolve("resim%2Fa.png") == (tmp_path / "resim" / "a.png").resolve()


def test_markdown_to_html_with_network_images(tmp_path, no_network_fs):
    from toolia.convert.markdown.parser import parse_markdown

    text = ("![a](//evil/pay/a.png)\n\n![[\\\\evil\\pay\\b.png]]\n\n"
            '<img src="file:////evil/pay/c.png">\n')
    for confine in (True, False):
        parse_markdown(text, base_dir=tmp_path, vault=tmp_path, confine=confine)
    assert not no_network_fs, no_network_fs


# --- Tarayıcının file: adresleri (G-04) ---------------------------------------------------------

@pytest.mark.parametrize("url", [
    "file:////evil/pay/a.png", "file://localhost//evil/pay/a.png", "file://evil/pay/a.png",
    "file:///%5C%5Cevil%5Cpay%5Ca.png", "file://localhost/%2F%2Fevil/pay/a.png",
])
def test_file_url_to_network_path_is_remote(url, no_network_fs):
    assert browser.file_url_path(url) is None
    assert browser.is_remote_file_url(url)
    assert not no_network_fs


def test_local_file_url_is_local(tmp_path):
    url = (tmp_path / "a.png").as_uri()
    assert browser.file_url_path(url) == tmp_path / "a.png"
    assert not browser.is_remote_file_url(url)
    assert not browser.is_remote_file_url("https://x/a.png")


# --- LaTeX: ana dosya ve derleyici taraması (L-02) -----------------------------------------------

def _write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


def test_latex_scans_never_touch_network_refs(tmp_path, no_network_fs):
    _write(tmp_path, {
        "main.tex": "\\documentclass{article}\\usepackage{//evil/p/x,\\\\evil\\p\\y}"
                    "\\input{//evil/p/z}\\include{\\\\evil\\p\\w}\\begin{document}x\\end{document}",
        "diger.tex": "\\input{//evil/p/q}",
    })
    main, _ = latex.find_main(tmp_path)
    assert main.name == "main.tex"
    latex._engine_sources(main)
    assert not no_network_fs, no_network_fs


def test_latex_engine_scan_reads_only_project_files(tmp_path):
    proje = tmp_path / "proje"
    _write(tmp_path, {
        "disari.sty": "\\RequirePackage{fontspec}",  # proje dışında: okunmamalı
        "proje/main.tex": "\\documentclass{tez}\\usepackage{../disari}\\input{bolum/onsoz}"
                          "\\begin{document}x\\end{document}",
        "proje/tez.cls": r"\newcommand\sinifkomutu{}",
        "proje/bolum/onsoz.tex": "\\newcommand\\yazar{x}",
    })
    code = latex._engine_sources(proje / "main.tex")
    assert r"\sinifkomutu" in code
    assert "\\newcommand\\yazar" in code
    assert "fontspec" not in code


# --- biber .bcf (L-01) ----------------------------------------------------------------------------

BCF_HEAD = ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<bcf:controlfile version="3.10" bltxversion="3.20" '
            'xmlns:bcf="https://sourceforge.net/projects/biblatex">\n<bcf:bibdata section="0">\n')
BCF_TAIL = "\n</bcf:bibdata>\n</bcf:controlfile>\n"
DS = '<bcf:datasource type="file" datatype="bibtex" glob="false">{}</bcf:datasource>'


def _bcf(tmp_path: Path, body: str, encoding: str = "utf-8") -> Path:
    bcf = tmp_path / "main.bcf"
    bcf.write_bytes((BCF_HEAD + body + BCF_TAIL).encode(encoding))
    return bcf


def test_bcf_real_project_sources_pass(tmp_path):
    bcf = _bcf(tmp_path, DS.format("refs.bib") + DS.format("kaynak/diger.bib"))
    assert latex.unsafe_bib_sources(bcf) == []
    assert latex.unsafe_bib_sources(tmp_path / "yok.bcf") == []


@pytest.mark.parametrize("body", [
    DS.format("<![CDATA[\\\\evil\\pay\\a.bib]]>"),
    DS.format("\\\\<!--x-->evil\\pay\\a.bib"),
    '<bcf:datasource type="file" datatype="bibtex" glob="false">//evil/p/a.bib</bcf:datasource >',
    '<bcf:datasource x=">" type="file" glob="false">//evil/p/a.bib</bcf:datasource>',
    '<datasource xmlns="https://sourceforge.net/projects/biblatex" type="file">'
    "//evil/p/a.bib</datasource>",
    '<x:datasource xmlns:x="urn:baska" type="file">//evil/p/a.bib</x:datasource>',
    DS.format("&#47;&#47;evil/p/a.bib"),
    '<bcf:datasource type="file" datatype="bibtex" glob="true">*.bib</bcf:datasource>',
    '<bcf:datasource type="file" location="remote">refs.bib</bcf:datasource>',
    '<bcf:datasource type="url">refs.bib</bcf:datasource>',
    DS.format("~/gizli.bib"),
    DS.format(""),
    "<bcf:datasource",  # bozuk XML
])
def test_bcf_bypasses_are_rejected(tmp_path, body):
    assert latex.unsafe_bib_sources(_bcf(tmp_path, body))


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-32"])
def test_bcf_in_other_encodings_is_rejected(tmp_path, encoding):
    bcf = _bcf(tmp_path, DS.format("//evil/p/a.bib"), encoding)
    assert latex.unsafe_bib_sources(bcf)


def test_bcf_declared_non_utf8_and_doctype_are_rejected(tmp_path):
    bcf = tmp_path / "main.bcf"
    bcf.write_bytes(b'<?xml version="1.0" encoding="ISO-8859-1"?><a/>')
    assert latex.unsafe_bib_sources(bcf)
    bcf.write_text('<!DOCTYPE a [<!ENTITY e SYSTEM "//evil/p/x">]><a>&e;</a>', encoding="utf-8")
    assert latex.unsafe_bib_sources(bcf)


# --- bibtex .aux (L-03) ---------------------------------------------------------------------------

@pytest.mark.parametrize(("files", "bad"), [
    ({"main.aux": "\\bibstyle{plain}\\bibdata{kaynak,ek/diger}"}, []),
    ({"main.aux": "\\bibdata{kaynak,}\\@input{bolum.aux}", "bolum.aux": "\\citation{x}"}, []),
    ({"main.aux": "\\bibdata{kaynak,//evil/p/x}"}, ["//evil/p/x"]),
    ({"main.aux": "\\bibstyle{../stil}\\bibdata{a}"}, ["../stil"]),
    ({"main.aux": "\\bibdata{C:/gizli}"}, ["C:/gizli"]),
    ({"main.aux": "\\bibdata{a}\\@input{\\\\evil\\p\\x.aux}"}, ["\\\\evil\\p\\x.aux"]),
    ({"main.aux": "\\bibdata{a}\\@input{bolum/b.aux}",
      "bolum/b.aux": "\\bibdata{//evil/p/ic}"}, ["//evil/p/ic"]),
])
def test_bibtex_aux_refs(tmp_path, no_network_fs, files, bad):
    _write(tmp_path, files)
    assert latex.unsafe_bibtex_refs(tmp_path / "main.tex") == bad
    assert not no_network_fs, no_network_fs


def test_bibtex_aux_loop_and_too_many_files(tmp_path):
    _write(tmp_path, {"main.aux": "\\bibdata{a}\\@input{main.aux}"})
    assert latex.unsafe_bibtex_refs(tmp_path / "main.tex") == []  # kendini içe alan .aux
    _write(tmp_path, {f"a{i}.aux": f"\\@input{{a{i + 1}.aux}}" for i in range(300)})
    _write(tmp_path, {"main.aux": "\\bibdata{a}\\@input{a0.aux}"})
    assert latex.unsafe_bibtex_refs(tmp_path / "main.tex") == ["(çok fazla iç içe .aux)"]


# --- Klasör seçme başlangıcı (G-10) -------------------------------------------------------------

@pytest.mark.parametrize("initial", [r"\\evil\pay", "//evil/pay", r"\\?\UNC\evil\pay"])
def test_pick_folder_does_not_probe_network_start(monkeypatch, initial):
    monkeypatch.setattr(engines, "on_windows", lambda: True)
    calls = []

    def fake_run(cmd, **kw):
        calls.append((cmd, kw["env"]))
        return subprocess.CompletedProcess(cmd, 0, b"", b"")  # vazgeçildi

    monkeypatch.setattr(native.subprocess, "run", fake_run)
    assert native.pick_folder(initial, "Seç") is None
    cmd, env = calls[0]
    assert env["TOOLIA_BASLANGIC"] == ""
    script = base64.b64decode(cmd[cmd.index("-EncodedCommand") + 1]).decode("utf-16-le")
    assert "evil" not in script
