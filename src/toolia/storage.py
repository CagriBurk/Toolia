"""Dosya deposu: yüklenen ve üretilen dosyalar, sürümler, otomatik temizlik.

Düzen: files/<id>/meta.json + v1.<uzantı>, v2.<uzantı>, ... Sürümler değişmez; geri al bir
önceki sürüme döner (son sürüm silinir). Sabitlenmemiş dosyalar `retention_hours` sonra silinir.
"""

from __future__ import annotations

import contextlib
import errno
import json
import logging
import os
import re
import shutil
import stat
import threading
import time
import uuid
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, BinaryIO

from toolia import access
from toolia.core.pdfio import base_name, safe_filename, safe_name_with_ext, split_ext, strip_ext
from toolia.errors import QuotaExceededError, TooliaError, disk_full_error, is_disk_full
from toolia.formats import KINDS

__all__ = [
    "DEVICE_MAX_BYTES",
    "DEVICE_MAX_FILES",
    "KINDS",
    "FileMeta",
    "FileStore",
    "FileNotInStoreError",
    "QuotaExceededError",
    "Version",
    "kind_of",
]

CHUNK = 1024 * 1024
SCHEMA = 1  # meta.json biçim sürümü; yeni sürüm bilinmeyen alanları yok sayar
# Eşleşmiş cihazın oturumu en çok `api.security.DEVICE_TTL_S` (8 sa) yaşar ve her eşleşmede yeni
# kimlik alır: bundan sonra cihazın dosyalarını kimse kullanamaz. Son erişimden bu kadar sonra
# sabitlenmiş olsalar da silinirler, yoksa telefon diski kalıcı doldurabilirdi (M-01).
DEVICE_FILE_TTL_S = 9 * 3600
# Eşleşmiş cihaz başına oturum kotası (M-01): yerel kullanıcı (`owner is None`) sınırlanmaz.
DEVICE_MAX_FILES = 200
DEVICE_MAX_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB
log = logging.getLogger("toolia.storage")
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)  # Windows bağı/junction


class FileNotInStoreError(TooliaError):
    default_code = "FILE_NOT_FOUND"

    def __init__(self, file_id: str) -> None:
        super().__init__(f"Dosya bulunamadı (silinmiş olabilir): {file_id}")


class CorruptMetaError(FileNotInStoreError):
    """meta.json okunuyor ama içeriği bozuk (yarım yazılmış, elle değiştirilmiş...)."""


class FileInUseError(TooliaError):
    default_code = "FILE_IN_USE"

    def __init__(self) -> None:
        super().__init__("Bu dosya şu an çalışan bir işlemde kullanılıyor.")


class UploadTooLargeError(TooliaError):
    default_code = "UPLOAD_TOO_LARGE"

    def __init__(self, limit_mb: int) -> None:
        size = f"{limit_mb / 1024:g} GB" if limit_mb >= 1024 else f"{limit_mb} MB"
        super().__init__(f"Dosya çok büyük; dosya başına üst sınır {size} (ayar dosyasında "
                         "max_upload_mb ile değiştirilebilir; yolu Ayarlar → Gelişmiş'te).")


@dataclass
class Version:
    n: int
    note: str
    created: float
    size: int
    page_count: int | None = None


@dataclass
class FileMeta:
    id: str
    name: str  # kullanıcının gördüğü dosya adı (uzantılı)
    kind: str
    created: float
    source: str  # "upload" | "job"
    versions: list[Version] = field(default_factory=list)
    pinned: bool = False
    encrypted: bool = False
    job_id: str | None = None
    tag: str | None = None  # "signature": İmzalarım listesinde
    # None: bu bilgisayar. Metin: telefon modunda eşleşmiş cihazın kimliği; o cihaz yalnızca
    # kendi dosyalarını görür (`toolia.access`).
    owner: str | None = None
    schema: int = SCHEMA

    @property
    def current(self) -> Version:
        return self.versions[-1]

    @property
    def ext(self) -> str:
        return split_ext(self.name)[1].lower()

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("owner", None)
        d["version"] = self.current.n
        d["size"] = self.current.size
        d["page_count"] = self.current.page_count
        d["updated"] = self.current.created
        return d


def kind_of(name: str) -> str:
    return KINDS.get(split_ext(base_name(name))[1].lower(), "other")


def _pdf_facts(path: Path) -> tuple[int | None, bool]:
    """(sayfa sayısı, şifreli mi). Bozuk dosyada (None, False)."""
    import pymupdf

    try:
        with pymupdf.open(path, filetype="pdf") as doc:
            if doc.needs_pass:
                return None, True
            return doc.page_count, bool((doc.metadata or {}).get("encryption"))
    except Exception:
        return None, False


