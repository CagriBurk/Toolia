"""Geçici klasörler: silinemeyen klasör günlüğe yazılır, eski artıklar açılışta temizlenir.

`ignore_cleanup_errors=True` silinemeyen klasörü (şifresi çözülmüş PDF kopyası olabilir)
sessizce %TEMP%'te bırakıyordu (2026-12-04).
"""

from __future__ import annotations

import logging
import os
import tempfile
import time
from pathlib import Path

import pytest

from toolia import tempdirs

DAY = 24 * 3600


@pytest.fixture
def fake_temp(tmp_path, monkeypatch):
    base = tmp_path / "temp"
    base.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(base))
    return base


def _old(path: Path, age: float = 2 * DAY) -> Path:
    t = time.time() - age
    os.utime(path, (t, t))
    return path


def test_temp_dir_is_removed_and_failure_is_logged(fake_temp, monkeypatch, caplog):
    with tempdirs.temp_dir("pa-is-") as tmp:
        assert Path(tmp).parent == fake_temp and Path(tmp).name.startswith("pa-is-")
        (Path(tmp) / "a.pdf").write_bytes(b"x")
    assert not Path(tmp).exists()

    monkeypatch.setattr(tempfile.TemporaryDirectory, "cleanup", lambda self: None)
    with caplog.at_level(logging.WARNING, logger="toolia"), \
            tempdirs.temp_dir("pa-ocr-") as tmp:
        pass
    msgs = [r.getMessage() for r in caplog.records if r.name.startswith("toolia")]
    assert any(Path(tmp).name in m for m in msgs), msgs
    assert not any(str(fake_temp) in m for m in msgs)  # tam yol (kullanıcı adı) yazılmaz


def test_sweep_removes_only_our_stale_dirs(fake_temp):
    stale = [_old(Path(tempfile.mkdtemp(prefix=p))) for p in
             ("pa-is-", "pa-ocr-", "pa-sik-", "pa-lo-", "pa-lo-profil-", "pa-txt-")]
    for d in stale:
        (d / "cozulmus.pdf").write_bytes(b"gizli")
        _old(d)
    fresh = Path(tempfile.mkdtemp(prefix="pa-is-"))
    foreign = _old(Path(tempfile.mkdtemp(prefix="baska-")))
    foreign_pa = _old(Path(tempfile.mkdtemp(prefix="pa-baska-")))
    our_file = fake_temp / "pa-is-dosya"
    our_file.write_bytes(b"x")
    _old(our_file)

    assert tempdirs.sweep_stale() == len(stale)
    assert not any(d.exists() for d in stale)
    assert fresh.exists() and foreign.exists() and foreign_pa.exists() and our_file.exists()


def test_sweep_never_follows_links(fake_temp, tmp_path):
    outside = tmp_path / "disari"
    outside.mkdir()
    (outside / "kullanici.txt").write_bytes(b"onemli")
    link = fake_temp / "pa-is-bag"
    try:
        import _winapi

        _winapi.CreateJunction(str(outside), str(link))
    except (ImportError, OSError):
        try:
            os.symlink(outside, link, target_is_directory=True)
        except OSError:
            pytest.skip("bağ oluşturulamadı")
    tempdirs.sweep_stale(max_age=0)  # yaşı ne olursa olsun bağın içine girilmez
    assert (outside / "kullanici.txt").read_bytes() == b"onemli"


def test_sweep_survives_unreadable_temp(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "yok"))
    assert tempdirs.sweep_stale() == 0
