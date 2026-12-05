"""LaTeX → PDF: tek .tex dosyası ya da Overleaf'ten indirilen proje .zip'i.

TeX dağıtımı uygulamaya gömülmez (GB'larca); kullanıcının MiKTeX'i ya da TeX Live'ı kullanılır
(`engines.detect_latex`). Derleme Overleaf'e benzer davranır: hata olsa da PDF üretilebiliyorsa
üretilir ve hatalar uyarı olarak bildirilir; PDF çıkmazsa ilk hata satır numarasıyla gösterilir.

Güvenlik (GUVENLIK_PLANI.md, "LaTeX → PDF"): .tex dosyası bir programdır ve yardımcı araçlara
(biber, bibtex, makeindex, Ghostscript) dolaylı olarak girdi verir.
- `\\write18` (kabuk komutu) her motorda kapalı: `-no-shell-escape`.
- latexmk ve makeglossaries(-lite) hiç çalıştırılmaz: latexmkrc Perl kodudur; makeglossaries-lite
  `.aux`'tan (belgenin yazabildiği dosya) okuduğu program adını ve seçenekleri kaçışsız biçimde
  kabuğa verir (2026-11-28 denetimi, K1). Sözlükler `.aux`'tan sıkı ad denetimiyle okunur ve
  makeindex kabuksuz çağrılır.
- biber `--noconf` (projedeki biber.conf dosyası çıktı yolunu değiştirebiliyordu, K2) ve sabit
  `--output-file` ile çalışır; `.bcf`'deki kaynaklar uzak adres, UNC, mutlak yol ya da `..`
  içeriyorsa biber hiç çalıştırılmaz (veri dışarı sızdırılabiliyordu, K3). `.bcf` biber gibi
  XML olarak ayrıştırılır, okunamazsa da reddedilir (L-01). bibtex için `.aux`'taki kaynak,
  stil ve iç içe `.aux` adları aynı biçimde denetlenir (L-03).
- Belgedeki dosya başvuruları (`\\input`, `\\usepackage`) dosya sistemine verilmeden önce
  yazımıyla denetlenir (`safepath.safe_relative`): Windows'ta UNC yolunda `is_file()` bile SMB
  bağlantısı açıp NTLMv2 özetini gönderir (L-02).
- Belgeden gelen dosya adları seçenek gibi yorumlanmasın: ana dosya `-`/`&`/`*` ile başlayamaz,
  makeindex adları harf/rakamla başlar, Ghostscript'e mutlak yol verilir ve `%` içeren çıktı
  adı geçici adla yazılır.
- TeX bilgisayardaki başka dosyaları okuyabilir (`\\input{C:/...}`; MiKTeX bunu engellemiyor).
  Bu yüzden derleme yalnız bu bilgisayardan istenebilir; telefon modunda kapalıdır
  (`api/routes_jobs.py` ve `jobs/workers.py`). TeX Live'da `openin_any=p` mutlak yolu ve `..`'yu
  kapatır; araçlara kullanıcının ortamı değil izin listeli temiz ortam geçer
  (`tex_environment`, L-05).
- Zip: mutlak yol, `..`, sürücü harfi, NTFS akışı (`:`), Windows'ta yasak karakter ve aygıt
  adları reddedilir; bağlantılar atlanır; açılan gerçek bayt ve dosya sayısı bütün zip'ler için
  ortak sınırlanır; sıkıştırma oranı denetlenir.
- Tek süre sınırı (`TIMEOUT_S`): EPS çevirme ve cm-super kurulumu dahil her adım kalan süreyi
  kullanır; iptal ve süre dolunca süreç ağacı öldürülür (`proc`).
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import shutil
import stat
import subprocess
import threading
import time
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import pymupdf

from toolia import engines, proc
from toolia.convert.latex_context import extract_error_contexts
from toolia.errors import TooliaError
from toolia.safepath import is_network_path, is_reserved_name, safe_relative

logger = logging.getLogger("toolia.latex")
ENGINES = engines.LATEX_ENGINES
TIMEOUT_S = 15 * 60
MAX_ZIP_FILES = 5000
MAX_ZIP_BYTES = 1024 * 1024 * 1024
MAX_ZIP_RATIO = 100  # büyük ve aşırı sıkıştırılmış zip: sıkıştırma bombası (office.py ile aynı)
MAX_PATH_CHARS = 240  # Windows'ta MAX_PATH (260) ve geçici klasör payı
MAX_SCAN_BYTES = 4 * 1024 * 1024  # ana dosya ararken okunacak en büyük .tex
# Belge `\loop\message` ile dev .log/.blg yazabilir: yalnız sonu (hatalar orada) okunur. Belge
# yüzlerce sözlük/dizin bildirebilir: en çok bu kadar makeindex çalışır (M-02).
MAX_LOG_BYTES = 16 * 1024 * 1024
MAX_AUX_JOBS = 20
# Belge 15 dakika boyunca `\loop\write` ile dosya yazabilir: derleme klasörü bundan çok
# büyürse ya da diskte bu kadar yer kalmazsa adım durdurulur (M-02). Gerçek bir derleme
# (PDF, ara dosyalar, çevrilmiş şekiller) bunun çok altında kalır.
MAX_COMPILE_GROWTH_BYTES = 2 * 1024 * 1024 * 1024
MIN_FREE_BYTES = 256 * 1024 * 1024
DISK_CHECK_S = 2.0

Progress = Callable[[float, str], None]


@dataclass
class TexResult:
    output: Path
    main: str  # proje köküne göre, "/" ile
    engine: str
    warnings: list[str] = field(default_factory=list)


# --- proje hazırlama ---------------------------------------------------------------------------

@dataclass
class ZipQuota:
    """Bir işteki bütün zip'ler için ortak sınır (500 kez aynı zip = 500 GB olmasın)."""
    files: int = 0
    bytes: int = 0


_BAD_PART = re.compile(r'[<>:"|?*\x00-\x1f]')


def _check_part(part: str) -> bool:
    """Zip içindeki tek bir yol parçası her işletim sisteminde güvenli mi?"""
    if part in ("", ".", "..") or _BAD_PART.search(part):
        return False
    if part != part.rstrip(". "):  # Windows sondaki nokta/boşluğu atar: başka dosyaya yazılır
        return False
    if part != part.lstrip():  # TeX baştaki boşluğu atlar: " &fmt.tex" seçenek olurdu (L-06)
        return False
    # "NUL .tex": Windows aygıt adından sonraki boşluğu da atar (M-04)
    return not is_reserved_name(part)


def extract_project(archive: Path, dest: Path, display_name: str | None = None,
                    quota: ZipQuota | None = None) -> None:
    """Zip'i `dest` altına güvenle açar. Her hata okunur bir `TooliaError` olur."""
    label = display_name or archive.name
    quota = quota if quota is not None else ZipQuota()
    try:
        with zipfile.ZipFile(archive) as zf:
            _extract(zf, dest.resolve(), label, quota, archive.stat().st_size)
    except TooliaError:
        raise
    except RuntimeError as e:  # şifreli zip
        raise TooliaError(f"'{label}' açılamadı: şifreli zip desteklenmiyor.") from e
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, ValueError) as e:
        raise TooliaError(f"'{label}' açılamadı: bozuk ya da desteklenmeyen bir zip "
                          f"({type(e).__name__}).") from e
    except OSError as e:
        raise TooliaError(f"'{label}' açılamadı: {e.strerror or e}.") from e


def _extract(zf: zipfile.ZipFile, root: Path, label: str, quota: ZipQuota,
             packed: int) -> None:
    infos = zf.infolist()
    quota.files += len(infos)
    if quota.files > MAX_ZIP_FILES:
        raise TooliaError(f"Zip'lerde çok fazla dosya var (en çok {MAX_ZIP_FILES}).")
    declared = sum(i.file_size for i in infos)
    if declared > 100 * 1024 * 1024 and declared / max(packed, 1) > MAX_ZIP_RATIO:
        raise TooliaError(f"'{label}' aşırı sıkıştırılmış (sıkıştırma bombası olabilir); "
                          "güvenlik için açılmadı.")
    if quota.bytes + declared > MAX_ZIP_BYTES:
        raise TooliaError("Zip'ler açıldığında 1 GB'tan büyük oluyor; LaTeX projesi için fazla.")
    for info in infos:
        name = info.filename.replace("\\", "/")
        is_dir = name.endswith("/") or info.is_dir()
        parts = PurePosixPath(name).parts
        if not parts or name.startswith("/") or not all(_check_part(p) for p in parts):
            raise TooliaError(f"Zip'te güvensiz ya da bu sistemde yazılamayan dosya adı: "
                              f"{info.filename}")
        if parts[0] == "__MACOSX":
            continue
        if stat.S_ISLNK(info.external_attr >> 16):
            continue  # bağlantılar açılmaz
        target = root.joinpath(*parts)
        if len(str(target)) > MAX_PATH_CHARS or not target.resolve().is_relative_to(root):
            raise TooliaError(f"Zip'te güvensiz ya da çok uzun dosya yolu: {info.filename}")
        try:
            if is_dir:
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_dir():
                raise IsADirectoryError(str(target))
            _copy_counted(zf, info, target, quota)
        except (FileExistsError, IsADirectoryError, NotADirectoryError) as e:
            raise TooliaError(f"Zip'te aynı adla hem dosya hem klasör var: {info.filename}") from e


