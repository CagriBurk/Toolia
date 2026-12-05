"""LaTeX: günlükteki yollar, çevrimdışı MiKTeX araçları ve hata bağlamı okuyucusu (2026-12-04).

Ağ yolu testleri `tests/test_safepath.py::no_network_fs` casusunu kullanır: ağ yoluna dosya
sistemi çağrısı yapılırsa kaydeder ve durdurur, gerçek SMB isteği çıkmaz (K1, K12).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.test_safepath import no_network_fs  # noqa: F401  (fikstür)
from toolia.convert import latex, latex_context

# --- K1: günlükteki ağ yolu çözülmez ------------------------------------------------------------


@pytest.mark.parametrize("ref", [
    "//192.0.2.1/s/x.tex", r"\\192.0.2.1\s\x.tex", r"\\?\UNC\192.0.2.1\s\x.tex",
])
def test_parse_errors_never_touch_network_paths_from_log(tmp_path, no_network_fs, ref):  # noqa: F811
    """Belge `\\immediate\\write-1{//sunucu/s/x.tex:1: e}` ile günlüğe ağ yolu yazabilir;
    `_relative` eskiden bunu `resolve()` ediyordu (Windows'ta SMB + NTLM özeti)."""
    log = f"{ref}:1: Undefined control sequence.\nl.1 \\foo\n"
    errors = latex.parse_errors(log, tmp_path)
    assert not no_network_fs, no_network_fs
    assert errors and errors[0].line == 1
    assert "192.0.2.1" not in (errors[0].file or "")


def test_parse_errors_still_shortens_project_and_package_paths(tmp_path):
    (tmp_path / "bolum").mkdir()
    log = (f"{tmp_path.as_posix()}/main.tex:2: Undefined control sequence.\n"
           "./bolum/giris.tex:3: Undefined control sequence.\n"
           "C:/Program Files/MiKTeX/tex/latex/x/x.sty:4: Undefined control sequence.\n")
    assert [e.file for e in latex.parse_errors(log, tmp_path)] == [
        "main.tex", "bolum/giris.tex", "x.sty"]


# --- K6/K9: çevrimdışı modda MiKTeX araçları paket kurmaz -----------------------------------------
# Kanıt (2026-12-04, MiKTeX 26.5): makeindex `--miktex-disable-installer`ı kabul eder (tanımsız
# `--miktex-x` reddedilir), bibtex ve kpsewhich de; xdvipdfmx tanımadığı seçeneği yok sayar.


def _runner(tmp_path, monkeypatch, *, miktex: bool, offline: bool):
    monkeypatch.setattr(latex.engines, "is_miktex", lambda _t: miktex)
    runner = latex._Runner(tmp_path / "bin" / "pdflatex.exe", tmp_path, lambda f, m: None,
                           offline=offline)
    seen: list[list[str]] = []
    monkeypatch.setattr(latex.proc, "run_lines",
                        lambda cmd, **kw: seen.append(cmd) or (0, ""))
    return runner, seen


@pytest.mark.parametrize("tool", ["bibtex", "makeindex", "xdvipdfmx"])
def test_offline_miktex_tools_get_disable_installer(tmp_path, monkeypatch, tool):
    runner, seen = _runner(tmp_path, monkeypatch, miktex=True, offline=True)
    runner.run(tmp_path / "bin" / f"{tool}.exe", ["main"], tool)
    assert seen[0][1] == "--miktex-disable-installer"
    assert seen[0][-1] == "main"


@pytest.mark.parametrize(("miktex", "offline", "tool"), [
    (True, False, "makeindex"),  # çevrimiçi: davranış değişmez
    (False, True, "makeindex"),  # TeX Live bu seçeneği tanımaz
    (True, True, "biber"),       # biber MiKTeX programı değil
])
def test_installer_option_only_for_offline_miktex_tools(tmp_path, monkeypatch, miktex, offline,
                                                        tool):
    runner, seen = _runner(tmp_path, monkeypatch, miktex=miktex, offline=offline)
    runner.run(tmp_path / "bin" / f"{tool}.exe", ["main"], tool)
    assert seen[0][1:] == ["main"]


def test_offline_miktex_engine_keeps_its_own_option(tmp_path, monkeypatch):
    runner, seen = _runner(tmp_path, monkeypatch, miktex=True, offline=True)
    runner.tex(tmp_path / "bin" / "pdflatex.exe", tmp_path / "main.tex")
    assert "--disable-installer" in seen[0]
    assert "--miktex-disable-installer" not in seen[0]


# --- hata bağlamı okuyucusu: safepath ile ---------------------------------------------------------


@pytest.mark.parametrize("ref", [
    "//192.0.2.1/s/x.tex", r"\\192.0.2.1\s\x.tex", r"\\?\UNC\192.0.2.1\s\x.tex",
    r"\\.\192.0.2.1\x.tex", r"/\192.0.2.1\s\x.tex",
])
def test_error_context_never_touches_network_paths(tmp_path, no_network_fs, ref):  # noqa: F811
    assert latex_context.read_line_context(tmp_path, ref, 1) is None
    assert not no_network_fs, no_network_fs


@pytest.mark.parametrize("ref", ["C:x.tex", "~/x.tex", "con.tex", "bolum/nul.tex", "a/../a.tex"])
def test_error_context_rejects_non_project_refs(tmp_path, ref):
    (tmp_path / "a.tex").write_text("x\n", encoding="utf-8")
    assert latex_context.read_line_context(tmp_path, ref, 1) is None


def test_error_context_rejects_absolute_paths_even_inside_project(tmp_path):
    """Günlükteki tam yol `_relative` ile zaten göreliye çevrilir; okuyucu yalnız göreli
    başvuruyu kabul eder (safe_relative)."""
    (tmp_path / "a.tex").write_text("x\n", encoding="utf-8")
    assert latex_context.read_line_context(tmp_path, "a.tex", 1) is not None
    assert latex_context.read_line_context(tmp_path, str(tmp_path / "a.tex"), 1) is None


def test_error_context_rejects_symlinked_folder_inside_project(tmp_path):
    proj = tmp_path / "proje"
    (proj / "gercek").mkdir(parents=True)
    (proj / "gercek" / "a.tex").write_text("gizli\n", encoding="utf-8")
    try:
        os.symlink(proj / "gercek", proj / "bag", target_is_directory=True)
    except OSError:
        pytest.skip("sembolik bağ oluşturulamadı (Windows izni)")
    assert latex_context.read_line_context(proj, "gercek/a.tex", 1) is not None
    assert latex_context.read_line_context(proj, "bag/a.tex", 1) is None


@pytest.mark.skipif(os.name != "nt", reason="NTFS bağlantı noktası yalnız Windows'ta")
def test_error_context_rejects_junction_leading_outside(tmp_path):
    """Bağlantı noktası (junction) `is_symlink()`'e görünmez; `resolve()` sonrası proje dışı
    denetimi onu yakalar."""
    import _winapi

    proj = tmp_path / "proje"
    proj.mkdir()
    (tmp_path / "disari").mkdir()
    (tmp_path / "disari" / "a.tex").write_text("gizli\n", encoding="utf-8")
    _winapi.CreateJunction(str(tmp_path / "disari"), str(proj / "bag"))
    assert latex_context.read_line_context(proj, "bag/a.tex", 1) is None


def test_error_context_counts_lines_like_tex(tmp_path):
    """TeX yalnız \\n ve \\r'yi satır sonu sayar; `splitlines()` form feed (\\x0c), \\x1c-\\x1e,
    \\x85 ve \\u2028'de de bölüyor, bağlam yanlış satırı gösteriyordu."""
    (tmp_path / "a.tex").write_text(
        "bir\x0ciki\nuc\x85dort\u2028bes\r\nalti\rhata\n", encoding="utf-8", newline="")
    lines = latex_context.read_line_context(Path(tmp_path), "a.tex", 4, radius=0)
    assert lines is not None and lines[0].text == "hata"
    first = latex_context.read_line_context(Path(tmp_path), "a.tex", 1, radius=0)
    assert first is not None and first[0].text == "bir\x0ciki"
