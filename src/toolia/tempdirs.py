"""İş ve motor çağrıları için geçici klasörler; silinemeyen artıkların izlenmesi ve temizliği.

`tempfile.TemporaryDirectory(ignore_cleanup_errors=True)` silinemeyen klasörü (açık kalmış bir
motor dosyası, virüs tarayıcısı kilidi) sessizce `%TEMP%`'te bırakır; içinde şifresi çözülmüş
PDF kopyası olabilir. Burada bırakılan klasör günlüğe yazılır ve sunucu açılışında (ve düzenli
temizlikte) bir günden eski artıklar silinir.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import stat
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

log = logging.getLogger("toolia.tempdirs")

# Bu önekler yalnız Toolia'nın `temp_dir` ile açtığı klasörlerdir (pa-lo-profil- de pa-lo-).
PREFIXES = ("pa-is-", "pa-ocr-", "pa-sik-", "pa-lo-", "pa-txt-")
STALE_AFTER_S = 24 * 3600
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


@contextlib.contextmanager
def temp_dir(prefix: str, dir: str | Path | None = None) -> Iterator[str]:  # noqa: A002
    """`tempfile.TemporaryDirectory` gibi; silinemeyen klasör sessiz kalmaz, günlüğe yazılır
    (yalnız klasör adı: tam yol kullanıcı adını içerir)."""
    if prefix not in PREFIXES and not prefix.startswith(PREFIXES):
        raise ValueError(f"Bilinmeyen geçici klasör öneki: {prefix}")
    holder = tempfile.TemporaryDirectory(prefix=prefix, dir=dir, ignore_cleanup_errors=True)
    try:
        yield holder.name
    finally:
        holder.cleanup()
        if os.path.lexists(holder.name):
            log.warning("Geçici klasör silinemedi (sonraki temizlikte yeniden denenecek): %s",
                        os.path.basename(holder.name))


def _is_plain_dir(entry: os.DirEntry) -> bool:
    """Bağ (sembolik bağ, junction) olmayan gerçek klasör mü? Okunamazsa hayır (K4)."""
    try:
        st = entry.stat(follow_symlinks=False)
    except OSError:
        return False
    if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode):
        return False
    return not getattr(st, "st_file_attributes", 0) & _REPARSE_POINT


def sweep_stale(max_age: float = STALE_AFTER_S) -> int:
    """`tempfile.gettempdir()` içindeki, Toolia önekli ve `max_age` saniyeden eski klasörleri
    siler; silineni sayar. Yalnız doğrudan alt klasörlere bakar, hiçbir bağı izlemez; okunamayan
    ya da yaşı bilinemeyen girdiye dokunmaz."""
    base = tempfile.gettempdir()
    limit = time.time() - max_age
    removed = 0
    try:
        entries = list(os.scandir(base))
    except OSError:
        return 0
    for entry in entries:
        if not entry.name.startswith(PREFIXES) or not _is_plain_dir(entry):
            continue
        try:
            if entry.stat(follow_symlinks=False).st_mtime > limit:
                continue
        except OSError:
            continue
        # rmtree iç bağları izlemez (Windows'ta junction dahil); en üstteki bağ yukarıda elendi.
        shutil.rmtree(entry.path, ignore_errors=True)
        if os.path.lexists(entry.path):
            log.warning("Eski geçici klasör silinemedi: %s", entry.name)
        else:
            removed += 1
    if removed:
        log.info("Geçici klasör temizliği: %d eski klasör silindi", removed)
    return removed