def _copy_counted(zf: zipfile.ZipFile, info: zipfile.ZipInfo, target: Path,
                  quota: ZipQuota) -> None:
    """Başlıktaki boyuta güvenmeden, gerçekten açılan baytı sayarak kopyalar."""
    written = 0
    with zf.open(info) as src, open(target, "wb") as out:
        while chunk := src.read(1024 * 1024):
            written += len(chunk)
            quota.bytes += len(chunk)
            if quota.bytes > MAX_ZIP_BYTES or written > info.file_size + 1024 * 1024:
                raise TooliaError("Zip açıldığında beklenenden büyük çıkıyor (sıkıştırma "
                                  "bombası olabilir); güvenlik için durduruldu.")
            out.write(chunk)


_DOCCLASS = re.compile(r"\\documentclass\s*(\[[^\]]*\])?\s*\{([^}]*)\}")
_MAGIC = re.compile(r"^\s*%\s*!\s*TEX\s+(?:TS-)?program\s*=\s*(\w+)", re.IGNORECASE)
MAGIC_LINES = 20  # TeX düzenleyicileri "% !TEX program" satırını yalnız dosyanın başında arar

_INCLUDES = re.compile(r"\\(?:input|include|subfile|subimport\*?\{[^}]*\}|import\*?\{[^}]*\})"
                       r"\s*\{([^}]+)\}")
_BIBREF = re.compile(r"\\(?:bibliography|addbibresource)\s*(?:\[[^\]]*\])?\{")
_PACKAGES = re.compile(r"\\(?:usepackage|RequirePackage)\s*(?:\[[^\]]*\])?\s*\{([^}]+)\}")
_MAIN_NAMES = {"thesis", "tez", "paper", "report", "rapor", "makale", "article", "document",
               "ana", "belge", "manuscript", "dissertation", "ms", "proje", "odev", "ödev"}
_UNESCAPED_PERCENT = re.compile(r"(?<!\\)(?:\\\\)*%")


def _strip_comment(line: str) -> str:
    """Satırdaki yorumu atar: `\\%` kaçışlıdır ama `\\\\%` (satır sonu + yorum) değildir."""
    m = _UNESCAPED_PERCENT.search(line)
    return line if m is None else line[:m.end() - 1]


def _code(text: str) -> str:
    """Yorumları atılmış kaynak."""
    return "\n".join(_strip_comment(line) for line in text.splitlines())


def _read(path: Path) -> str:
    try:
        if path.stat().st_size > MAX_SCAN_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _tex_files(root: Path, suffixes: tuple[str, ...] = (".tex",)) -> list[Path]:
    """Projedeki dosyalar; uzantı büyük/küçük harf duyarsız (Linux'ta MAIN.TEX de bulunsun)."""
    return sorted(p for p in root.rglob("*")
                  if p.suffix.lower() in suffixes and p.is_file()
                  and "__MACOSX" not in p.relative_to(root).parts)