_HEX32 = re.compile(r"^[0-9a-f]{32}$")
_META_FIELDS = {f.name for f in fields(FileMeta)}
_VERSION_FIELDS = {f.name for f in fields(Version)}


def file_ids_in(value) -> set[str]:
    """İş isteğinin içindeki bütün depo kimlikleri (iç içe listeler/sözlükler dahil)."""
    found: set[str] = set()
    stack = [value]
    while stack:
        v = stack.pop()
        if isinstance(v, str):
            if _HEX32.match(v):
                found.add(v)
        elif isinstance(v, dict):
            stack.extend(v.values())
        elif isinstance(v, (list, tuple, set)):
            stack.extend(v)
    return found


class FileStore:
    def __init__(
        self,
        root: Path,
        max_upload_mb: int = 8192,
        *,
        device_max_files: int | None = None,
        device_max_bytes: int | None = None,
    ) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_upload_mb * 1024 * 1024
        self.max_upload_mb = max_upload_mb
        self._device_max_files = device_max_files
        self._device_max_bytes = device_max_bytes
        self._lock = threading.RLock()
        # Temizlik bunlara dokunmaz: işlerin kullandığı (sırada bekleyenler dahil) dosyalar ve
        # arayüzün yakın zamanda açtığı dosyalar (açık sayfa düzenli aralıklarla "dokunur").
        # Bellekte tutulur: sunucu yeniden başlarsa açık sekme ilk istekte yeniden dokunur.
        self._busy: Counter[str] = Counter()
        self._accessed: dict[str, float] = {}
        self._corrupt_logged: set[str] = set()

    # --- iç yardımcılar ---

    def _dir(self, file_id: str) -> Path:
        # Kimlik dışarıdan gelir: yalnızca onaltılık karakterler (yol saldırısı olmasın).
        if not file_id or not all(c in "0123456789abcdef" for c in file_id):
            raise FileNotInStoreError(file_id)
        return self.root / file_id

    def _save_meta(self, meta: FileMeta) -> None:
        d = self._dir(meta.id)
        tmp = d / "meta.json.tmp"
        try:
            tmp.write_text(json.dumps(asdict(meta), ensure_ascii=False, indent=1),
                           encoding="utf-8")
            tmp.replace(d / "meta.json")
        except OSError as e:
            if is_disk_full(e):
                raise disk_full_error() from e
            raise

    def _version_path(self, meta: FileMeta, n: int) -> Path:
        return self._dir(meta.id) / f"v{n}{meta.ext or '.bin'}"

    def _new(self, name: str, source: str, job_id: str | None) -> tuple[FileMeta, Path]:
        # Uzantı ayrı korunur: uzun adda kök kısalır, ".pdf" asla kesilmez (tür ondan anlaşılır).
        name = safe_name_with_ext(base_name(name), fallback="dosya")
        meta = FileMeta(id=uuid.uuid4().hex, name=name, kind=kind_of(name),
                        created=time.time(), source=source, job_id=job_id,
                        owner=access.current())
        d = self._dir(meta.id)
        d.mkdir(parents=True)
        return meta, self._version_path(meta, 1)

    def _finish_version(self, meta: FileMeta, path: Path, n: int, note: str) -> None:
        pages, encrypted = (None, False)
        if meta.kind == "pdf":
            pages, encrypted = _pdf_facts(path)
            meta.encrypted = encrypted
        meta.versions.append(Version(n, note, time.time(), path.stat().st_size, pages))
        self._save_meta(meta)

    @staticmethod
    def _copy_in(src: Path, dest: Path) -> None:
        try:
            shutil.copyfile(src, dest)
        except OSError as e:
            if is_disk_full(e):
                dest.unlink(missing_ok=True)
                raise disk_full_error() from e
            raise

    @classmethod
    def _move_in(cls, src: Path, dest: Path) -> None:
        src = Path(src)
        # `os.replace` bağın kendisini taşır: depodaki "dosya" depo dışını gösterirdi. Çoklu
        # sabit bağ da başka bir dosyanın içeriğidir. Bizim yazdığımız çıktı hiçbiri değildir;
        # belirsizse alınmaz (K4).
        st = os.lstat(src)
        if (stat.S_ISLNK(st.st_mode) or st.st_nlink > 1
                or getattr(st, "st_file_attributes", 0) & _REPARSE_POINT):
            raise TooliaError("Çıktı dosyası bir bağ (link); güvenlik için depoya alınmadı.")
        try:
            os.replace(src, dest)
            return
        except FileNotFoundError:
            raise
        except OSError as e:
            if is_disk_full(e):
                dest.unlink(missing_ok=True)
                raise disk_full_error() from e
            if e.errno != errno.EXDEV:
                log.debug("os.replace başarısız, kopyalama yedeğine geçiliyor (%s): %s", e.errno, e)
        cls._copy_in(src, dest)
        with contextlib.suppress(OSError):
            src.unlink(missing_ok=True)

    # --- eşleşmiş cihaz kotası (M-01) ---

    def _quota_limits(self) -> tuple[int, int]:
        max_files = DEVICE_MAX_FILES if self._device_max_files is None else self._device_max_files
        max_bytes = DEVICE_MAX_BYTES if self._device_max_bytes is None else self._device_max_bytes
        return max_files, max_bytes

    def _device_usage_locked(self, owner: str) -> tuple[int, int]:
        """`self._lock` altında eşleşmiş cihazın dosya sayısını ve toplam baytını sayar."""
        count = 0
        total_bytes = 0
        for d in self.root.iterdir():
            if not (d / "meta.json").is_file():
                continue
            try:
                meta = self.get(d.name)
            except TooliaError:
                continue
            if meta.owner == owner:
                count += 1
                total_bytes += sum(v.size for v in meta.versions)
        return count, total_bytes

    def _check_device_quota_locked(self, *, add_files: int = 0, add_bytes: int = 0) -> int:
        """Eşleşmiş cihazın kotasını `self._lock` altında denetler; kalan bayt hakkını döner.
        Yerel kullanıcı (`owner is None`) sınırlanmaz."""
        owner = access.current()
        if owner is None:
            return self.max_bytes
        max_files, max_bytes = self._quota_limits()
        count, used_bytes = self._device_usage_locked(owner)
        if count + add_files > max_files:
            raise QuotaExceededError(
                f"Telefon oturumu en fazla {max_files} dosya saklayabilir. "
                "Eski dosyalardan bazılarını silip yeniden dene."
            )
        if used_bytes + add_bytes > max_bytes:
            limit_str = (f"{max_bytes / (1024 ** 3):g} GB" if max_bytes >= 1024 ** 3
                         else f"{max_bytes / (1024 ** 2):g} MB")
            raise QuotaExceededError(
                f"Telefon oturumu toplam depolama kotasını aştı (en fazla {limit_str}). "
                "Eski dosyalardan bazılarını silip yeniden dene."
            )
        return max_bytes - used_bytes

    # --- dışa açık ---

    def add_stream(self, stream: BinaryIO, name: str) -> FileMeta:
        """Yüklemeyi parça parça diske yazar; sınırı aşarsa ya da disk dolarsa yarım dosyayı
        siler."""
        is_device = access.is_device()
        remaining = self.max_bytes
        if is_device:
            with self._lock:
                remaining = self._check_device_quota_locked(add_files=1, add_bytes=0)
        meta, path = self._new(name, "upload", None)
        written = 0
        try:
            with path.open("wb") as out:
                while chunk := stream.read(CHUNK):
                    written += len(chunk)
                    if written > self.max_bytes:
                        raise UploadTooLargeError(self.max_upload_mb)
                    if is_device and written > remaining:
                        _, max_bytes = self._quota_limits()
                        limit_str = (f"{max_bytes / (1024 ** 3):g} GB" if max_bytes >= 1024 ** 3
                                     else f"{max_bytes / (1024 ** 2):g} MB")
                        raise QuotaExceededError(
                            f"Telefon oturumu depolama kotasını aştı (en fazla {limit_str}). "
                            "Eski dosyalardan bazılarını silip yeniden dene."
                        )
                    out.write(chunk)
            if is_device:
                with self._lock:
                    self._check_device_quota_locked(add_files=1, add_bytes=written)
                    self._finish_version(meta, path, 1, "Yüklendi")
            else:
                self._finish_version(meta, path, 1, "Yüklendi")
        except BaseException as e:
            shutil.rmtree(self._dir(meta.id), ignore_errors=True)
            if isinstance(e, OSError) and is_disk_full(e):
                raise disk_full_error() from e
            raise
        return meta

    def add_file(self, src: Path, name: str, *, source: str = "job", job_id: str | None = None,
                 note: str = "Oluşturuldu", pinned: bool = False,
                 tag: str | None = None, move: bool = False) -> FileMeta:
        is_device = access.is_device()
        src_path = Path(src)
        if is_device:
            src_size = src_path.stat().st_size if src_path.exists() else 0
            with self._lock:
                self._check_device_quota_locked(add_files=1, add_bytes=src_size)
        meta, path = self._new(name, source, job_id)
        meta.pinned, meta.tag = pinned, tag
        try:
            if move:
                self._move_in(src_path, path)
            else:
                self._copy_in(src_path, path)
            if is_device:
                with self._lock:
                    self._check_device_quota_locked(add_files=1, add_bytes=path.stat().st_size)
                    self._finish_version(meta, path, 1, note)
            else:
                self._finish_version(meta, path, 1, note)
        except BaseException:
            shutil.rmtree(self._dir(meta.id), ignore_errors=True)
            raise
        return meta

    def new_version(self, file_id: str, src: Path, note: str) -> FileMeta:
        with self._lock:
            meta = self.get(file_id)
            if access.is_device():
                src_size = Path(src).stat().st_size if Path(src).exists() else 0
                self._check_device_quota_locked(add_files=0, add_bytes=src_size)
            n = meta.current.n + 1
            path = self._version_path(meta, n)
            self._copy_in(src, path)
            try:
                self._finish_version(meta, path, n, note)
            except BaseException:
                path.unlink(missing_ok=True)
                raise
            return meta

    def undo(self, file_id: str) -> FileMeta:
        with self._lock:
            meta = self.get(file_id)
            if len(meta.versions) < 2:
                raise TooliaError("Geri alınacak bir değişiklik yok.")
            last = meta.versions.pop()
            self._version_path(meta, last.n).unlink(missing_ok=True)
            if meta.kind == "pdf":
                meta.encrypted = _pdf_facts(self._version_path(meta, meta.current.n))[1]
            self._save_meta(meta)
            return meta

    def get(self, file_id: str) -> FileMeta:
        path = self._dir(file_id) / "meta.json"
        raw_text: str | None = None
        for attempt in range(4):
            try:
                raw_text = path.read_text(encoding="utf-8")
                break
            except PermissionError as e:
                if attempt < 3:
                    time.sleep(0.02)
                    continue
                raise self._corrupt(file_id, e) from e
            except FileNotFoundError as e:
                raise FileNotInStoreError(file_id) from e
            except OSError as e:
                raise self._corrupt(file_id, e) from e
        try:
            raw = json.loads(raw_text or "")  # döngü okuyamadıysa yukarıda hata verdi
        except (ValueError, TypeError) as e:  # yarım yazılmış ya da bozuk JSON
            raise self._corrupt(file_id, e) from e
        try:
            # Bilinmeyen alanlar (daha yeni bir sürümün yazdıkları) yok sayılır.
            versions = [Version(**{k: v[k] for k in v if k in _VERSION_FIELDS})
                        for v in raw["versions"]]
            fields: dict[str, Any] = {k: raw[k] for k in raw if k in _META_FIELDS}
            fields["versions"] = versions
            meta = FileMeta(**fields)
            if not versions or meta.id != file_id:
                raise ValueError("sürüm listesi boş ya da kimlik klasörle tutmuyor")
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise self._corrupt(file_id, e) from e
        if not access.can_see(meta.owner):
            # Başka cihazın / bu bilgisayarın dosyası: varlığı bile söylenmez.
            raise FileNotInStoreError(file_id)
        return meta

    def _corrupt(self, file_id: str, exc: Exception) -> CorruptMetaError:
        if file_id not in self._corrupt_logged:  # her temizlikte aynı satırı yazmasın
            self._corrupt_logged.add(file_id)
            log.warning("Bozuk dosya kaydı atlandı: %s (%s: %s)", file_id, type(exc).__name__,
                        exc)
        return CorruptMetaError(file_id)

    def path(self, file_id: str, version: int | None = None) -> Path:
        meta = self.get(file_id)
        n = version or meta.current.n
        if not any(v.n == n for v in meta.versions):
            raise TooliaError(f"'{meta.name}' için {n}. sürüm yok.")
        return self._version_path(meta, n)

    def list(self) -> list[FileMeta]:
        out = []
        for d in self.root.iterdir():
            if (d / "meta.json").is_file():
                try:
                    out.append(self.get(d.name))
                except TooliaError:  # bozuk kayıt günlüğe yazıldı; diğerleri listelensin
                    continue
        return sorted(out, key=lambda m: m.current.created, reverse=True)

    def set_pinned(self, file_id: str, pinned: bool) -> FileMeta:
        with self._lock:
            meta = self.get(file_id)
            meta.pinned = pinned
            if pinned and not access.is_device():
                meta.owner = None  # bilgisayar cihazın dosyasını sabitledi: artık onun
            self._save_meta(meta)
            return meta

    def forget_devices(self) -> int:
        """Bağlantılar kesildi: cihazların dosyalarını (imzalar dahil) siler; bir işin
        kullandığı dosya kalır, temizlik sonra siler. Silinen dosya sayısı."""
        removed = 0
        with access.acting_as(None):
            for meta in self.list():
                with self._lock:
                    if meta.owner is None or self.in_use(meta.id):
                        continue
                    shutil.rmtree(self._dir(meta.id), ignore_errors=True)
                    self._accessed.pop(meta.id, None)
                removed += 1
        return removed

    def rename(self, file_id: str, name: str) -> FileMeta:
        """Görünen adı değiştirir; uzantı korunur. Yazılan ad bilinen bir türün uzantısıyla
        bitiyorsa ("yeni.txt") o atılır; "Sürüm 1.2 son" ya da "Rapor v1.2" olduğu gibi kalır."""
        with self._lock:
            meta = self.get(file_id)
            given = base_name(name)
            stem, ext = split_ext(given)
            if ext.lower() not in KINDS:
                stem = strip_ext(given, meta.ext)
            stem = safe_filename(stem, fallback=Path(meta.name).stem)
            meta.name = stem + meta.ext
            self._save_meta(meta)
            return meta

    def delete(self, file_id: str) -> None:
        """Dosyayı siler. Görünmeyen (başkasının) dosya `FileNotInStoreError`, bir işin
        kullandığı dosya `FileInUseError`. Denetim ve silme aynı kilitte: arada bir iş dosyayı
        alamaz (`hold`) (GUVENLIK_DENETIM_RAPORU.md, M-03)."""
        with self._lock:
            self.get(file_id)
            if self._busy.get(file_id, 0) > 0:
                raise FileInUseError()
            shutil.rmtree(self._dir(file_id), ignore_errors=True)
            self._accessed.pop(file_id, None)

    # --- temizlikten koruma ---

    def touch(self, file_id: str) -> None:
        """Arayüz dosyayı açtı ya da hâlâ açık tutuyor: son erişim zamanı yenilenir."""
        with self._lock:
            self._accessed[file_id] = time.time()

    def hold(self, file_ids: Iterable[str]) -> None:
        """Bir iş bu dosyaları kullanacak (sırada beklerken de): temizlik silmesin."""
        with self._lock:
            self._busy.update(i for i in file_ids if _HEX32.match(i))

    def release(self, file_ids: Iterable[str]) -> None:
        with self._lock:
            self._busy.subtract(i for i in file_ids if _HEX32.match(i))
            self._busy = +self._busy  # sıfıra inenleri at

    @contextlib.contextmanager
    def using(self, file_ids: Iterable[str]) -> Iterator[None]:
        ids = list(set(file_ids))
        self.hold(ids)
        try:
            yield
        finally:
            self.release(ids)

    def in_use(self, file_id: str) -> bool:
        with self._lock:
            return self._busy.get(file_id, 0) > 0

    def cleanup(self, retention_hours: float) -> int:
        """Süresi dolmuş, sabitlenmemiş dosyaları siler. Silinen dosya sayısını döndürür.

        Yaş son sürümden ya da arayüzdeki son erişimden (hangisi yeniyse) sayılır; bir işin
        kullandığı dosya silinmez. Bozuk kayıtlı klasörler silinmez (içindeki dosya elle
        kurtarılabilir), günlüğe yazılır."""
        with access.acting_as(None):  # her zaman tam erişim: görünmeyen ≠ kayıtsız klasör
            return self._cleanup(retention_hours)

    def _cleanup(self, retention_hours: float) -> int:
        now = time.time()
        limit = now - retention_hours * 3600
        removed = 0
        for d in list(self.root.iterdir()):
            if not d.is_dir():
                continue
            try:
                meta = self.get(d.name)
            except CorruptMetaError:
                continue
            except TooliaError:
                # meta'sız yarım klasör (çökme artığı): bir günden eskiyse sil
                with contextlib.suppress(OSError):
                    if d.stat().st_mtime < now - 86400:
                        shutil.rmtree(d, ignore_errors=True)
                continue
            with self._lock:  # hold() ile yarışmasın: iş tam bu anda dosyayı almak üzere olabilir
                last = max(meta.current.created, self._accessed.get(meta.id, 0.0))
                if self.in_use(meta.id):
                    continue
                device_gone = meta.owner is not None and last < now - DEVICE_FILE_TTL_S
                if not device_gone and (meta.pinned or last >= limit):
                    continue
                shutil.rmtree(d, ignore_errors=True)
                self._accessed.pop(meta.id, None)
            removed += 1
        return removed
