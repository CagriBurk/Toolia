"""Markdown baskısı için boş bekleyen yedek tarayıcı: her belge yine kendi tarayıcısında basılır."""

from __future__ import annotations

import time
from pathlib import Path

import psutil
import pytest

from toolia import engines
from toolia.convert import browser
from toolia.jobs import manager as manager_module
from toolia.jobs.manager import JobManager
from toolia.jobs.models import MdToPdfRequest
from toolia.settings import Settings
from toolia.storage import FileStore

BROWSER = engines.detect_browser(Settings()).path
pytestmark = pytest.mark.skipif(not BROWSER, reason="Tarayıcı yok")


def _alive(marker: str) -> bool:
    for p in psutil.process_iter(["cmdline"]):
        if marker in " ".join(p.info["cmdline"] or []):
            return True
    return False


def _wait(cond, timeout: float = 15) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


@pytest.fixture
def no_spare():
    yield
    browser.drop_spare()


def test_spare_is_handed_out_once(no_spare):
    browser.prepare_spare(BROWSER)
    spare = browser._idle.spare._marker
    with browser.OfflineBrowser(BROWSER) as first:
        assert first._marker == spare and first.browser.is_connected()
    assert not _alive(spare)  # belge görmüş tarayıcı kapanır, geri konmaz
    with browser.OfflineBrowser(BROWSER) as second:
        assert second._marker != spare


def test_dead_spare_is_replaced(no_spare):
    from toolia import proc

    browser.prepare_spare(BROWSER)
    spare = browser._idle.spare._marker
    proc.kill_marked(spare)
    with browser.OfflineBrowser(BROWSER) as ob:
        assert ob._marker != spare and ob.browser.is_connected()


@pytest.fixture
def jobs(tmp_path: Path, settings, monkeypatch):
    made: list[str] = []
    real = browser.OfflineBrowser._launch

    def launch(self):
        real(self)
        made.append(self._marker)

    monkeypatch.setattr(browser.OfflineBrowser, "_launch", launch)
    settings.ensure_dirs()
    m = JobManager(FileStore(settings.files_dir), settings)
    yield m, made
    m.shutdown()
    assert _wait(lambda: not any(_alive(x) for x in made)), "öksüz tarayıcı kaldı"


def _print(m: JobManager) -> None:
    job = m.submit(MdToPdfRequest(type="md_to_pdf", text="# Not\n\n$x^2$"))
    assert m.wait(job.id, 60).status == "bitti", job.error


def test_next_print_uses_the_spare_and_idle_one_is_closed(jobs, monkeypatch):
    m, made = jobs
    monkeypatch.setattr(manager_module, "SPARE_IDLE_S", 3)
    _print(m)
    assert _wait(lambda: len(made) == 2)  # ilk iş + ondan sonra açılan yedek
    _print(m)
    assert _wait(lambda: len(made) == 3)  # ikinci iş yedeği kullandı, yerine yenisi açıldı
    assert _wait(lambda: not any(_alive(x) for x in made)), "boşta kalan yedek kapanmadı"


def test_warming_up_makes_first_print_fast(jobs):
    m, made = jobs
    m.warm_browser()
    m.warm_browser()
    assert _wait(lambda: len(made) == 1)
    _print(m)
    assert _wait(lambda: len(made) == 2)  # baskı hazır olanı aldı; ikincisi sıradaki için
    assert not _alive(made[0])