def _key(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def _ref_targets(ref: str, dirs: list[Path]) -> set[str]:
    """`\\input{bolum/giris}` hangi dosyaları gösterebilir (uzantılı/uzantısız, iki klasörden).
    Güvensiz başvuru (`//sunucu/pay/x`, mutlak yol, `..`) hiç çözülmez: `resolve()` UNC yolunda
    daha derleme başlamadan SMB bağlantısı açardı (GUVENLIK_DENETIM_RAPORU.md, L-02)."""
    out = set()
    for d in dirs:
        q = safe_relative(d, ref)
        if q is None:
            return set()
        out.add(_key(q))
        out.add(_key(Path(str(q) + ".tex")))
    return out


def find_main(root: Path, preferred: str | None = None) -> tuple[Path, list[str]]:
    """Derlenecek ana .tex dosyası ve (birden çok aday varsa) bir uyarı."""
    texs = _tex_files(root)
    if not texs:
        raise TooliaError("Projede .tex dosyası yok.")
    rel = {p: p.relative_to(root).as_posix() for p in texs}
    if preferred:
        want = preferred.strip().replace("\\", "/").strip("/").lower()
        hits = ([p for p in texs if rel[p].lower() == want]
                or [p for p in texs if p.name.lower() == want])
        if not hits:
            raise TooliaError(f"Ana dosya bulunamadı: {preferred}. Projedeki .tex dosyaları: "
                              + ", ".join(rel[p] for p in texs[:10]))
        return hits[0], []
    codes = {p: _code(_read(p)) for p in texs}
    # Başka bir dosyanın \input / \include ettiği dosya ana dosya değildir. Gerçek göreli yol
    # eşleştirilir: kökteki main.tex, sub/main.tex'i içe alıyor diye kendini elemesin.
    included_by: dict[str, set[Path]] = {}
    for p, code in codes.items():
        for ref in _INCLUDES.findall(code):
            for target in _ref_targets(ref, [p.parent, root]):
                included_by.setdefault(target, set()).add(p)
    candidates = []
    for p in texs:
        m = _DOCCLASS.search(codes[p])
        if m:
            subfile = m.group(2).strip() in ("subfiles", "standalone")
            included = bool(included_by.get(_key(p), set()) - {p})
            stem = p.stem.lower()
            name_rank = 0 if stem == "main" else 1 if stem in _MAIN_NAMES else 2
            pulls = bool(_INCLUDES.search(codes[p]) or _BIBREF.search(codes[p]))
            candidates.append((subfile, included, name_rank, not pulls,
                               len(rel[p].split("/")), -len(codes[p]), rel[p], p))
    if not candidates:
        if len(texs) == 1:
            return texs[0], []
        raise TooliaError("Projede \\documentclass içeren bir .tex dosyası bulunamadı; ana "
                          "dosyanın adını yaz.")
    candidates.sort()
    main = candidates[0][-1]
    others = [c[-2] for c in candidates[1:] if not c[0] and not c[1]]
    notes = []
    if others:
        shown = ", ".join(others[:5]) + (" …" if len(others) > 5 else "")
        notes.append(f"Ana dosya olarak {rel[main]} derlendi (başka adaylar: {shown}). "
                     "Başkası gerekiyorsa ana dosyanın adını yaz.")
    return main, notes


def _engine_sources(main: Path) -> str:
    """Derleyici seçimi için bakılacak kod: ana dosya, onun doğrudan içe aldığı dosyalar ve
    projedeki .sty/.cls (Overleaf tez şablonlarında fontspec çoğu zaman preamble.tex ya da
    özel sınıf dosyasındadır)."""
    code = _code(_read(main))
    parts = [code]
    base = main.parent.resolve()

    # Başvuru dosya sistemine verilmeden önce yazımıyla denetlenir: UNC yolunda `is_file()` bile
    # SMB bağlantısı açar; paket adlarında klasör denetimi hiç yoktu (L-02).
    def local(raw: str) -> Path | None:
        p = safe_relative(main.parent, raw)
        if p is None or not p.is_file():
            return None
        return p if p.resolve().is_relative_to(base) else None

    for ref in _INCLUDES.findall(code)[:50]:
        for target in (local(ref), local(ref.strip() + ".tex")):
            if target:
                parts.append(_code(_read(target)))
                break
    names = {n.strip() for group in _PACKAGES.findall(code) for n in group.split(",")}
    if m := _DOCCLASS.search(code):
        names.add(m.group(2).strip())
    for n in sorted(names)[:100]:
        for ext in (".sty", ".cls"):
            if n and (target := local(n + ext)):
                parts.append(_code(_read(target)))
    return "\n".join(parts)


def pick_engine(source: str, extra: str = "") -> str:
    """`% !TEX program = xelatex` yorumu (ilk satırlarda); yoksa paketlere bakılır (Overleaf'in
    varsayılanı pdfLaTeX'tir ama fontspec'li bir belge onunla derlenmez). `extra`: içe alınan
    dosyalar ve projedeki .sty/.cls (yorumsuz)."""
    for line in source.splitlines()[:MAGIC_LINES]:
        if (m := _MAGIC.match(line)) and m.group(1).lower() in ENGINES:
            return m.group(1).lower()
    code = _code(source) + "\n" + extra
    if re.search(r"\\(?:usepackage|RequirePackage)(?:\[[^\]]*\])?\{[^}]*\b(?:luacode|luatexbase|"
                 r"luaotfload)\b", code) or "\\directlua" in code:
        return "lualatex"
    if re.search(r"\\(?:usepackage|RequirePackage)(?:\[[^\]]*\])?\{[^}]*\b(?:fontspec|"
                 r"unicode-math|polyglossia|xeCJK)\b", code):
        return "xelatex"
    return "pdflatex"


# --- günlük (log) okuma ------------------------------------------------------------------------

@dataclass
class TexError:
    message: str
    file: str | None = None
    line: int | None = None
    context: str | None = None

    def __str__(self) -> str:
        where = (f"{self.file}, satır {self.line}: " if self.file and self.line else
                 f"Satır {self.line}: " if self.line else "")
        text = where + _friendly(self.message)
        return text + (f" ({self.context})" if self.context else "")


_FILE_LINE = re.compile(r"^(?P<file>(?:\.{1,2}[\\/]|[A-Za-z]:[\\/])?[^\s:][^:\n]*?\.(?:tex|sty|"
                        r"cls|bbl|aux|toc|ldf|def|cfg|clo|fd|ltx|lbx|cbx|bbx)):(?P<line>\d+): "
                        r"(?P<msg>.+)$", re.IGNORECASE)
_CONTEXT = re.compile(r"^l\.(\d+)\s?(.*)$")
# Paket hatasının devam satırları: "(fontspec)                 or LuaTeX ..."
_CONTINUATION = re.compile(r"^\(([\w@.-]+)\)\s+(.*)$")


def _friendly(msg: str) -> str:
    msg = msg.strip()
    if m := re.search(r"File [`']([^`']+)' not found", msg):
        name = m.group(1)
        kind = "paket" if name.endswith((".sty", ".cls")) else "dosya"
        return f"Eksik {kind}: {name}"
    if "shell-escape" in msg or "shell escape" in msg.lower():
        return ("Bu belge kabuk komutu (shell-escape) isteyen bir paket kullanıyor (ör. minted, "
                "svg). Toolia güvenlik için kabuk komutlarını kapatır; minted yerine listings "
                "kullanabilir ya da bu belgeyi Overleaf'te derleyebilirsin")
    if re.search(r"(fontspec|unicode-math|polyglossia)\S* package requires either XeTeX or "
                 r"LuaTeX|requires (?:either )?XeTeX or LuaTeX", msg):
        return ("Bu belge XeLaTeX ya da LuaLaTeX ister (fontspec); derleyiciyi Otomatik ya da "
                "XeLaTeX seç")
    if m := re.search(r"The font \"([^\"]+)\" cannot be found", msg):
        return (f"Yazı tipi bulunamadı: {m.group(1)} (bu bilgisayarda kurulu değil; kur ya da "
                "belgede başka bir yazı tipi seç)")
    if msg.startswith("Undefined control sequence"):
        return "Tanımsız komut (yazım hatası ya da eksik \\usepackage)"
    if msg.startswith("Missing $ inserted"):
        return "Matematik kipi dışında matematik karakteri ($ eksik)"
    if m := re.match(r"(?:Fatal )?Package (\S+) Error: (.+)", msg):
        return f"{m.group(1)} paketi: {m.group(2)}"
    if m := re.match(r"LaTeX Error: (.+)", msg):
        return m.group(1)
    return msg


def _short(path: str) -> str:
    path = path.replace("\\", "/")
    return path[2:] if path.startswith("./") else path


_NOISE = ("Emergency stop", "==> Fatal error occurred", "Job aborted", "job aborted")


def _relative(path: str, base: Path | None) -> str:
    """Günlükteki dosya yolunu gösterim için kısaltır. Yol belgenin etkileyebildiği günlükten
    gelir (`\\immediate\\write-1{//sunucu/s/x.tex:1: e}`): dosya sistemine HİÇ verilmez, yalnız
    yazımla karşılaştırılır (K1; `resolve()` ağ yolunda SMB bağlantısı açıyordu)."""
    path = _short(path)
    if is_network_path(path):
        return PurePosixPath(path).name
    if base is not None:
        if (rel := safe_relative(base, path)) is not None:
            return rel.relative_to(base).as_posix()
        if re.match(r"^[A-Za-z]:/", path):
            # Proje içindeki tam yol (MiKTeX çoğu zaman böyle yazar): yazımla karşılaştırılır.
            full = Path(os.path.normpath(path))
            with contextlib.suppress(OSError):
                for root in (base, base.resolve()):  # taban bizim klasörümüz
                    if full.is_relative_to(root):
                        return full.relative_to(root).as_posix()
        # Paket dosyası: tam yol yerine yalnız adı (MiKTeX "C:/...", TeX Live "/usr/share/...").
        if path.startswith("/") or re.match(r"^[A-Za-z]:/", path):
            return PurePosixPath(path).name
    return path


def parse_errors(log: str, base: Path | None = None) -> list[TexError]:
    """Günlükteki hatalar, sırayla. `-file-line-error` ile hatalar `dosya:satır: ileti`
    biçimindedir (MiKTeX paket dosyalarında `C:\\...\\x.sty:12:` tam Windows yolu yazar);
    bazıları (ölümcül olanlar) hâlâ `! ileti` ile başlar. Dosya yolu `base`'e göre gösterilir."""
    lines = log.splitlines()
    errors: list[TexError] = []
    for i, line in enumerate(lines):
        err = None
        if m := _FILE_LINE.match(line):
            err = TexError(m.group("msg"), _relative(m.group("file"), base),
                           int(m.group("line")))
        elif line.startswith("! "):
            err = TexError(line[2:])
        if err is None:
            continue
        if err.message.strip().startswith(_NOISE):
            # "./a.tex:4: Emergency stop." önceki hatanın hangi dosyada olduğunu söyler.
            if errors and errors[-1].file is None and err.file:
                errors[-1].file = err.file
            continue
        for nxt in lines[i + 1:i + 6]:
            if c := _CONTINUATION.match(nxt):
                err.message = err.message.rstrip() + " " + c.group(2).strip()
            else:
                break
        for nxt in lines[i + 1:i + 12]:
            if c := _CONTEXT.match(nxt):
                err.line = err.line or int(c.group(1))
                snippet = c.group(2).strip()
                # Eksik paket bağlamı ("\begin") yanıltıcı: TeX bir sonraki satırı gösterir.
                if snippet and "not found" not in err.message:
                    err.context = snippet[-60:]
                break
        if errors and str(errors[-1]) == str(err):
            continue
        errors.append(err)
    return errors


def _clean_label(name: str) -> str:
    """babel kısaltmaları etkinken etiket adı açılmış komutlarla gelir:
    'fig\\relax \\unskip ... \\kern +.1667em\\relax :grafik' → 'fig:grafik'."""
    if "\\" not in name:
        return name
    name = re.sub(r"\\[A-Za-z@]+|\\.", " ", name)
    name = re.sub(r"[+-]?\d*\.?\d+(?:em|pt|ex)", " ", name)
    return re.sub(r"\s+", "", name)


def log_warnings(log: str, *, bib_failed: bool = False) -> list[str]:
    out = []
    cites = sorted(set(re.findall(r"Citation [`']([^`']+)' (?:on page \d+ )?undefined", log)))
    if cites:
        shown = ", ".join(cites[:5]) + (" …" if len(cites) > 5 else "")
        out.append(f"Tanımsız kaynak (atıf) {len(cites)} tane: {shown}."
                   + ("" if bib_failed else " .bib dosyası projede mi?"))
    refs = sorted({_clean_label(r) for r in
                   re.findall(r"Reference [`']([^']+)' on page \d+ undefined", log)})
    if refs:
        shown = ", ".join(refs[:5]) + (" …" if len(refs) > 5 else "")
        out.append(f"Tanımsız etiket (\\ref) {len(refs)} tane: {shown}.")
    missing_ind = sorted(set(re.findall(r"No file ([^\s]+\.ind)\.", log)))
    if missing_ind:
        out.append(f"Dizin oluşturulamadı: {', '.join(missing_ind)}.")
    return out


# babel'in Türkçe (ve birkaç başka dilin) kısaltmaları = : ! karakterlerini etkin yapar; bu,
# cleveref, biblatex ve \includegraphics[width=...] gibi yerlerde garip hatalara yol açar.
_SHORTHAND_ERRORS = ("Missing \\endcsname inserted", "Missing number, treated as zero",
                     "keyval Error", "Package keyval Error", "Argument of \\@sect")
_BABEL = re.compile(r"\\usepackage\s*(?:\[([^\]]*)\])?\s*\{[^}]*\bbabel\b[^}]*\}")
_CLASS_OPTS = re.compile(r"\\documentclass\s*\[([^\]]*)\]")


_OUTSIDE_REF = re.compile(r"File `((?:\.\./|/|[A-Za-z]:[/\\]|~)[^']*)' not found")


def outside_project_hint(log: str) -> str | None:
    """TeX Live'da `openin_any=p` (L-05) üst klasöre (`../`) ve mutlak yola erişimi kapatır;
    "dosya bulunamadı" hatasının nedeni bu olabilir."""
    m = _OUTSIDE_REF.search(log)
    if not m:
        return None
    return (f"'{m.group(1)}' açılmadı: güvenlik için TeX yalnız ana dosyanın klasöründeki ve "
            "alt klasörlerindeki dosyaları okuyabilir. Ana dosya bir alt klasördeyse onu proje "
            "köküne taşı ya da dosyayı ana dosyanın yanına koy.")


def babel_shorthand_hint(sources: list[str], errors: list[TexError], log: str) -> str | None:
    suspicious = (any(e.message.startswith(_SHORTHAND_ERRORS) or "keyval Error" in e.message
                      for e in errors)
                  or bool(re.search(r"Reference [`'][^']*\\relax", log)))
    if not suspicious:
        return None
    for text in sources:
        code = _code(text)
        m = _BABEL.search(code)
        if not m:
            continue
        opts = m.group(1) or ""
        cls = _CLASS_OPTS.search(code)
        # Türkçe babel'e ya da sınıfa verilebilir: \documentclass[turkish]{...}\usepackage{babel}
        if re.search(r"\bturkish\b", opts + "," + (cls.group(1) if cls else "")) and \
                "shorthands" not in opts:
            return ("Türkçe babel'in kısaltmaları (= : ! karakterleri) bu hatalara yol açıyor "
                    "olabilir: \\usepackage[turkish,shorthands=off]{babel} yazmayı dene.")
    return None


def _bitmap_font_warning(pdf: Path) -> list[str]:
    try:
        with pymupdf.open(pdf) as doc:
            for page in doc.pages(0, min(doc.page_count, 20)):
                if any(f[2] == "Type3" for f in page.get_fonts()):
                    fix = ("miktex packages install cm-super" if engines.on_windows()
                           else "sudo apt install cm-super")
                    return ["PDF'te bitmap (Type 3) yazı tipi var: yakınlaştırınca bulanık "
                            "görünür, Türkçe harfler aranamaz ya da kopyalanamaz. Çoğunlukla "
                            f"cm-super eksiktir ({fix}); ya da belgeye \\usepackage{{lmodern}} "
                            "ekle."]
    except Exception:  # yalnız bilgi amaçlı
        return []
    return []


# --- derleme -----------------------------------------------------------------------------------
# latexmk kullanılmaz: MiKTeX'teki latexmk Perl ister ve MiKTeX Perl getirmez (denendi: Git'in
# Perl'i PATH'te değilse "could not find the script engine 'perl'"). latexmk'nin -norc ile
# yaptığının aynısı burada: motor → (biber | bibtex) → makeindex → gerektikçe yeniden motor.

MAX_PASSES = 5
_RERUN = re.compile(r"Rerun to get|Label\(s\) may have changed|Please rerun LaTeX|"
                    r"Rerun LaTeX|Table widths have changed", re.IGNORECASE)
# biblatex "Please (re)run Biber on the file: / (biblatex) main / (biblatex) and rerun LaTeX
# afterwards." der; biber zaten çalıştı (ya da başarısız oldu), yalnız TeX'i yeniden çalıştırmak
# bir şey değiştirmez. Yalnız bu uyarının kendi satırları atılır (araya giren başka uyarı değil).
_BIBER_REQUEST = re.compile(r"Please \(re\)run Biber on the file:(?:\n\(biblatex\)[^\n]*){1,4}")


def _needs_rerun(log: str) -> bool:
    return bool(_RERUN.search(_BIBER_REQUEST.sub("", log)))


_BIBDATA = re.compile(r"\\bibdata\{")
# TeX dosya adı olarak almadığı başlangıçlar: seçenek (-), biçim dosyası (&), ini kipi (*).
_UNSAFE_MAIN_START = ("-", "&", "*", "\\")


# TeX, biber, bibtex, makeindex ve Ghostscript'e geçen ortam (GUVENLIK_DENETIM_RAPORU.md, L-05).
# Yalnız işletim sisteminin ve TeX dağıtımının çalışması için gerekenler geçer:
# - Kullanıcının sırları (AWS_*, GITHUB_TOKEN, API anahtarları) belgeye ulaşmasın: LuaLaTeX
#   `os.getenv` ile okuyup PDF'e ya da biber kaynağına koyabilir.
# - TEXMFCNF, TEXINPUTS, DVIPDFMXINPUTS, BIBINPUTS, PERL5LIB, PERL5OPT, GS_OPTIONS taşınmasın:
#   içinde `.` varsa projeye konan texmf.cnf / dvipdfmx.cfg okunur, Perl ve Ghostscript
#   seçenekleri değişir.
_ENV_KEEP = {
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR",
    "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "USERNAME", "USER", "LOGNAME", "APPDATA",
    "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
    "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432", "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE", "OS", "LANG", "LANGUAGE", "TZ", "SOURCE_DATE_EPOCH",
}
_ENV_KEEP_PREFIX = ("LC_", "XDG_", "FONTCONFIG_", "MIKTEX_")
# TeX Live (kpathsea) bunları ortamdan da okur; MiKTeX yok sayar. openin_any=p: mutlak yol, `..`
# ve gizli dosya okunmaz (varsayılan `a`: belge `\input{/etc/passwd}` ile her dosyayı okuyordu).
_ENV_FORCE = {"openin_any": "p", "openout_any": "p", "shell_escape": "f",
              "max_print_line": "1000"}  # son satır: günlük satırları 79 karakterde bölünmesin
# pdfTeX/XeTeX `p` iken TeX ağacındaki dosyaya "genişletilmiş denetimle" izin verir; LuaTeX'in
# `io.open`'ı (luaotfload, ScriptExtensions.txt) ve makeindex (`-s nomencl.ist`) vermez: ikisi de
# mutlak yoldan okuyamayıp düşüyordu. Bunlar `r` ile çalışır (nokta dosyaları yine kapalı).
# makeindex'e belgeden yalnız güvenli adlar gider; LuaLaTeX mutlak yoldan okuyabilir (MiKTeX'te
# zaten öyle; LaTeX telefon modunda kapalı; GUVENLIK_KURALLARI.md bilinen borç).
_OPENIN_RESTRICTED = frozenset({"lualatex", "luatex", "luahbtex", "makeindex"})
# Motor dışında çalıştırılan MiKTeX programları. MiKTeX'in ortak seçeneği
# `--miktex-disable-installer`ı tanır (2026-12-04, MiKTeX 26.5: makeindex ve bibtex kabul ediyor,
# tanımsız `--miktex-x`i reddediyor; xdvipdfmx tanımadığı seçeneği yok sayıyor). biber MiKTeX
# programı değil, almaz.
_MIKTEX_TOOLS = frozenset({"bibtex", "makeindex", "xdvipdfmx"})


def tex_environment(bin_dir: Path, base: dict[str, str] | None = None) -> dict[str, str]:
    """TeX araçlarına verilecek temiz ortam (izin listesi; bkz. `_ENV_KEEP`)."""
    env = {}
    for key, value in (os.environ if base is None else base).items():
        upper = key.upper()
        if upper in _ENV_KEEP or (upper.startswith(_ENV_KEEP_PREFIX) and "UNSAFE" not in upper):
            env[key] = value
    # Motor kendi yardımcılarını adıyla çağırır: yeni kurulan MiKTeX henüz PATH'te olmayabilir.
    path_key = next((k for k in env if k.upper() == "PATH"), "PATH")
    env[path_key] = str(bin_dir) + os.pathsep + env.get(path_key, "")
    env.update(_ENV_FORCE)
    return env


# Derleme klasöründe (TeX'in çalışma klasörü) bulunmaması gereken dosyalar: MiKTeX yardımcı
# programları adıyla çağırır ve önce çalışma klasörüne bakar; DLL'ler de oradan yüklenebilir.
PROGRAM_SUFFIXES = (".exe", ".com", ".dll", ".bat", ".cmd", ".scr", ".cpl", ".pif")


def ps_conversion_command(ghostscript: str | Path | None, bin_dir: Path) -> str:
    """xdvipdfmx'in EPS/PS çevirme komutu (`-D`): programı TAM yolla gösterir, böylece
    çalışma klasörüne konan bir program aranmaz. Ghostscript yoksa (ya da yolu boşluksuz
    yazılamıyorsa) var olmayan bir tam yol: EPS dahil edilemez, başka program da çalışmaz."""
    program = str(ghostscript) if ghostscript else ""
    if program and " " in program and engines.on_windows():
        program = _short_path(program)  # MiKTeX şablondaki tırnaklı program yolunu çözmüyor
    if not program or " " in program or not Path(program).is_absolute():
        program = str(bin_dir / "toolia-ghostscript-yok.exe")
    q = '"' if engines.on_windows() else "'"
    return (f"{program} -q -dSAFER -dNOPAUSE -dBATCH -dEPSCrop -sDEVICE=pdfwrite "
            f"-dCompatibilityLevel=%v -dAutoRotatePages=/None {q}-sOutputFile=%o{q} {q}%i{q} "
            "-c quit")


def _short_path(path: str) -> str:
    """Windows'un boşluksuz kısa (8.3) yolu; alınamazsa olduğu gibi."""
    import ctypes

    buf = ctypes.create_unicode_buffer(1024)
    try:
        n = ctypes.windll.kernel32.GetShortPathNameW(path, buf, len(buf))
    except (AttributeError, OSError):
        return path
    return buf.value if 0 < n < len(buf) else path


class _DiskGuard:
    """Bir derleme adımı sürerken klasörün büyümesine ve boş alana belirli aralıkla bakar."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.start = self._size()
        self.next = time.monotonic() + DISK_CHECK_S
        self.problem: str | None = None

    def _size(self) -> int:
        total = 0
        for p in self.folder.rglob("*"):
            with contextlib.suppress(OSError):
                if p.is_file() and not p.is_symlink():
                    total += p.stat().st_size
        return total

    def exceeded(self) -> bool:
        if self.problem or time.monotonic() < self.next:
            return self.problem is not None
        self.next = time.monotonic() + DISK_CHECK_S
        grown = self._size() - self.start
        free = shutil.disk_usage(self.folder).free if self.folder.exists() else None
        if grown > MAX_COMPILE_GROWTH_BYTES:
            self.problem = (f"Derleme {grown // 2**20} MB dosya yazdı ve durduruldu; belge "
                            "diski dolduruyor olabilir (sonsuz \\write döngüsü).")
        elif free is not None and free < MIN_FREE_BYTES:
            self.problem = ("Diskte yer kalmadı; derleme durduruldu. Biraz yer açıp yeniden "
                            "dene.")
        return self.problem is not None


class _Runner:
    """Derleme adımlarını tek süre sınırı içinde çalıştırır."""

    def __init__(self, tex: Path, cwd: Path, report: Progress,
                 ghostscript: str | Path | None = None, *, offline: bool = False) -> None:
        self.tex_path = tex
        self.bin = tex.parent
        self.cwd = cwd
        self.report = report
        self.offline = offline
        self.deadline = time.monotonic() + TIMEOUT_S
        self.env = tex_environment(self.bin)
        self.miktex = engines.is_miktex(tex)
        self.steps = 0
        self.ps_command = ps_conversion_command(ghostscript, self.bin)

    def tool(self, name: str) -> Path | None:
        return engines.latex_engine_path(self.tex_path, name)

    def remaining(self, limit: float | None = None) -> float:
        """Kalan süre (en çok `limit`); bittiyse `proc.TimedOut`."""
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise proc.TimedOut()
        return min(left, limit) if limit else left

    def run(self, exe: Path, args: list[str], label: str,
            env: dict[str, str] | None = None) -> tuple[int, str]:
        self.steps += 1
        self.report(min(0.9, 0.05 + 0.13 * self.steps), f"{label} ({self.steps}. adım)")
        guard = _DiskGuard(self.cwd)
        cancelled = proc.cancel_check()
        env = env or self.env
        if exe.stem.lower() in _OPENIN_RESTRICTED and env.get("openin_any") == "p":
            env = env | {"openin_any": "r"}
        if self.miktex and self.offline and exe.stem.lower() in _MIKTEX_TOOLS:
            # Çevrimdışı mod: MiKTeX'in "eksik paketi kendiliğinden kur" ayarı (configure_miktex
            # açar) motorun yanında bu araçlarda da kapanır (K6, K9). Motorun kendisi
            # `--disable-installer` alır (`tex`).
            args = ["--miktex-disable-installer", *args]
        try:
            # stdin kapalı: TeX hiçbir durumda girdi beklerken takılmasın.
            return proc.run_lines([str(exe), *args], timeout=self.remaining(),
                                  on_line=lambda _l: None, cwd=self.cwd, env=env,
                                  stdin=subprocess.DEVNULL,
                                  should_cancel=lambda: cancelled() or guard.exceeded())
        except proc.Cancelled:
            if guard.problem:
                raise TooliaError(guard.problem) from None
            raise
        except FileNotFoundError as e:
            raise TooliaError(f"{exe.name} başlatılamadı: {exe}") from e

    def tex(self, exe: Path, main: Path) -> tuple[int, str]:
        args = ["-interaction=nonstopmode", "-file-line-error", "-no-shell-escape"]
        if self.miktex:
            # MiKTeX "eksik paketi sor" ayarındaysa görünmez pencerede takılır: sormadan kursun.
            # Çevrimdışı modda paket indirme kapatılır.
            args.append("--disable-installer" if self.offline else "--enable-installer")
            if exe.stem.lower() != "lualatex":  # MiKTeX'in lualatex'i bu seçeneği tanımıyor
                args.append("-max-print-line=1000")
        if exe.stem.lower() == "lualatex":
            # luasocket kapalı. Güncel LuaTeX'te kabuk kapalıyken zaten kapalı; eski sürümlerde
            # (< 1.17, CVE-2023-32668) belge ağa çıkabiliyordu (GUVENLIK_DENETIM_RAPORU.md, L-04).
            args.append("--nosocket")
        if exe.stem.lower() != "xelatex":
            return self.run(exe, [*args, main.name], exe.stem)
        # XeLaTeX PDF'i sürücüsünü (xdvipdfmx) ADIYLA çağırarak yazar; xdvipdfmx de EPS/PS'yi
        # "mgs.exe …" ile çevirir. MiKTeX programı önce çalışma klasöründe (projede) arar:
        # projeye konan mgs.exe çalıştı. MiKTeX'in mgs'si de 9.25 (2018). Bu yüzden XeLaTeX
        # yalnız .xdv yazar; sürücü tam yolla, PS çevirisi Toolia'nın Ghostscript'iyle (tam yol,
        # sürüm denetimli, -dSAFER) çalışır.
        code, tail = self.run(exe, [*args, "-no-pdf", main.name], exe.stem)
        xdv = main.with_suffix(".xdv")
        if not (self.cwd / xdv.name).is_file():  # ölümcül hata: sürücüye iş yok
            return code, tail
        driver = self.tool("xdvipdfmx")
        if driver is None:
            raise TooliaError("xdvipdfmx bu bilgisayarda yok; XeLaTeX PDF yazamaz. TeX dağıtımına "
                              "ekle ya da başka motor seç.")
        d_code, d_tail = self.run(driver, ["-q", "-D", self.ps_command, "-o",
                                           main.with_suffix(".pdf").name, xdv.name], "xdvipdfmx")
        return (code, tail) if d_code == 0 else (d_code, d_tail)


def _read_tail(path: Path) -> str:
    """Motorun yazdığı günlüğün en çok son `MAX_LOG_BYTES` baytı (yoksa "")."""
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - MAX_LOG_BYTES))
            data = f.read(MAX_LOG_BYTES)
    except OSError:
        return ""
    # read_text gibi evrensel satır sonu: MiKTeX günlüğü CRLF, ayrıştırıcılar "\n" bekler.
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")


def _read_log(main: Path, unwrap: bool = False) -> str:
    text = _read_tail(main.with_suffix(".log"))
    return _unwrap(text) if unwrap else text


def _unwrap(log: str, width: int = 79) -> str:
    """TeX günlük satırlarını `width` karakterde böler (MiKTeX'in lualatex'i -max-print-line
    almıyor); tam `width` uzunluğundaki satırı sonrakiyle birleştirir."""
    out: list[str] = []
    carry = ""
    for line in log.splitlines():
        line = carry + line
        if len(line) % width == 0 and line:
            carry = line
            continue
        carry = ""
        out.append(line)
    if carry:
        out.append(carry)
    return "\n".join(out)


# --- MiKTeX ayarları ---------------------------------------------------------------------------
# Taze MiKTeX'te cm-super yok: T1 kodlamalı belgeler (Overleaf şablonlarının çoğu) bitmap
# yazı tipiyle çıkar, yakınlaştırınca bulanık görünür. MiKTeX'in "eksik paketi kur" ayarı da
# "önce sor" olabilir; motorlara --enable-installer verilir, bibtex/biber için ayar da açılır.

_CM_SUPER_LOCK = threading.Lock()
_CM_SUPER_CHECKED: set[str] = set()  # kurulu olduğu bilinen (ya da bilinemeyen) TeX'ler
_CM_SUPER_FAILED: dict[str, float] = {}  # başarısız denemenin zamanı: hemen yeniden denenmez
CM_SUPER_RETRY_S = 60 * 60


def has_cm_super(tex: Path, timeout: float = 30) -> bool | None:
    """cm-super kurulu mu? Bilinemiyorsa None."""
    kpse = engines.latex_engine_path(tex, "kpsewhich")
    if kpse is None:
        return None
    try:
        r = proc.run([str(kpse), "sfrm1000.pfb"], timeout=timeout, stdin=subprocess.DEVNULL)
    except (proc.TimedOut, OSError):
        return None
    return r.returncode == 0 and bool((r.stdout or b"").strip())


def install_miktex_package(tex: Path, package: str, timeout: float = 15 * 60) -> bool:
    """MiKTeX paketini kurar (zaten kuruluysa da True). `timeout` bütün denemeler için toplam."""
    deadline = time.monotonic() + timeout
    attempts = []
    if miktex := engines.latex_engine_path(tex, "miktex"):
        attempts.append([str(miktex), "packages", "install", package])
    if mpm := engines.latex_engine_path(tex, "mpm"):
        attempts.append([str(mpm), f"--install={package}"])
    for args in attempts:
        left = deadline - time.monotonic()
        if left <= 0:
            break
        try:
            r = proc.run(args, timeout=left, stdin=subprocess.DEVNULL)
        except (proc.TimedOut, OSError):
            continue
        text = ((r.stdout or b"") + (r.stderr or b"")).decode("utf-8", "replace").lower()
        if r.returncode == 0 or "already installed" in text:
            return True
        logger.warning("MiKTeX paketi kurulamadı (%s): %s", package, text[-500:])
    return False


def configure_miktex(tex: Path) -> list[str]:
    """Yeni kurulan MiKTeX'i hazırlar: eksik paketler sormadan insin, cm-super kurulsun.
    Sorunları uyarı olarak döndürür (kurulumu başarısız saymaz)."""
    notes = []
    if initexmf := engines.latex_engine_path(tex, "initexmf"):
        try:
            proc.run([str(initexmf), "--set-config-value=[MPM]AutoInstall=1"], timeout=60,
                     stdin=subprocess.DEVNULL)
        except (proc.TimedOut, OSError):
            notes.append("MiKTeX'te eksik paketlerin kendiliğinden kurulması açılamadı; MiKTeX "
                         "Console → Ayarlar'dan 'Always install missing packages' seç.")
    if not install_miktex_package(tex, "cm-super"):
        notes.append(CM_SUPER_HINT)
    else:
        with _CM_SUPER_LOCK:
            _CM_SUPER_CHECKED.add(str(tex))
    # biber ilk çalıştırmada kendini açar (~100 MB, birkaç dakika); bunu kurulumda yapalım ki
    # ilk kaynakçalı derleme takılmış gibi görünmesin. Başarısızlığı önemsiz.
    if biber := engines.latex_engine_path(tex, "biber"):
        with contextlib.suppress(proc.TimedOut, OSError):
            proc.run([str(biber), "--version"], timeout=10 * 60, stdin=subprocess.DEVNULL)
    return notes


CM_SUPER_HINT = ("cm-super yazı tipleri kurulamadı; T1 kodlamalı belgeler bulanık (bitmap) "
                 "yazı tipiyle çıkabilir. Elle: miktex packages install cm-super")


def _ensure_cm_super(runner: _Runner) -> list[str]:
    """MiKTeX'te cm-super yoksa pdfLaTeX derlemesinden önce kurmayı dener. Kilit: aynı anda iki
    iş kurmaya çalışmasın, ikinci iş kurulum bitene kadar beklesin. Başarısız deneme bir saat
    içinde yinelenmez; başarı ya da "zaten kurulu" kalıcıdır."""
    key = str(runner.tex_path)
    if not runner.miktex:
        return []
    with _CM_SUPER_LOCK:
        if key in _CM_SUPER_CHECKED:
            return []
        if time.monotonic() - _CM_SUPER_FAILED.get(key, -CM_SUPER_RETRY_S) < CM_SUPER_RETRY_S:
            return [CM_SUPER_HINT]
        present = has_cm_super(runner.tex_path, timeout=runner.remaining(30))
        if present is not False:
            _CM_SUPER_CHECKED.add(key)
            return []
        runner.report(0.03, "Yazı tipleri (cm-super) kuruluyor; yalnız ilk seferde")
        if install_miktex_package(runner.tex_path, "cm-super",
                                  timeout=runner.remaining(15 * 60)):
            _CM_SUPER_CHECKED.add(key)
            _CM_SUPER_FAILED.pop(key, None)
            return []
        _CM_SUPER_FAILED[key] = time.monotonic()
        return [CM_SUPER_HINT]


# --- EPS şekiller ------------------------------------------------------------------------------
# pdfLaTeX / LuaLaTeX EPS'yi okuyamaz; epstopdf paketi çevirmek için kabuk komutu ister, o da
# kapalı. epstopdf, çevrilmiş dosya (`ad-eps-converted-to.pdf`) zaten varsa onu kullanır: biz
# Ghostscript ile (-dSAFER) önceden çeviririz. Yollar mutlak verilir (ad `-` ya da `@` ile
# başlasa da seçenek sanılmasın); `%` içeren çıktı adı Ghostscript'te sayfa biçimi olarak
# açıldığı için önce geçici adla yazılıp taşınır.

MAX_EPS = 200
EPS_TIMEOUT_S = 120


def _convert_eps(root: Path, ghostscript: str | Path | None, runner: _Runner) -> list[str]:
    eps_files = [p for p in root.rglob("*") if p.suffix.lower() == ".eps" and p.is_file()]
    todo = [p.resolve() for p in eps_files
            if not p.with_name(p.stem + "-eps-converted-to.pdf").exists()]
    if not todo:
        return []
    if not ghostscript:
        return [f"Projede {len(todo)} EPS şekil var; çevirmek için Ghostscript gerekiyor (Ayarlar "
                "→ Motorlar). EPS şekiller PDF'te eksik olabilir."]
    failed = []
    runner.report(0.03, f"{len(todo)} EPS şekil PDF'e çevriliyor")
    for i, eps in enumerate(todo[:MAX_EPS]):
        target = eps.with_name(eps.stem + "-eps-converted-to.pdf")
        # Çıktı adı göreli ve sabit (cwd=eps.parent): Ghostscript -sOutputFile'daki "%"yi kalıp
        # sayar; klasör yolunda "%" olabilir (D-01).
        tmp = eps.with_name(f"toolia-eps-{i}.pdf")
        try:
            r = proc.run([str(ghostscript), "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dEPSCrop",
                          "-sDEVICE=pdfwrite", f"-sOutputFile={tmp.name}", "-f", str(eps)],
                         timeout=runner.remaining(EPS_TIMEOUT_S), stdin=subprocess.DEVNULL,
                         cwd=eps.parent, env=runner.env)  # temiz ortam: GS_OPTIONS yok (L-05)
            if r.returncode != 0 or not _valid_pdf(tmp):
                failed.append(eps.name)
            elif tmp != target:
                os.replace(tmp, target)
        except OSError:
            failed.append(eps.name)
        except proc.TimedOut:
            tmp.unlink(missing_ok=True)
            if runner.deadline <= time.monotonic():
                raise
            failed.append(eps.name)
        if eps.name in failed:
            tmp.unlink(missing_ok=True)
            target.unlink(missing_ok=True)
    notes = []
    if failed:
        notes.append(f"EPS şekil çevrilemedi: {', '.join(failed[:5])}"
                     + (" …" if len(failed) > 5 else ""))
    if len(todo) > MAX_EPS:
        notes.append(f"Yalnız ilk {MAX_EPS} EPS şekil çevrildi.")
    return notes


def compile_project(root: Path, main: Path, out: Path, *, tex: str | Path,
                    engine: str = "auto", on_progress: Progress | None = None,
                    ghostscript: str | Path | None = None,
                    offline: bool = False) -> TexResult:
    """`main`'i (root altında) derler, PDF'i `out`'a koyar. `tex`: pdflatex'in yolu (öbür
    motorlar ve bibtex/biber/makeindex onun yanında ya da PATH'te aranır). `ghostscript`: EPS
    şekilleri PDF'e çevirmek için. `offline`: MiKTeX'in eksik paket indirmesini kapatır."""
    report = on_progress or (lambda _f, _m: None)
    tex = Path(tex)
    # Baştaki boşluk: TeX onu atlayıp `&`/`*`/`\` işler. `...tex` adının kökü `..` olur ve
    # biber/bibtex/makeindex'e öyle geçerdi (GUVENLIK_DENETIM_RAPORU.md, L-06).
    if (main.name.lstrip().startswith(_UNSAFE_MAIN_START) or "%" in main.name
            or main.name != main.name.strip() or main.name.startswith(".")
            or main.stem in ("", ".", "..")):
        raise TooliaError(f"Ana dosyanın adı '{main.name}' TeX'te seçenek gibi okunur; dosyayı "
                          "yeniden adlandır ('-', '&', '*', '.' ya da boşlukla başlamasın, '%' "
                          "içermesin).")
    chosen = pick_engine(_read(main), _engine_sources(main)) if engine == "auto" else engine
    if chosen not in ENGINES:
        raise TooliaError(f"Bilinmeyen LaTeX motoru: {engine}")
    programs = sorted(p.name for p in main.parent.iterdir()
                      if p.suffix.lower() in PROGRAM_SUFFIXES)
    if programs:
        shown = ", ".join(programs[:3]) + (" …" if len(programs) > 3 else "")
        raise TooliaError(f"Derleme klasöründe program dosyası var ({shown}); TeX araçları "
                          "onu kendi programı sanıp çalıştırabilir. Güvenlik için derlenmedi: "
                          "program dosyalarını kaldır ya da .tex dosyalarını ayrı bir klasöre "
                          "taşı.")
    runner = _Runner(tex, main.parent, report, ghostscript, offline=offline)
    exe = runner.tool(chosen)
    if exe is None:
        raise TooliaError(f"{chosen} bu bilgisayarda yok; TeX dağıtımına ekle ya da başka "
                          "motor seç.")
    aux = _AuxState()
    if chosen == "lualatex":
        lua = engines.luatex_version(exe)
        if problem := engines.luatex_problem(lua, chosen_by_user=engine == "lualatex"):
            raise TooliaError(problem)
        if lua < engines.SAFE_LUATEX:
            aux.notes.append(f"LuaTeX {'.'.join(map(str, lua))} eski: belge proje klasörü "
                             "dışındaki dosyaları silebilir. TeX dağıtımını güncelle.")
    unwrap = chosen == "lualatex" and runner.miktex
    pdf = main.with_suffix(".pdf")
    # Eski PDF (zip'le gelmiş ya da önceki derlemeden kalmış) bu derlemenin çıktısı sanılmasın:
    # kenara alınır; derleme PDF üretemezse yerine geri konur (CLI yerinde derlemede kaybolmasın).
    stale = pdf.with_name(pdf.name + ".toolia-eski")
    if pdf.exists():
        os.replace(pdf, stale)
    try:
        try:
            if chosen != "xelatex":  # XeLaTeX EPS'yi kendisi (xdvipdfmx) çevirir
                aux.notes += _convert_eps(root, ghostscript, runner)
            if chosen == "pdflatex" and not offline:
                aux.notes += _ensure_cm_super(runner)
            code, tail = runner.tex(exe, main)
            passes = 1
            log = _read_log(main, unwrap)
            if _valid_pdf(pdf):  # ölümcül hatada yeniden denemenin anlamı yok
                rerun = _aux_tools(runner, main, log, aux) or _needs_rerun(log)
                while rerun and passes < MAX_PASSES:
                    code, tail = runner.tex(exe, main)
                    passes += 1
                    log = _read_log(main, unwrap)
                    # Yeni dizin dosyası çıktıysa (ilk geçişte yazılmamış) bir kez daha işle.
                    rerun = (_aux_tools(runner, main, log, aux, only_new=True)
                             or _needs_rerun(log))
        except proc.TimedOut:
            raise TooliaError(f"LaTeX derlemesi {TIMEOUT_S // 60} dakikada bitmedi. Belgede "
                              "sonsuz döngü olabilir ya da MiKTeX çok sayıda paket indiriyordur; "
                              "yeniden dene.") from None

        errors = parse_errors(log, main.parent)
        contexts = extract_error_contexts(errors, root, base_dir=main.parent,
                                          format_message=_friendly)
        hint = (babel_shorthand_hint([_read(p) for p in _tex_files(root)][:200], errors, log)
                or (None if runner.miktex else outside_project_hint(log)))
        if not _valid_pdf(pdf):
            logger.info("LaTeX PDF üretmedi (%s, çıkış %s). Çıktının sonu:\n%s", main.name,
                        code, tail)
            if errors:
                msg = ("LaTeX derlenemedi. " + str(errors[0])
                       + (f" (+{len(errors) - 1} hata daha)" if len(errors) > 1 else "")
                       + (f" {hint}" if hint else ""))
                if contexts:
                    msg += "\n\n" + "\n\n".join(c.format_block() for c in contexts)
                raise TooliaError(msg)
            detail = _tail_hint(tail)
            raise TooliaError("LaTeX derlenemedi; PDF üretilmedi."
                              + (f" {detail}" if detail else ""))
    except BaseException:
        pdf.unlink(missing_ok=True)
        if stale.exists():
            os.replace(stale, pdf)
        raise
    stale.unlink(missing_ok=True)
    if pdf.resolve() != Path(out).resolve():
        shutil.move(str(pdf), out)
    warnings = []
    if errors:
        warnings.append(f"Belgede {len(errors)} hata var; PDF yine de üretildi (Overleaf gibi). "
                        f"İlk hata: {errors[0]}")
        warnings += [c.format_block() for c in contexts]
    if hint:
        warnings.append(hint)
    warnings += aux.notes + log_warnings(log, bib_failed=aux.bib_failed)
    if chosen == "pdflatex":
        warnings += _bitmap_font_warning(out)
    ignored = [n for n in ("latexmkrc", ".latexmkrc", "biber.conf", ".biber.conf")
               if (main.parent / n).is_file()]
    if ignored:
        warnings.append(f"Projedeki {', '.join(ignored)} okunmadı (güvenlik: çalıştırılabilir "
                        "kod ya da dosya yolu içerebilir); özel derleme ayarı gerekiyorsa PDF "
                        "eksik olabilir.")
    return TexResult(out, main.relative_to(root).as_posix(), chosen, warnings)


@dataclass
class _AuxState:
    notes: list[str] = field(default_factory=list)
    bib_failed: bool = False
    indexes_done: set[str] = field(default_factory=set)


# Belgeden gelen ad (dizin, stil, sözlük uzantısı): harf/rakam/alt çizgiyle başlar, klasör içermez.
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_][\w.-]*$")
_SAFE_EXT = re.compile(r"^[A-Za-z0-9]{1,10}$")
# imakeidx (kabuk komutu kapalıyken) ne çalıştırılacağını yazar:
#   ... Remember to run (pdf)latex again after calling `makeindex -s x.ist kisiler.idx'.
_IMAKEIDX = re.compile(r"after calling\s+[`']makeindex\s+([^'\n]+)'")
_WRITING_IDX = re.compile(r"Writing index file\s+(\S+\.idx)")


def _index_jobs(main: Path, log: str) -> list[tuple[str, list[str]]]:
    """Çalıştırılacak makeindex işleri: (idx adı, ek seçenekler). Seçenekler belgeden geldiği
    için yalnız `-s stil.ist` (klasörsüz ad) ve birkaç zararsız bayrak geçer; `-o`, `-t` yok."""
    jobs: dict[str, list[str]] = {}
    for cmd in _IMAKEIDX.findall(log):
        tokens = cmd.split()
        if not tokens or not tokens[-1].endswith(".idx") or not _SAFE_NAME.match(tokens[-1]):
            continue
        opts: list[str] = []
        it = iter(tokens[:-1])
        for tok in it:
            if tok == "-s":
                style = next(it, "")
                if _SAFE_NAME.match(style) and style.endswith(".ist"):
                    opts += ["-s", style]
            elif tok in ("-l", "-g", "-q", "-c", "-r"):
                opts.append(tok)
        jobs[tokens[-1]] = opts
    for name in _WRITING_IDX.findall(log):
        name = Path(name).name
        if _SAFE_NAME.match(name):
            jobs.setdefault(name, [])
    if main.with_suffix(".idx").is_file():
        jobs.setdefault(main.stem + ".idx", [])
    found = [(name, opts) for name, opts in jobs.items() if (main.parent / name).is_file()]
    # Belge yüzlerce dizin bildirebilir: ana dizin önde, en çok MAX_AUX_JOBS.
    found.sort(key=lambda job: job[0] != main.stem + ".idx")
    return found[:MAX_AUX_JOBS]



_NEWGLOSSARY = re.compile(r"\\@newglossary\{([^}]*)\}\{([^}]*)\}\{([^}]*)\}\{([^}]*)\}")
_ISTFILE = re.compile(r"\\@istfilename\{([^}]*)\}")


def _glossary_jobs(main: Path) -> tuple[list[list[str]], list[str]]:
    """glossaries paketinin sözlükleri için makeindex argümanları, `.aux`'tan. makeglossaries-lite
    yerine: o, `.aux`'taki program adını ve seçenekleri kabuğa veriyordu (K1). Burada yalnız
    sözlük uzantıları ve klasörsüz `.ist` adı alınır; program adı ve ek seçenekler yok sayılır.
    Dönüş: (argüman listeleri, uyarılar)."""
    aux = main.with_suffix(".aux")
    try:
        if not aux.is_file():
            return [], []
        if aux.stat().st_size > MAX_SCAN_BYTES:
            return [], [f"{aux.name} çok büyük; sözlük oluşturulmadı."]
        text = aux.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [], []
    # Aynı sözlük birden çok kez bildirilebilir: bir kez işlenir.
    entries = list(dict.fromkeys(_NEWGLOSSARY.findall(text)))
    if not entries:
        return [], []
    notes = []
    styles = _ISTFILE.findall(text)
    style = styles[-1].strip() if styles else ""
    if style.lower().endswith(".xdy"):
        return [], ["Sözlük xindy ile ayarlanmış (xindy kullanılmıyor); sözlük boş kalabilir. "
                    "\\makeglossaries öncesinde xindy seçeneğini kaldır."]
    if style and not (_SAFE_NAME.match(style) and (main.parent / style).is_file()):
        return [], [f"Sözlük stil dosyası güvenli bir ad değil ya da yok ({style}); sözlük "
                    "oluşturulmadı."]
    jobs = []
    letter = "\\@glsorder{letter}" in text
    for _name, log_ext, out_ext, in_ext in entries:
        exts = (log_ext.strip(), out_ext.strip(), in_ext.strip())
        if not all(_SAFE_EXT.match(e) for e in exts):
            notes.append(f"Sözlük uzantısı güvenli değil ({', '.join(exts)}); atlandı.")
            continue
        if not main.with_suffix("." + exts[2]).is_file():
            continue
        args = ["-l"] if letter else []
        if style:
            args += ["-s", style]
        args += ["-t", f"{main.stem}.{exts[0]}", "-o", f"{main.stem}.{exts[1]}",
                 f"{main.stem}.{exts[2]}"]
        jobs.append(args)
    if len(jobs) > MAX_AUX_JOBS:
        notes.append(f"Belge {len(jobs)} sözlük bildiriyor; yalnız ilk {MAX_AUX_JOBS} "
                     "oluşturuldu.")
    return jobs[:MAX_AUX_JOBS], notes


# biber .bcf'teki kaynakları indirebilir ve mutlak yoldan okuyabilir. Yalnız projedeki göreli
# dosyalara izin verilir.
_BCF_MAX_BYTES = 8 * 1024 * 1024
_XML_DECL_ENCODING = re.compile(rb"^\s*<\?xml[^>]*\bencoding\s*=\s*[\"']([^\"']*)", re.IGNORECASE)
_XML_UNSAFE = re.compile(rb"<!DOCTYPE|<!ENTITY|XInclude", re.IGNORECASE)


def _local_name(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def unsafe_bib_sources(bcf: Path) -> list[str]:
    """`.bcf`'teki uzak, mutlak, UNC ya da `..` içeren kaynaklar.

    Kapalı başarısız: büyük, UTF-8 olmayan ya da XML olarak okunamayan `.bcf` de reddedilir.
    Belge `.bcf`'i kendisi yazabilir (`\\openout`). Önceden tek bir regex'le taranıyordu; kaynak
    CDATA'ya, yoruma, `</bcf:datasource >` biçimine ya da UTF-16'ya saklanınca regex hiçbir şey
    görmüyor, biber ise gerçek XML ayrıştırıcısıyla okuyup UNC yolunu açıyordu
    (GUVENLIK_DENETIM_RAPORU.md, L-01). Artık biber gibi XML ayrıştırılır; ad alanı ön ekinden
    bağımsız her `datasource` öğesi denetlenir."""
    from xml.etree import ElementTree

    try:
        if not bcf.is_file():
            return []
        if bcf.stat().st_size > _BCF_MAX_BYTES:
            return ["(.bcf çok büyük)"]
        data = bcf.read_bytes()
    except OSError:
        return ["(.bcf okunamadı)"]
    data = data.removeprefix(b"\xef\xbb\xbf")
    declared = _XML_DECL_ENCODING.match(data)
    if (b"\x00" in data or data.startswith((b"\xff\xfe", b"\xfe\xff"))
            or (declared and declared.group(1).lower().replace(b"-", b"") != b"utf8")):
        return ["(.bcf UTF-8 değil)"]
    if _XML_UNSAFE.search(data):
        return ["(.bcf içinde DOCTYPE/ENTITY/XInclude)"]
    try:
        data.decode("utf-8")
        # S314: DOCTYPE/ENTITY/XInclude yukarıda reddedildi; expat dış varlık çözmez, boyut sınırlı.
        root = ElementTree.fromstring(data)  # noqa: S314
    except (UnicodeDecodeError, ElementTree.ParseError, ValueError):
        return ["(.bcf XML olarak okunamadı)"]
    bad = []
    for el in root.iter():
        if not isinstance(el.tag, str) or _local_name(el.tag) != "datasource":
            continue
        src = "".join(el.itertext()).strip()
        attrs = {_local_name(k): v.strip().lower() for k, v in el.attrib.items()}
        if (attrs.get("location", "local") != "local" or attrs.get("glob", "false") != "false"
                or attrs.get("type", "file") != "file"
                or safe_relative(bcf.parent, src) is None):
            bad.append(src or "(boş)")
    return bad


_AUX_REFS = re.compile(r"\\(bibdata|bibstyle|@input)\{([^}]*)\}")
_MAX_AUX_FILES = 200


def unsafe_bibtex_refs(main: Path) -> list[str]:
    """bibtex'in `.aux`'tan okuyacağı kaynak (`\\bibdata`), stil (`\\bibstyle`) ve iç içe `.aux`
    (`\\@input`) adlarından mutlak, UNC, sürücülü ya da `..` içerenler. `.aux`'u belge yazar,
    bibtex bu adları sorgusuz açar: `\\bibdata{//sunucu/pay/x}` SMB bağlantısı açıyordu
    (GUVENLIK_DENETIM_RAPORU.md, L-03). bibtex iç içe `.aux`'ları da okuduğu için onlar da
    taranır. Kapalı başarısız: çok büyük `.aux` ya da çok fazla iç içe dosya da reddedilir."""
    bad: list[str] = []
    seen: set[str] = set()
    queue = [main.with_suffix(".aux")]
    while queue and len(seen) < _MAX_AUX_FILES:
        aux = queue.pop()
        key = os.path.normcase(str(aux))
        if key in seen:
            continue
        seen.add(key)
        try:
            if not aux.is_file():
                continue
            if aux.stat().st_size > MAX_SCAN_BYTES:
                return [f"({aux.name} çok büyük)"]
            text = aux.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for kind, value in _AUX_REFS.findall(text):
            for name in (value.split(",") if kind == "bibdata" else [value]):
                if not name.strip():
                    continue
                path = safe_relative(main.parent, name)
                if path is None:
                    bad.append(name.strip())
                elif kind == "@input":
                    queue.append(path)
    if queue:
        bad.append("(çok fazla iç içe .aux)")
    return bad


def _biber_env(runner: _Runner) -> dict[str, str]:
    """Derinlemesine savunma: biber'in HTTP istemcisi bir şekilde çalışırsa da dışarı çıkmasın."""
    env = dict(runner.env)
    dead = "http://127.0.0.1:9"
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "ALL_PROXY",
                "http_proxy", "https_proxy", "ftp_proxy", "all_proxy"):
        env[key] = dead
    env["NO_PROXY"] = env["no_proxy"] = ""
    return env


def _bib_errors(blg: Path, biber: bool) -> list[str]:
    text = _read_tail(blg)
    if biber:
        # "[366] Utils.pm:479> ERROR - BibTeX subsystem: C:\...\biber_tmp_x\<özet>.utf8, line 8,
        # syntax error: ..." — geçici kopyanın yerine (tek kaynak varsa) .bib'in adı yazılır.
        found = re.findall(r"ERROR - (.+)$", text, re.MULTILINE)
        sources = re.findall(r"Found BibTeX data source '([^']+)'", text)
        name = Path(sources[0]).name if len(sources) == 1 else "kaynak dosya"
        return [re.sub(r"\S+\.utf8", name, e).replace("BibTeX subsystem: ", "").strip()
                for e in found]
    return [ln.strip() for ln in text.splitlines()
            if re.search(r"---line \d+ of file|I couldn't open|I found no", ln)]


def _run_biber(runner: _Runner, main: Path, state: _AuxState) -> bool:
    bad = unsafe_bib_sources(main.with_suffix(".bcf"))
    if bad:
        state.bib_failed = True
        shown = ", ".join(bad[:3]) + (" …" if len(bad) > 3 else "")
        state.notes.append("Kaynakça oluşturulmadı: biblatex kaynağı proje dışını gösteriyor "
                           f"({shown}). Güvenlik için yalnız projedeki .bib dosyaları "
                           "kullanılır; uzak (location=remote) ve mutlak yollu kaynakları "
                           ".bib olarak projeye ekle.")
        return False
    biber = runner.tool("biber")
    if not biber:
        state.notes.append("biber bulunamadı; kaynakça boş kalabilir (biblatex biber ister).")
        return False
    stem = main.stem
    # --noconf: projedeki biber.conf çıktı yolunu değiştirebiliyordu (K2). --output-file komut
    # satırında: .bcf'teki seçenekler de onu geçersiz kılamasın. Çıktı klasörü ve günlük de
    # komut satırında sabit (L-06).
    code, _ = runner.run(biber, ["--noconf", "--output-directory=.", f"--output-file={stem}.bbl",
                                 f"--logfile={stem}.blg", "--", stem],
                         "biber (ilk çalıştırmada birkaç dakika sürebilir)",
                         env=_biber_env(runner))
    if code != 0:
        state.bib_failed = True
        errs = _bib_errors(main.with_suffix(".blg"), biber=True)
        state.notes.append("Kaynakça oluşturulamadı (biber): "
                           + (errs[0] if errs else f"çıkış kodu {code}"))
    return True


def _aux_tools(runner: _Runner, main: Path, log: str, state: _AuxState, *,
               only_new: bool = False) -> bool:
    """Kaynakça (biber ya da bibtex), dizinler (makeindex), sözlük ve kısaltma listesi. Bir şey
    çalıştıysa True. `only_new`: yeniden geçişten sonra yalnız henüz işlenmemiş dizinler."""
    ran = False
    stem = main.stem
    if not only_new:
        if main.with_suffix(".bcf").is_file():  # biblatex
            ran = _run_biber(runner, main, state)
        else:
            # Sınırı aşan .aux okunmaz; unsafe_bibtex_refs onu "çok büyük" diye reddeder ve
            # kullanıcıya not düşülür.
            aux = main.with_suffix(".aux")
            text = _read(aux)
            too_big = not text and aux.is_file() and aux.stat().st_size > MAX_SCAN_BYTES
            if too_big or _BIBDATA.search(text):
                if bad := unsafe_bibtex_refs(main):
                    state.bib_failed = True
                    shown = ", ".join(bad[:3]) + (" …" if len(bad) > 3 else "")
                    state.notes.append("Kaynakça oluşturulmadı: kaynakça ya da stil dosyası "
                                       f"proje dışını gösteriyor ({shown}). Güvenlik için yalnız "
                                       "projedeki .bib ve .bst dosyaları kullanılır; mutlak "
                                       "yollu dosyaları projeye ekle.")
                elif bibtex := runner.tool("bibtex"):
                    code, _ = runner.run(bibtex, [stem], "bibtex")
                    ran = True
                    errs = _bib_errors(main.with_suffix(".blg"), biber=False)
                    if code >= 2 or errs:
                        state.bib_failed = True
                        state.notes.append("Kaynakça oluşturulamadı (bibtex): "
                                           + (errs[0] if errs else f"çıkış kodu {code}"))
                else:
                    state.notes.append("bibtex bulunamadı; kaynakça boş kalabilir.")
    makeindex = runner.tool("makeindex")
    if makeindex:
        for name, opts in _index_jobs(main, log):
            if name in state.indexes_done:
                continue
            state.indexes_done.add(name)
            runner.run(makeindex, [*opts, name], "makeindex")
            ran = True
    if only_new:
        return ran
    # glossaries: makeglossaries(-lite) yok (K1); sözlükler .aux'tan, makeindex kabuksuz.
    jobs, notes = _glossary_jobs(main)
    state.notes += notes
    if jobs and not makeindex:
        state.notes.append("Sözlük için makeindex bulunamadı; sözlük boş kalabilir.")
    elif jobs:
        for args in jobs:
            runner.run(makeindex, args, "makeindex (sözlük)")
        ran = True
    if main.with_suffix(".nlo").is_file() and makeindex:  # nomencl
        runner.run(makeindex, ["-s", "nomencl.ist", "-o", stem + ".nls", stem + ".nlo"],
                   "makeindex")
        ran = True
    return ran


def _valid_pdf(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        with pymupdf.open(path) as doc:
            return doc.page_count > 0
    except Exception:
        return False


def _tail_hint(tail: str) -> str:
    """Son adımın çıktısından okunur bir neden (ör. biber hatası)."""
    for line in reversed(tail.splitlines()):
        line = line.strip()
        if not line or "major issue" in line or "MiKTeX updates" in line:
            continue
        if re.search(r"error|not found|failed|hata", line, re.IGNORECASE):
            return line[:300]
    return ""
