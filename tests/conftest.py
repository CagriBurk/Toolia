import os
import sys
from pathlib import Path

import pytest

from toolia.settings import Settings


def pytest_configure(config) -> None:
    config.addinivalue_line(
        "markers", "gercek_soket: süreç sahibi denetimi taklit edilmez (gerçek soket açan test)")


_REAL_LOCALAPPDATA = os.environ.get("LOCALAPPDATA")


@pytest.fixture(scope="session")
def _test_data_base(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("veri-tabani")


@pytest.fixture(autouse=True)
def _isolated_data_dir(monkeypatch, _test_data_base):
    """Testler gerçek veri klasörüne (belgeler, ayarlar, imzalar) dokunamaz: varsayılan veri
    klasörü oturumun geçici klasörüdür. `LOCALAPPDATA` değiştirilmez (MiKTeX ve motor tespiti
    ona bakar); yalnız Toolia'nın veri tabanı yamalanır. Test `LOCALAPPDATA`'yı kendisi başka bir
    yere çevirirse o geçerlidir (kurulum testleri)."""
    from toolia import settings

    def data_base() -> Path:
        current = os.environ.get("LOCALAPPDATA")
        if current and current != _REAL_LOCALAPPDATA:
            return Path(current)
        return _test_data_base

    monkeypatch.setattr(settings, "_data_base", data_base)


@pytest.fixture(autouse=True)
def _no_spare_browser(request, monkeypatch):
    """Önizleme ve baskı arkada yedek tarayıcı açar; yüzlerce testte boşuna Edge açılmasın.
    Uçtan uca testler ve yedeğin kendi testleri gerçeğiyle çalışır."""
    if "e2e" in request.path.parts or request.path.name == "test_yedek_tarayici.py":
        return
    from toolia.jobs import JobManager

    monkeypatch.setattr(JobManager, "warm_browser", lambda self: None)


@pytest.fixture(autouse=True)
def _fresh_engine_versions():
    """Motor sürümleri süreç boyunca hatırlanır; bir testin sahte motoru ötekine kalmasın."""
    from toolia import engines

    engines._version_cache.clear()


@pytest.fixture(autouse=True)
def _loopback_peer(request, monkeypatch):
    """TestClient gerçek soket açmaz: `client=("127.0.0.1", 5000)` bağlantı tablosunda yoktur ve
    üretimde (kapalı başarısız) reddedilir. Testlerde bu bilgisayarın kullanıcısı sayılır; port 0
    (sahte `X-Forwarded-For` sonucu) yine reddedilir. Gerçek denetim: `gercek_soket` işaretli
    testler (test_guvenlik_yerel.py)."""
    if "gercek_soket" in request.keywords:
        return
    from toolia import native

    monkeypatch.setattr(native, "loopback_peer_is_same_user", lambda ip, port: port > 0)


@pytest.fixture(autouse=True)
def _browser_origin(monkeypatch):
    """Tarayıcı GET/HEAD dışındaki her isteğe sayfanın kökenini (Origin) koyar; TestClient
    koymaz ve sunucu Origin'siz değiştiren isteği reddeder. İstemci kendi kökenini gönderir;
    test başka bir değer isterse `headers={"Origin": ...}` ile ezer ("" = başlık yok)."""
    from starlette.testclient import TestClient

    original = TestClient.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.headers.setdefault("origin", str(self.base_url).rstrip("/"))

    monkeypatch.setattr(TestClient, "__init__", init)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    # TestClient "testserver" Host başlığıyla istek atar.
    return Settings(
        data_dir=tmp_path / "data",
        allowed_hosts=["127.0.0.1", "localhost", "testserver"],
    )


def _annotate(nodeid: str, text: str) -> None:
    """CI'da başarısızlık GitHub "annotation" olarak da yazılır: iş günlükleri kimlik ister,
    açıklamalar kimliksiz okunabilir (check-runs/{id}/annotations). Özellik değerinde `:` ve `,`
    kaçırılmalı (test kimliğindeki `::` komutu bölerdi)."""

    def esc(v: str, prop: bool = False) -> str:
        v = v.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
        return v.replace(":", "%3A").replace(",", "%2C") if prop else v

    # Başta satır sonu: pytest ilerleme satırı ("....F") satır sonu olmadan biter; komut satır
    # başında olmalı, yoksa GitHub tanımaz. Windows çalıştırıcısında konsol cp1252: "ı", "ş"
    # yazılamaz ve hata pytest'in kendisini (INTERNALERROR) durdururdu; UTF-8 bayt yazılır.
    line = f"\n::error title={esc(nodeid, True)}::{esc(text[-1500:])}\n"
    out = sys.__stdout__
    out.flush()
    if hasattr(out, "buffer"):
        out.buffer.write(line.encode("utf-8", "replace"))
        out.buffer.flush()
    else:
        out.write(line)
        out.flush()


_annotated = [0]
_failed: set[str] = set()


def pytest_runtest_logreport(report):
    # İlk 8 hata ayrıntılı; GitHub'ın 10'luk sınırında sondaki özete de yer kalsın.
    if not os.environ.get("GITHUB_ACTIONS") or _annotated[0] >= 8:
        return
    if report.failed:
        _annotated[0] += 1
        _failed.add(report.nodeid)
        _annotate(report.nodeid, str(report.longrepr))
    elif report.when == "teardown" and report.nodeid in _failed and report.capstdout.strip():
        # Düşen testin yazdıkları (e2e: tarayıcı sürümü, konsol ve sayfa hataları teardown'da
        # basılır). Hata izinde yoktur; günlükler kimlik ister, açıklamalar istemez.
        _annotated[0] += 1
        _annotate(f"{report.nodeid} (çıktı)", report.capstdout)


def pytest_terminal_summary(terminalreporter):
    """GitHub bir adımda en fazla 10 hata açıklaması gösterir: düşen testlerin hepsi tek bir
    açıklamada da listelenir."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    failed = [r.nodeid for key in ("failed", "error") for r in terminalreporter.stats.get(key, [])]
    if failed:
        _annotate(f"{len(failed)} test düştü", "\n".join(failed))


def pytest_collectreport(report):
    if os.environ.get("GITHUB_ACTIONS") and report.failed:
        _annotate(report.nodeid or "toplama", str(report.longrepr))
