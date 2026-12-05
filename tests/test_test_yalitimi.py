"""Testler gerçek veri klasörüne (`%LOCALAPPDATA%\\Toolia`, Linux'ta `~/.local/share/Toolia`)
dokunamaz: `Settings()` varsayılanı, ayar dosyası araması ve kaldırmadaki "varsayılan veri
klasörü" denetimi oturumun geçici klasörünü gösterir (`conftest._isolated_data_dir`). Testin
kendisi `LOCALAPPDATA`'yı değiştirirse o değer geçerlidir (kurulum testleri)."""

from __future__ import annotations

import os
from pathlib import Path

from toolia import settings
from toolia.settings import Settings, default_data_dir

REAL_BASE = Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share"))


def test_default_data_dir_is_not_the_real_one():
    real = (REAL_BASE / settings.DATA_DIR_NAME).resolve()
    assert default_data_dir().resolve() != real
    assert Settings().data_dir.resolve() != real
    assert all(not p.resolve().is_relative_to(real) for p in settings._candidate_config_files()
               if os.environ.get("TOOLIA_CONFIG") is None)


def test_test_can_still_point_localappdata_elsewhere(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert default_data_dir() == tmp_path / settings.DATA_DIR_NAME
