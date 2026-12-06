"""Kullanıcıya gösterilecek hatalar. Mesajlar Türkçe ve ne yapılacağını söyler."""

from __future__ import annotations

from pathlib import Path

MAX_TEXT_BYTES = 20 * 1024 * 1024  # metin / Markdown dosyası için bellek üst sınırı (20 MB)


class TooliaError(Exception):
    """Tüm beklenen hataların tabanı. `str(e)` doğrudan kullanıcıya gösterilebilir."""

    default_code: str | None = None

    def __init__(self, message: str = "", *, code: str | None = None) -> None:
        super().__init__(message)
        self.code: str | None = code if code is not None else self.default_code


def error_id() -> str:
    """Beklenmeyen hatalar için kısa kimlik: kullanıcı mesajında ve günlükte aynısı geçer."""
    import uuid

    return uuid.uuid4().hex[:8]


def unexpected_message(exc: BaseException, eid: str) -> str:
    return (f"Beklenmeyen hata ({type(exc).__name__}). Hata kimliği: {eid}. Ayrıntı günlük "
            "dosyasında (Ayarlar sayfasında yolu yazar).")


_DISK_FULL_ERRNO = {28}  # ENOSPC
_DISK_FULL_WINERROR = {39, 112}  # ERROR_HANDLE_DISK_FULL, ERROR_DISK_FULL


def is_disk_full(exc: BaseException) -> bool:
    return isinstance(exc, OSError) and (
        exc.errno in _DISK_FULL_ERRNO or getattr(exc, "winerror", None) in _DISK_FULL_WINERROR)


class DiskFullError(TooliaError):
    default_code = "DISK_FULL"

    def __init__(self, where: str = "") -> None:
        super().__init__("Diskte yer kalmadı" + (f" ({where})" if where else "") + ". Biraz yer "
                         "aç (İşler ve dosyalar sayfasından eski dosyaları silebilirsin) ve "
                         "yeniden dene.")


def disk_full_error(where: str = "") -> DiskFullError:
    return DiskFullError(where)


class QuotaExceededError(TooliaError):
    """Eşleşmiş cihazın oturum dosya sayısı ya da bayt kotası aşıldı (M-01)."""

    default_code = "QUOTA_EXCEEDED"


class PageRangeError(TooliaError, ValueError):
    default_code = "PAGE_RANGE"


class EncryptedPdfError(TooliaError):
    default_code = "ENCRYPTED_PDF"

    def __init__(self, path: Path, wrong_password: bool = False) -> None:
        self.path = path
        self.wrong_password = wrong_password
        if wrong_password:
            msg = f"'{path.name}' için girilen şifre yanlış."
        else:
            msg = f"'{path.name}' şifreli. Açmak için şifresini gir."
        super().__init__(msg)


class BrokenPdfError(TooliaError):
    default_code = "BROKEN_PDF"

    def __init__(self, path: Path, detail: str = "") -> None:
        self.path = path
        msg = f"'{path.name}' açılamadı; dosya bozuk olabilir."
        if detail:
            msg += f" ({detail})"
        super().__init__(msg)


class UnsupportedFileError(TooliaError):
    default_code = "UNSUPPORTED_FILE"

    def __init__(self, path: Path, expected: str) -> None:
        self.path = path
        super().__init__(f"'{path.name}' bir {expected} dosyası değil.")


class ImageTooLargeError(TooliaError):
    """Pillow'un sıkıştırma bombası koruması (`DecompressionBombError`) ya da aşırı büyük resim."""

    default_code = "IMAGE_TOO_LARGE"

    def __init__(self, path: Path) -> None:
        self.path = path
        super().__init__(f"'{path.name}' çok büyük bir resim (yüz milyonlarca piksel); güvenlik "
                         "için açılmadı. Resmi küçültüp (ör. 8000 piksel kenara) yeniden dene.")
