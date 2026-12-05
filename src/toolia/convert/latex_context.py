"""LaTeX hata satırı bağlamı çıkarıcı.

Günlükten (log) çıkarılan `(file, line, message)` hataları için ilgili `.tex` dosyasından
`line ± 2` satırlık kaynak bağlamını güvenli biçimde okur:
- Yalnızca proje klasörü içindeki `.tex` dosyaları okunur (dışarı taşan yollar, UNC yolları,
  simgesel bağlantılar ve `.tex` dışı uzantılar reddedilir).
- Satır uzunluğu en fazla `MAX_LINE_CHARS` (200) karakterdir.
- Bir derlemede en fazla `MAX_ERRORS` (10) hata için bağlam çıkarılır.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from toolia.safepath import safe_relative

DEFAULT_RADIUS = 2
MAX_LINE_CHARS = 200
MAX_ERRORS = 10
MAX_FILE_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class ContextLine:
    number: int
    text: str
    is_target: bool


@dataclass(frozen=True)
class ErrorContext:
    file: str
    line: int
    message: str
    lines: tuple[ContextLine, ...]

    def format_snippet(self) -> str:
        """Hata satırını `>` ile işaretleyen hizalı kaynak kod bloğu."""
        if not self.lines:
            return ""
        width = len(str(self.lines[-1].number))
        return "\n".join(
            f"{'>' if ln.is_target else ' '} {ln.number:>{width}} | {ln.text}"
            for ln in self.lines
        )

    def format_block(self) -> str:
        """Başlık + kaynak bağlamı bloğu (CLI ve arayüz ayrıştırıcısı için düzenli biçim)."""
        head = f"Kaynak bağlamı ({self.file}, satır {self.line}):"
        if self.message:
            head = f"{head} {self.message}"
        snippet = self.format_snippet()
        return f"{head}\n{snippet}" if snippet else head


def _safe_tex_path(project_root: Path, file_path: str, base_dir: Path | None = None) -> Path | None:
    """`file_path` proje klasörü içinde var olan bir `.tex` dosyasıysa çözülmüş yolunu döndürür.

    Yol motorun günlüğünden gelir (belge etkileyebilir): yalnız `base_dir`'e göreli, güvenli
    yazımlı başvuru kabul edilir (`safe_relative`; mutlak, UNC, sürücülü, `..`, aygıt adı
    reddedilir). Sembolik bağ, `resolve()`'dan ÖNCE her bileşende reddedilir (K1)."""
    if not file_path:
        return None
    norm = file_path.replace("\\", "/").strip()
    if PurePosixPath(norm).suffix.lower() != ".tex":
        return None
    try:
        root_resolved = project_root.resolve()
        base_resolved = (base_dir or project_root).resolve()
    except OSError:
        return None
    if not base_resolved.is_relative_to(root_resolved):
        return None
    joined = safe_relative(base_resolved, file_path)
    if joined is None:
        return None
    try:
        step = base_resolved
        for part in joined.relative_to(base_resolved).parts:
            step = step / part
            if step.is_symlink():
                return None
        candidate = joined.resolve()
    except (OSError, ValueError):
        return None
    if not candidate.is_relative_to(root_resolved):
        return None
    if candidate.suffix.lower() != ".tex":
        return None
    try:
        if not candidate.is_file() or candidate.stat().st_size > MAX_FILE_BYTES:
            return None
    except OSError:
        return None
    return candidate


def _truncate_line(text: str, max_chars: int) -> str:
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    if max_chars == 1:
        return "…"
    return text[: max_chars - 1] + "…"


def read_line_context(
    project_root: Path,
    file_path: str,
    line: int,
    *,
    base_dir: Path | None = None,
    radius: int = DEFAULT_RADIUS,
    max_line_chars: int = MAX_LINE_CHARS,
) -> tuple[ContextLine, ...] | None:
    """Proje içindeki `.tex` dosyasından `line ± radius` satırlarını güvenli biçimde okur."""
    if line < 1 or radius < 0:
        return None
    target = _safe_tex_path(project_root, file_path, base_dir=base_dir)
    if target is None:
        return None
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    # TeX yalnız \n ve \r'yi satır sonu sayar; `splitlines()` \x0c, \x1c-\x1e, \x85,  'de
    # de böler ve bağlam yanlış satırı gösterir.
    raw_lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if raw_lines and raw_lines[-1] == "":
        raw_lines.pop()  # dosya sonundaki satır sonu yeni satır açmaz
    if not raw_lines:
        return None
    start = max(1, line - radius)
    end = min(len(raw_lines), line + radius)
    if start > end:
        return None
    return tuple(
        ContextLine(
            number=num,
            text=_truncate_line(raw_lines[num - 1], max_line_chars),
            is_target=(num == line),
        )
        for num in range(start, end + 1)
    )


def _unpack_error(err: Any) -> tuple[str | None, int | None, str]:
    if isinstance(err, tuple) and len(err) == 3:
        file_name, line_no, msg = err
        return (
            file_name if isinstance(file_name, str) else None,
            line_no if isinstance(line_no, int) else None,
            str(msg or ""),
        )
    return (
        getattr(err, "file", None),
        getattr(err, "line", None),
        str(getattr(err, "message", "") or ""),
    )


def extract_error_contexts(
    errors: Sequence[Any],
    project_root: Path,
    *,
    base_dir: Path | None = None,
    radius: int = DEFAULT_RADIUS,
    max_line_chars: int = MAX_LINE_CHARS,
    max_errors: int = MAX_ERRORS,
    format_message: Callable[[str], str] | None = None,
) -> list[ErrorContext]:
    """Hata listesinden en fazla `max_errors` adet güvenli kaynak bağlamı çıkarır."""
    if max_errors <= 0:
        return []
    out: list[ErrorContext] = []
    # Çok uzun günlüklerde gereksiz taramayı sınırlamak için üst tavan.
    scan_limit = max_errors * 5
    for err in errors[:scan_limit]:
        if len(out) >= max_errors:
            break
        file_name, line_no, raw_msg = _unpack_error(err)
        if not file_name or not isinstance(line_no, int) or line_no < 1:
            continue
        lines = read_line_context(
            project_root,
            file_name,
            line_no,
            base_dir=base_dir,
            radius=radius,
            max_line_chars=max_line_chars,
        )
        if not lines:
            continue
        msg = format_message(raw_msg) if format_message else raw_msg.strip()
        display_file = file_name.replace("\\", "/")
        if display_file.startswith("./"):
            display_file = display_file[2:]
        out.append(ErrorContext(file=display_file, line=line_no, message=msg, lines=lines))
    return out
