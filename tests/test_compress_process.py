"""Sıkıştırma ayrı süreçte. MuPDF'in `rewrite_images` çağrısı GIL'i bırakmaz: sunucunun içinde
çalışınca büyük dosyada bütün sunucu (arayüz, ilerleme, iptal) çağrı bitene kadar donuyordu
(ölçüldü: 63 MB taramada 8,5 sn'nin 8,5 sn'si)."""

from __future__ import annotations

import contextlib
import json
import time
from pathlib import Path

import pymupdf
import pytest

from tests.fixtures import make_fixtures as fx
from toolia import proc
from toolia.core import compress
from toolia.errors import TooliaError


@pytest.fixture
def spawned(monkeypatch):
    """Açılan alt süreçler: (argümanlar, seçenekler, süreç). Süreçler gerçekten çalışır."""
    calls = []
    real = proc.spawn

    @contextlib.contextmanager
    def spy(args, **kwargs):
        with real(args, **kwargs) as child:
            calls.append((list(args), kwargs, child))
            yield child

    monkeypatch.setattr(proc, "spawn", spy)
    return calls


def test_heavy_work_is_not_done_in_this_process(tmp_path: Path, monkeypatch):
    def frozen(*args, **kwargs):
        raise AssertionError("sıkıştırma sunucunun sürecinde çalıştı")

    monkeypatch.setattr(pymupdf.Document, "rewrite_images", frozen)
    monkeypatch.setattr(pymupdf.Document, "subset_fonts", frozen)
    src = fx.scanned_turkish(tmp_path / "s.pdf", pages=1, dpi=200)
    r = compress.compress(src, tmp_path / "o.pdf", "dengeli")
    assert r.after < r.before and not r.kept_original
    with pymupdf.open(r.output) as doc:
        assert doc.page_count == 1


def test_cancel_kills_the_child_at_once(tmp_path: Path, spawned):
    src = fx.scanned_turkish(tmp_path / "s.pdf", pages=1, dpi=200)
    started = time.monotonic()
    with proc.cancel_scope(lambda: bool(spawned)), pytest.raises(proc.Cancelled):
        compress.compress(src, tmp_path / "o.pdf", "dengeli")
    assert time.monotonic() - started < 10
    assert len(spawned) == 1 and spawned[0][2].poll() is not None
    assert not (tmp_path / "o.pdf").exists()


def test_password_and_secrets_stay_out_of_command_line_and_environment(
        tmp_path: Path, spawned, monkeypatch):
    """Komut satırını ve ortamı aynı bilgisayardaki başka süreçler okuyabilir (K3, K10)."""
    from toolia.core import security

    monkeypatch.setenv("TOOLIA_TEST_SECRET", "gizli-deger")
    plain = fx.scanned_turkish(tmp_path / "s.pdf", pages=1, dpi=200)
    security.encrypt(plain, tmp_path / "e.pdf", "parola-9137")
    r = compress.compress(tmp_path / "e.pdf", tmp_path / "o.pdf", "dengeli",
                          password="parola-9137")
    assert r.after < r.before
    args, kwargs, _child = spawned[0]
    assert "parola-9137" not in json.dumps(args)
    env = json.dumps(kwargs["env"])
    assert "parola-9137" not in env and "gizli-deger" not in env
    assert Path(kwargs["cwd"]) != Path.cwd() and "-P" in args


def test_dead_child_is_a_readable_error(tmp_path: Path, monkeypatch):
    """MuPDF bozuk bir belgede süreci çökertirse sunucu ayakta kalır, iş anlaşılır hata alır."""
    real = proc.spawn

    @contextlib.contextmanager
    def dies(args, **kwargs):
        with real(args, **kwargs) as child:
            child.kill()
            yield child

    monkeypatch.setattr(proc, "spawn", dies)
    src = fx.numbered(tmp_path / "n.pdf", 2)
    with pytest.raises(TooliaError, match="Onar"):
        compress.compress(src, tmp_path / "o.pdf", "dengeli")
    assert not (tmp_path / "o.pdf").exists()


def test_compress_has_time_limit(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(compress, "BASE_TIMEOUT_S", 0, raising=False)
    monkeypatch.setattr(compress, "MB_TIMEOUT_S", 0, raising=False)
    src = fx.numbered(tmp_path / "n.pdf", 2)
    with pytest.raises(TooliaError, match="uzun sürdü"):
        compress.compress(src, tmp_path / "o.pdf", "dengeli")


def test_run_lines_feeds_stdin():
    import sys

    lines: list[str] = []
    code, _ = proc.run_lines([sys.executable, "-c", "print(input()[::-1])"], timeout=30,
                             on_line=lines.append, stdin_data=b"abc\n")
    assert code == 0 and lines == ["cba"]
