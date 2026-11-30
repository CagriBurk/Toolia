"""LaTeX UX iyileştirmeleri testleri: çevrimdışı derleme bayrağı ve hata satırı bağlamı."""

from __future__ import annotations

import os
from pathlib import Path

import pymupdf
import pytest
from typer.testing import CliRunner

from toolia import engines
from toolia.cli import app as cli_app
from toolia.convert import latex, latex_context
from toolia.errors import TooliaError
from toolia.jobs.models import TexToPdfRequest


def _fake_miktex(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "MiKTeX" / "miktex" / "bin" / "x64"
    bin_dir.mkdir(parents=True, exist_ok=True)
    for name in ("pdflatex", "xelatex", "lualatex", "kpsewhich", "miktex"):
        (bin_dir / engines._exe_name(name)).write_bytes(b"")
    return bin_dir / engines._exe_name("pdflatex")


def _fake_texlive(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "texlive" / "bin" / "x86_64-linux"
    bin_dir.mkdir(parents=True, exist_ok=True)
    p = bin_dir / engines._exe_name("pdflatex")
    p.write_bytes(b"")
    return p


# --- Çevrimdışı derleme bayrağı ----------------------------------------------------------------


def test_tex_to_pdf_request_offline_default_and_true():
    r_def = TexToPdfRequest(type="tex_to_pdf", files=["a" * 32])
    assert r_def.offline is False
    r_off = TexToPdfRequest(type="tex_to_pdf", files=["a" * 32], offline=True)
    assert r_off.offline is True


def test_miktex_offline_uses_disable_installer_and_skips_cm_super(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    proj = tmp_path / "proje"
    proj.mkdir()
    main = proj / "main.tex"
    main.write_text("\\documentclass{article}\\begin{document}x\\end{document}\n", encoding="utf-8")

    miktex = _fake_miktex(tmp_path)
    seen_cmds: list[list[str]] = []
    cm_super_called = False

    def fake_ensure_cm_super(_runner):
        nonlocal cm_super_called
        cm_super_called = True
        return []

    def fake_run_lines(cmd, **kw):
        seen_cmds.append(list(cmd))
        # Geçerli 1 sayfalık PDF üret.
        doc = pymupdf.open()
        doc.new_page()
        doc.save(proj / "main.pdf")
        doc.close()
        (proj / "main.log").write_text("This is pdfTeX\n", encoding="utf-8")
        return 0, ""

    monkeypatch.setattr(latex, "_ensure_cm_super", fake_ensure_cm_super)
    monkeypatch.setattr(latex.proc, "run_lines", fake_run_lines)

    # offline=True: --disable-installer olmalı, --enable-installer ve cm-super olmamalı.
    latex.compile_project(proj, main, tmp_path / "out_off.pdf", tex=miktex, offline=True)
    assert seen_cmds
    assert "--disable-installer" in seen_cmds[0]
    assert "--enable-installer" not in seen_cmds[0]
    assert cm_super_called is False

    # offline=False: --enable-installer olmalı ve cm-super kontrolü çağrılmalı.
    seen_cmds.clear()
    latex.compile_project(proj, main, tmp_path / "out_on.pdf", tex=miktex, offline=False)
    assert seen_cmds
    assert "--enable-installer" in seen_cmds[0]
    assert "--disable-installer" not in seen_cmds[0]
    assert cm_super_called is True


def test_texlive_ignores_installer_flags(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    proj = tmp_path / "proje"
    proj.mkdir()
    main = proj / "main.tex"
    main.write_text("\\documentclass{article}\\begin{document}x\\end{document}\n", encoding="utf-8")
    texlive = _fake_texlive(tmp_path)
    seen_cmds: list[list[str]] = []

    def fake_run_lines(cmd, **kw):
        seen_cmds.append(list(cmd))
        doc = pymupdf.open()
        doc.new_page()
        doc.save(proj / "main.pdf")
        doc.close()
        (proj / "main.log").write_text("This is pdfTeX\n", encoding="utf-8")
        return 0, ""

    monkeypatch.setattr(latex.proc, "run_lines", fake_run_lines)
    latex.compile_project(proj, main, tmp_path / "out.pdf", tex=texlive, offline=True)
    assert "--enable-installer" not in seen_cmds[0]
    assert "--disable-installer" not in seen_cmds[0]


def test_cli_latex_cevrimdisi_passes_offline_true(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    tex_file = tmp_path / "a.tex"
    tex_file.write_text(
        "\\documentclass{article}\\begin{document}x\\end{document}\n", encoding="utf-8"
    )
    cfg = tmp_path / "config.toml"
    cfg.write_text("", encoding="utf-8")
    captured: dict = {}

    fake_status = engines.EngineStatus(
        key="latex",
        name="LaTeX",
        available=True,
        needed_for="LaTeX",
        path=str(tmp_path / "pdflatex.exe"),
        version="3.14",
        optional=True,
    )
    fake_gs = engines.EngineStatus(
        key="ghostscript", name="Ghostscript", available=False, needed_for="EPS"
    )
    monkeypatch.setattr(engines, "detect_latex", lambda _s: fake_status)
    monkeypatch.setattr(engines, "detect_ghostscript", lambda _s: fake_gs)

    def fake_compile(root, main, out, **kw):
        captured.update(kw)
        return latex.TexResult(out, main.name, "pdflatex", [])

    monkeypatch.setattr(latex, "compile_project", fake_compile)
    result = CliRunner().invoke(
        cli_app, ["latex", str(tex_file), "--cevrimdisi", "--config", str(cfg)]
    )
    assert result.exit_code == 0, result.output
    assert captured.get("offline") is True


# --- Hata satırı bağlamı (latex_context) -------------------------------------------------------


def test_read_line_context_range_and_boundaries(tmp_path: Path):
    src = tmp_path / "main.tex"
    src.write_text("\n".join(f"satir {i}" for i in range(1, 11)), encoding="utf-8")

    mid = latex_context.read_line_context(tmp_path, "main.tex", 5)
    assert mid is not None
    assert [(ln.number, ln.text, ln.is_target) for ln in mid] == [
        (3, "satir 3", False),
        (4, "satir 4", False),
        (5, "satir 5", True),
        (6, "satir 6", False),
        (7, "satir 7", False),
    ]

    top = latex_context.read_line_context(tmp_path, "main.tex", 1)
    assert top is not None
    assert [ln.number for ln in top] == [1, 2, 3]
    assert top[0].is_target is True

    bottom = latex_context.read_line_context(tmp_path, "main.tex", 10)
    assert bottom is not None
    assert [ln.number for ln in bottom] == [8, 9, 10]
    assert bottom[-1].is_target is True

    # TeX EOF hatası: len(lines) + 1
    eof = latex_context.read_line_context(tmp_path, "main.tex", 11)
    assert eof is not None
    assert [ln.number for ln in eof] == [9, 10]

    assert latex_context.read_line_context(tmp_path, "main.tex", 0) is None
    assert latex_context.read_line_context(tmp_path, "main.tex", 99) is None


def test_read_line_context_truncates_long_lines_to_200_chars(tmp_path: Path):
    long_line = "A" * 350
    (tmp_path / "uzun.tex").write_text(f"ilk\n{long_line}\nson\n", encoding="utf-8")

    lines = latex_context.read_line_context(tmp_path, "uzun.tex", 2)
    assert lines is not None
    target = next(ln for ln in lines if ln.is_target)
    assert len(target.text) == 200
    assert target.text.endswith("…")


def test_extract_error_contexts_caps_at_max_10_errors(tmp_path: Path):
    body = "\n".join(f"line {i}" for i in range(1, 30))
    (tmp_path / "main.tex").write_text(body, encoding="utf-8")
    errors = [("main.tex", i, f"Hata {i}") for i in range(1, 16)]

    contexts = latex_context.extract_error_contexts(errors, tmp_path)
    assert len(contexts) == 10
    assert [c.line for c in contexts] == list(range(1, 11))


def test_read_line_context_rejects_outside_and_non_tex_paths(tmp_path: Path):
    proj = tmp_path / "proje"
    proj.mkdir()
    (proj / "main.tex").write_text("ok\n", encoding="utf-8")
    (proj / "gizli.txt").write_text("secret\n", encoding="utf-8")
    (proj / "fontspec.sty").write_text("style\n", encoding="utf-8")
    outside = tmp_path / "disari.tex"
    outside.write_text("disari gizli\n", encoding="utf-8")

    assert latex_context.read_line_context(proj, "../disari.tex", 1) is None
    assert latex_context.read_line_context(proj, str(outside), 1) is None
    assert latex_context.read_line_context(proj, "//sunucu/paylasim/a.tex", 1) is None
    assert latex_context.read_line_context(proj, "gizli.txt", 1) is None
    assert latex_context.read_line_context(proj, "fontspec.sty", 1) is None
    assert latex_context.read_line_context(proj, "main.tex\x00.tex", 1) is None
    assert latex_context.read_line_context(proj, "yok.tex", 1) is None

    # Simgesel bağlantı proje dışına çıkıyorsa reddedilmeli (Windows'ta izin yoksa atlanır).
    link = proj / "bag.tex"
    try:
        os.symlink(outside, link)
    except OSError:
        return
    assert latex_context.read_line_context(proj, "bag.tex", 1) is None


def test_compile_project_includes_source_context_on_fatal_and_partial_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    proj = tmp_path / "proje"
    proj.mkdir()
    main = proj / "main.tex"
    main.write_text(
        "\\documentclass{article}\n"
        "\\begin{document}\n"
        "Birinci satir\n"
        "Hatali \\bilinmeyen komut\n"
        "Sonraki satir\n"
        "\\end{document}\n",
        encoding="utf-8",
    )
    miktex = _fake_miktex(tmp_path)
    monkeypatch.setattr(latex, "_ensure_cm_super", lambda _r: [])

    # 1. Ölümcül hata (PDF çıkmaz): TooliaError içinde kaynak satır bağlamı olmalı.
    def fake_fatal(_cmd, **kw):
        (proj / "main.log").write_text(
            "./main.tex:4: Undefined control sequence.\n"
            "l.4 Hatali \\bilinmeyen\n",
            encoding="utf-8",
        )
        return 1, ""

    monkeypatch.setattr(latex.proc, "run_lines", fake_fatal)
    with pytest.raises(TooliaError) as exc_info:
        latex.compile_project(proj, main, tmp_path / "fatal.pdf", tex=miktex, offline=True)
    err_text = str(exc_info.value)
    assert "Kaynak bağlamı (main.tex, satır 4):" in err_text
    assert "> 4 | Hatali \\bilinmeyen komut" in err_text
    assert "  2 | \\begin{document}" in err_text
    assert "  6 | \\end{document}" in err_text

    # 2. Hata olsa da PDF çıktı: uyarılar içinde kaynak satır bağlamı olmalı.
    def fake_partial(_cmd, **kw):
        doc = pymupdf.open()
        doc.new_page()
        doc.save(proj / "main.pdf")
        doc.close()
        (proj / "main.log").write_text(
            "./main.tex:4: Undefined control sequence.\n"
            "l.4 Hatali \\bilinmeyen\n",
            encoding="utf-8",
        )
        return 1, ""

    monkeypatch.setattr(latex.proc, "run_lines", fake_partial)
    res = latex.compile_project(proj, main, tmp_path / "ok.pdf", tex=miktex, offline=True)
    ctx_warnings = [w for w in res.warnings if w.startswith("Kaynak bağlamı (main.tex, satır 4):")]
    assert len(ctx_warnings) == 1
    assert "> 4 | Hatali \\bilinmeyen komut" in ctx_warnings[0]
