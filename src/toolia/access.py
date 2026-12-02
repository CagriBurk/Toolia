"""Kim neyi görür (GUVENLIK_PLANI.md, adım 5).

Bu bilgisayar her şeyi görür. Telefon modunda eşleşmiş bir cihaz yalnızca kendi yüklediği
dosyaları, onlardan üretilen çıktıları, kendi imzalarını, şablonlarını ve işlerini görür; Obsidian
kasası ona kapalıdır. Böylece Wi-Fi'de ele geçirilen bir cihaz oturumu bu bilgisayardaki
belgeleri açamaz.

İsteğin sahibi `SessionGuard` tarafından bağlam değişkenine yazılır; FastAPI eşzamanlı uçları
iş parçacığı havuzunda çalıştırırken bağlamı taşır. İşler kendi iş parçacığında, işi başlatanın
kimliğiyle çalışır (`JobManager._run`). Bağlam yoksa (komut satırı, temizlik, testler) erişim
tamdır.
"""

from __future__ import annotations

import contextlib
import getpass
import re
import tempfile
from collections.abc import Iterator
from contextvars import ContextVar
from pathlib import Path

# None: bu bilgisayar (her şeyi görür). Metin: eşleşmiş cihazın kimliği.
_owner: ContextVar[str | None] = ContextVar("toolia_sahip", default=None)


def current() -> str | None:
    return _owner.get()


def is_device() -> bool:
    return _owner.get() is not None


def can_see(owner: str | None) -> bool:
    """Şu anki istek sahibi `owner`'a ait bir şeyi görebilir mi?"""
    viewer = _owner.get()
    return viewer is None or viewer == owner


# Cihaza giden iletide bilgisayarın yolları ve kullanıcı adı gösterilmez (K10, D-01). Uygulama
# açılışta veri ve kasa klasörünü ekler (`register_host_paths`).
_host_paths: set[str] = set()
_PROFILE = re.compile(r"(?i)\b[a-z]:[\\/]+(?:users|documents and settings)[\\/]+[^\\/\s\"'|<>]+"
                      r"|(?<![\w.])/(?:home|Users)/[^/\s\"'|<>]+")
HIDDEN = "…"


def register_host_paths(*paths: object) -> None:
    for p in paths:
        if p:
            _host_paths.add(str(p))


def _secrets() -> list[str]:
    names = {str(Path.home()), tempfile.gettempdir(), *_host_paths}
    out = {v for n in names for v in (n, n.replace("\\", "/"))}
    with contextlib.suppress(Exception):
        out.add(getpass.getuser())
    out.add(Path.home().name)
    return sorted((s for s in out if len(s) >= 3), key=len, reverse=True)


def redact(text: str) -> str:
    """İstek eşleşmiş cihazdansa `text`'teki bilgisayar yollarını ve kullanıcı adını gizler;
    bu bilgisayara olduğu gibi döner."""
    if not text or not is_device():
        return text
    for secret in _secrets():
        text = re.sub(re.escape(secret), HIDDEN, text, flags=re.IGNORECASE)
    return _PROFILE.sub(HIDDEN, text)


@contextlib.contextmanager
def acting_as(owner: str | None) -> Iterator[None]:
    token = _owner.set(owner)
    try:
        yield
    finally:
        _owner.reset(token)
