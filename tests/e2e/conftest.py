"""Uçtan uca testlerin ön koşulları.

Derlenmiş arayüz (`web/dist`) kaynaktan eskiyse testler eski arayüzü sınayıp sahte yeşil
verirdi (2026-12-05: yerelde geçen iki test CI'da düştü). Tam takımdan önce
`npm --prefix web run build`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from toolia.api.app import WEB_DIST

WEB = Path(__file__).resolve().parents[2] / "web"
SOURCES = ("src", "public", "index.html", "package.json", "vite.config.ts")


def _newest_source() -> tuple[float, Path | None]:
    newest, path = 0.0, None
    for name in SOURCES:
        root = WEB / name
        files = [root] if root.is_file() else root.rglob("*") if root.is_dir() else []
        for f in files:
            if f.is_file() and (m := f.stat().st_mtime) > newest:
                newest, path = m, f
    return newest, path


@pytest.fixture(scope="session", autouse=True)
def _built_ui_is_fresh():
    index = WEB_DIST / "index.html"
    if not index.is_file():
        return  # test_ui.py bunu atlar (ya da CI'da toplama hatası verir)
    newest, path = _newest_source()
    if newest > index.stat().st_mtime:
        pytest.fail(f"Derlenmiş arayüz kaynaktan eski ({path} daha yeni): önce "
                    "`npm --prefix web run build`; yoksa e2e eski arayüzü sınar.", pytrace=False)
