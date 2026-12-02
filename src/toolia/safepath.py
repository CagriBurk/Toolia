"""Güvenilmeyen yol başvuruları için, dosya sistemine DOKUNMADAN yapılan denetimler.

Windows'ta başka bir bilgisayarı gösteren yol (`\\\\sunucu\\pay`, `//sunucu/pay`, `\\\\?\\UNC\\...`)
üzerinde `is_file()`, `exists()`, `resolve()` ya da `stat()` çağırmak bile SMB (TCP 445) ya da
WebDAV bağlantısı açar; Windows bu bağlantıda kullanıcının NTLMv2 parola özetini kendiliğinden
gönderir. Bu yüzden belgeden, istekten ya da ayardan gelen yol, dosya sistemine verilmeden ÖNCE
yalnız yazımına bakılarak elenmelidir; "önce çöz, sonra klasör dışında mı bak" sırası geç kalır
(GUVENLIK_DENETIM_RAPORU.md: G-03, G-04, G-10, L-02, L-03).

`Path(taban) / "//sunucu/pay/a"` tabanı atar ve UNC yolu üretir: birleştirmeden önce de
denetlenmeli.
"""

from __future__ import annotations

import re
from pathlib import Path

# Windows'un ayrılmış aygıt adları: `CON`, `NUL.tex`, `com1.aux` diske değil aygıta gider.
_RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³]|CONIN\$|CONOUT\$)$",
                       re.IGNORECASE)


def is_reserved_name(name: str) -> bool:
    """Windows bu adı aygıt sayar mı? Aygıt adı ilk noktadan önceki köktür, sondaki boşluk da
    atılır: `CON.foo.tex`, `nul .txt` (M-04)."""
    return bool(_RESERVED.match(name.split(".", 1)[0].rstrip(" ")))


def is_network_path(raw: str | Path) -> bool:
    """Yol başka bir bilgisayarı (ya da Windows aygıt ad alanını) gösteriyor mu? Yalnız yazım:
    `\\\\`, `//` ya da karışık (`/\\`) ile başlayan her şey; `\\\\?\\` ve `\\\\.\\` önekleri de
    (`\\\\?\\UNC\\sunucu\\...` UNC'dir; yerel olanları da güvenilmeyen girdide gerekmez)."""
    return str(raw).strip().replace("/", "\\").startswith("\\\\")


def safe_relative(base: Path, raw: str) -> Path | None:
    """Belgedeki göreli başvuruyu (`\\input{bolum/giris}`, `\\bibdata{kaynak}`) `base` altına
    güvenle ekler; güvensizse None. Dosya sistemine dokunmaz: varlık ve sembolik bağ denetimi
    çağıranın işi (dönen yol artık yerel ve `base` altında).

    Reddedilenler: boş; mutlak (`/x`, `\\x`), sürücülü (`C:x`, `C:/x`) ya da UNC yol; `..`
    bileşeni; denetim karakteri; Windows'un ayrılmış aygıt adları; `~` ile başlayan (bazı
    araçlar ev klasörüne genişletir)."""
    text = raw.strip()
    if not text or any(ord(c) < 32 or c == "\x7f" for c in text):
        return None
    if is_network_path(text) or text.startswith(("/", "\\", "~")) or ":" in text:
        return None
    parts = [p for p in re.split(r"[\\/]+", text) if p not in ("", ".")]
    if not parts or ".." in parts:
        return None
    if any(is_reserved_name(part) for part in parts):
        return None
    return base.joinpath(*parts)
