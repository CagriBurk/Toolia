"""Dış araçları (LibreOffice, Tesseract, Ghostscript, Edge/Chrome, LaTeX) bulur ve raporlar.

Her motor için: ayardaki yol → uygulamayla gelen motor (kurulumun `motorlar/` klasörü) → PATH →
bilinen Windows kurulum klasörleri sırasıyla aranır.
Sürüm bilgisi mümkünse .exe'nin sürüm kaynağından okunur; LibreOffice'i sırf sürüm için
başlatmak birkaç saniye sürdüğü için onu çalıştırmayız.
"""

from __future__ import annotations

import glob
import os
import re
import subprocess
import time
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path, PureWindowsPath

from toolia import paths
from toolia.settings import Settings

# İlk çalıştırmada Windows Defender taraması birkaç saniye sürebiliyor.
SUBPROCESS_TIMEOUT = 20
REQUIRED_OCR_LANGS = ("tur", "eng")

# Bunlardan eski sürümler güvenlik güncellemesi almıyor ya da bilinen açıklar içeriyor; motor
# çalışır ama Ayarlar'da uyarı çıkar (GUVENLIK_PLANI.md, adım 6). Ghostscript 10.06.0 Eylül
# 2025'te birkaç bellek bozulması açığını (CVE-2025-59798…59801) kapattı. LibreOffice'in her
# sürüm dalı ~9 ay güncellenir; 2026 sonunda desteklenen en eski dal 26.2.
MIN_GHOSTSCRIPT = (10, 6, 0)
MIN_LIBREOFFICE = (26, 2)
# LuaTeX < 1.17 (TeX Live ≤ 2022, MiKTeX < 23.5): belge `debug` kitaplığıyla kabuk yasağını
# atlatıp komut çalıştırabilir (CVE-2023-32700); bu sürümde lualatex hiç çalıştırılmaz.
# < 1.18 (TeX Live 2023): `os.remove`, `os.rename`, `lfs.chdir/mkdir/rmdir` `openout_any`'ye
# bakmaz, belge proje klasörü dışındaki dosyaları silebilir; belge lualatex'i kendisi
# seçtiremez, yalnız kullanıcının açık seçimiyle çalışır (GUVENLIK_DENETIM_RAPORU.md, L-04).
MIN_LUATEX = (1, 17, 0)
SAFE_LUATEX = (1, 18, 0)


@dataclass
class EngineStatus:
    key: str
    name: str
    available: bool
    needed_for: str
    path: str | None = None
    version: str | None = None
    problems: list[str] = field(default_factory=list)  # motor kullanılamaz ("hazır değil")
    install_hint: str | None = None
    warnings: list[str] = field(default_factory=list)  # çalışır ama dikkat (ör. eski sürüm)
    optional: bool = False  # yalnız tek bir araç için; ilk açılışta "eksik" diye gösterilmez

    @property
    def ok(self) -> bool:
        return self.available and not self.problems

    def to_dict(self) -> dict:
        d = asdict(self)
        # Arayüz sorunları ve uyarıları aynı satırlarda gösterir; uyarı motoru "eksik" yapmaz.
        d["problems"] = d["problems"] + d.pop("warnings")
        return d | {"ok": self.ok}


def _program_files() -> list[Path]:
    dirs = []
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if value := os.environ.get(var):
            dirs.append(Path(value))
    return dirs


def on_windows() -> bool:
    return os.name == "nt"


# Belge işleyen dış motorlara (LibreOffice, OCR, Ghostscript, Chromium/Edge) geçebilecek ortam
# değişkenlerinin izin listesi (GUVENLIK_KURALLARI.md, K3; L-05). Listede olmayan her değişken
# (API anahtarları, bulut belirteçleri, TOOLIA_* sırları, GS_OPTIONS, PYTHONPATH vb.) elenir.
_BASE_ENV_KEEP = frozenset({
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "OS",
    "TEMP", "TMP", "TMPDIR",
    "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
    "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
    "LANG", "LANGUAGE", "TZ", "SOURCE_DATE_EPOCH",
})
_BASE_ENV_PREFIX = ("LC_", "FONTCONFIG_")
_PROFILE_ENV_KEEP = frozenset({
    "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "USERNAME", "USER", "LOGNAME",
    "APPDATA", "LOCALAPPDATA",
    "XDG_RUNTIME_DIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
})
_DISPLAY_ENV_KEEP = frozenset({"DISPLAY", "WAYLAND_DISPLAY"})


def engine_environment(
    *,
    include_profile: bool = False,
    include_display: bool = False,
    extra_keep: Iterable[str] = (),
    extra_prefixes: Iterable[str] = (),
    prepend_path: Iterable[str | Path] = (),
    overrides: Mapping[str, str] | None = None,
    base: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Dış motor alt süreçleri için izin listeli temiz ortam kurar (K3, L-05).

    Varsayılan olarak yalnız temel işletim sistemi, geçici klasör, yerel ayar ve yazı tipi
    değişkenlerini geçirir. Profil/ev klasörü (`include_profile`), Linux ekran değişkenleri
    (`include_display`) ve motora özgü değişkenler (`extra_keep`) yalnız gerektiğinde açılır.
    """
    keep = set(_BASE_ENV_KEEP)
    if include_profile:
        keep.update(_PROFILE_ENV_KEEP)
    if include_display:
        keep.update(_DISPLAY_ENV_KEEP)
    keep.update(k.upper() for k in extra_keep)
    prefixes = (*_BASE_ENV_PREFIX, *(p.upper() for p in extra_prefixes))

    source = os.environ if base is None else base
    env: dict[str, str] = {}
    for key, value in source.items():
        upper = key.upper()
        if upper in keep or (prefixes and upper.startswith(prefixes)):
            env[key] = value

    dirs = [str(d) for d in prepend_path if d]
    if dirs:
        path_key = next((k for k in env if k.upper() == "PATH"), "PATH")
        existing = env.get(path_key, "")
        env[path_key] = os.pathsep.join([*dirs, existing]) if existing else os.pathsep.join(dirs)

    if overrides:
        if on_windows():
            over_upper = {k.upper() for k in overrides}
            env = {k: v for k, v in env.items() if k.upper() not in over_upper}
        env.update(overrides)
    return env


# Windows'un kendi programları; `windows_program` ile tam yola çevrilir.
POWERSHELL = ("System32", "WindowsPowerShell", "v1.0", "powershell.exe")
CMD = ("System32", "cmd.exe")
EXPLORER = ("explorer.exe",)
IE4UINIT = ("System32", "ie4uinit.exe")


def windows_program(rel: tuple[str, ...]) -> str:
    """Windows programının tam yolu (`C:\\Windows\\System32\\cmd.exe`). Adıyla çağrılan program
    önce çalışma klasöründe aranır: komut satırı İndirilenler'de çalışırken oraya bırakılmış
    sahte `powershell.exe` çalışırdı (GUVENLIK_DENETIM_RAPORU.md, G-09)."""
    root = os.environ.get("SYSTEMROOT") or os.environ.get("WINDIR") or "C:\\Windows"
    # PureWindowsPath: her zaman Windows yolu (testler os.name'i "nt" yapınca Linux'taki
    # Python 3.11 `WindowsPath` oluşturamaz).
    return str(PureWindowsPath(root, *rel))


def _hint(windows: str, linux: str) -> str:
    """Eksik motor için kurulum ipucu (Linux'ta Debian/Ubuntu paket adları)."""
    return windows if on_windows() else linux


def snap_package_name(path: str | Path | None) -> str | None:
    """Linux'ta verilen çalıştırılabilir dosya bir Snap paketiyse paket adını döndürür."""
    if on_windows() or not path:
        return None
    p = Path(path)
    candidates = [p]
    try:
        resolved = p.resolve()
        if resolved != p:
            candidates.append(resolved)
    except OSError:
        pass
    for c in candidates:
        parts = c.parts
        # /snap/bin/<ad> · /snap/<ad>/<rev>/... · /var/lib/snapd/snap/bin/<ad>
        for i, part in enumerate(parts):
            if part == "snap" and i + 1 < len(parts):
                nxt = parts[i + 1]
                if nxt == "bin" and i + 2 < len(parts):
                    return parts[i + 2].split(".", 1)[0]
                if nxt not in ("bin", ""):
                    return nxt
    # Ubuntu'daki /usr/bin/chromium-browser gibi Snap'i çağıran küçük kabuk sarmalayıcıları.
    try:
        if p.is_file() and p.stat().st_size <= 8192:
            head = p.read_bytes()
            if head.startswith(b"#!"):
                text = head.decode("utf-8", "ignore")
                if m := re.search(r"/snap/bin/([A-Za-z0-9._-]+)|snap\s+run\s+([A-Za-z0-9._-]+)",
                                  text):
                    return (m.group(1) or m.group(2)).split(".", 1)[0]
    except OSError:
        pass
    return None


def is_snap_executable(path: str | Path | None) -> bool:
    return snap_package_name(path) is not None


def snap_temp_base(executable: str | Path | None) -> Path | None:
    """Snap motorunun okuyabildiği geçici üst klasör (`~/snap/<paket>/common/toolia-tmp`).
    Snap uygulamaları `/tmp`'yi ayrı ad alanında görür ve `$HOME` altındaki gizli klasörleri
    okuyamaz; kendi `common` klasörü ise her iki taraftan erişilebilir."""
    pkg = snap_package_name(executable)
    if not pkg:
        return None
    base = Path.home() / "snap" / pkg / "common" / "toolia-tmp"
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return base


def _libreoffice_linux_version(exe: Path) -> str | None:
    """Linux'ta LibreOffice sürümü: önce `soffice` yanındaki `versionrc` (alt süreç yok),
    yoksa `soffice --version`."""
    try:
        program_dir = exe.resolve().parent
        rc = program_dir / "versionrc"
        if rc.is_file():
            text = rc.read_text(encoding="utf-8", errors="ignore")
            for key in ("OOOPackageVersion", "ProductKey"):
                if m := re.search(rf"^{key}=.*?(\d+\.\d+(?:\.\d+)*)", text, re.MULTILINE):
                    return m.group(1)
    except OSError:
        pass
    if (out := _run([str(exe), "--version"])) and (
        m := re.search(r"LibreOffice\s+(\d+\.\d+(?:\.\d+)*)", out, re.IGNORECASE)
    ):
        return m.group(1)
    return None


def _bundled(*rel: str) -> list[Path]:
    """Kurulumla gelen motorun olası yerleri (geliştirmede boş)."""
    root = paths.engines_dir()
    return [root / r for r in rel] if root else []


def find_on_path(name: str) -> Path | None:
    """PATH'te arar ama `shutil.which`'ten farklı olarak ÇALIŞMA KLASÖRÜNE BAKMAZ. Windows'ta
    `shutil.which` (Python 3.11) önce o anki klasörü dener: komut satırı İndirilenler'de
    çalışırken oraya bırakılmış sahte bir `soffice.com` gerçek LibreOffice'in önüne geçiyordu
    (GUVENLIK_PLANI.md, adım 6). Göreli PATH girdileri de (`.`) atlanır.

    Windows'ta yalnız `.exe` ve `.com`: `.bat`/`.cmd` sarmalayıcısını Python gizlice
    `cmd.exe /c` ile çalıştırır ve dosya adındaki `&`, `%`, `^` komut olur (BatBadBut;
    GUVENLIK_DENETIM_RAPORU.md, G-09)."""
    exts = [""]
    if os.name == "nt" and not Path(name).suffix:
        exts = [".exe", ".com"]
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        entry = entry.strip().strip('"')
        if not entry or not os.path.isabs(entry):
            continue
        for ext in exts:
            candidate = Path(entry) / (name + ext)
            try:  # okunamayan PATH klasörü (izin yok, bozuk ağ sürücüsü) aramayı durdurmasın
                if candidate.is_file() and (os.name == "nt" or os.access(candidate, os.X_OK)):
                    return candidate
            except OSError:
                break  # aynı klasörün diğer uzantıları da okunamaz: sonraki PATH girdisi
    return None


def _version_tuple(text: str | None) -> tuple[int, ...] | None:
    m = re.match(r"\s*(\d+(?:\.\d+)*)", text or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def _find_executable(override: str, names: list[str], relative_paths: list[str],
                     bundled: list[Path] | None = None) -> Path | None:
    if override:
        p = Path(override)
        return p if p.is_file() else None
    for p in bundled or []:
        if p.is_file():
            return p
    for name in names:
        if found := find_on_path(name):
            return found
    # Önce yol sırası: listede önde olan (ör. Edge) hangi klasörde olursa olsun kazanır.
    for rel in relative_paths:
        for base in _program_files():
            # Sürüm numaralı klasörler (gs\gs10.04.0\bin) için glob; en yeni sürüm önce.
            matches = sorted(glob.glob(str(base / rel)), reverse=True)
            for m in matches:
                if Path(m).is_file():
                    return Path(m)
    return None


def _run(args: list[str]) -> str | None:
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=SUBPROCESS_TIMEOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (result.stdout or "") + (result.stderr or "")


# Motorun sorgu çıktısı: anahtar → (son geçerlilik, çıktı). Her iş motorun sürümünü yeniden
# soruyordu (LaTeX'te ~1 sn). Anahtarda dosyanın boyutu ve zamanı var: motor değişince sürüm
# denetimi (K6) yeniden çalışır. Süre sınırı, sürümü yanındaki DLL'den gelen motorlar içindir.
VERSION_TTL_S = 600
_version_cache: dict[object, tuple[float, str]] = {}


def _query(exe: Path, option: str, *watched: Path) -> str:
    """`exe option` çıktısı; dosya (ve `watched`) değişmedikçe hatırlanır. Başarısız sorgu
    hatırlanmaz, "" döner."""
    try:
        stamps = tuple((s.st_size, s.st_mtime_ns) for s in (
            p.stat() for p in (exe, *(w for w in watched if w.exists()))))
    except OSError:
        return _run([str(exe), option]) or ""
    key = (str(exe), option, stamps)
    now = time.monotonic()
    if (hit := _version_cache.get(key)) and hit[0] > now:
        return hit[1]
    out = _run([str(exe), option]) or ""
    if out.strip():
        _version_cache[key] = (now + VERSION_TTL_S, out)
    return out


def _file_version(path: Path) -> str | None:
    """Windows .exe dosyasının sürüm kaynağını okur (Dosya Özellikleri → Ayrıntılar)."""
    if os.name != "nt" or not path.is_file():
        return None
    import ctypes
    from ctypes import wintypes

    api = ctypes.windll.version
    size = api.GetFileVersionInfoSizeW(str(path), None)
    if not size:
        return None
    buf = ctypes.create_string_buffer(size)
    if not api.GetFileVersionInfoW(str(path), 0, size, buf):
        return None
    ptr, length = ctypes.c_void_p(), wintypes.UINT()
    if not api.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)):
        return None
    # VS_FIXEDFILEINFO: imza, yapı sürümü, dosya sürümü (yüksek), dosya sürümü (düşük), ...
    info = ctypes.cast(ptr, ctypes.POINTER(wintypes.DWORD * 4)).contents
    ms, ls = info[2], info[3]
    return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"


def detect_libreoffice(settings: Settings) -> EngineStatus:
    status = EngineStatus(
        key="libreoffice",
        name="LibreOffice",
        available=False,
        needed_for="Word / Excel / PowerPoint → PDF",
        install_hint=_hint("winget install TheDocumentFoundation.LibreOffice",
                           "sudo apt install libreoffice-writer libreoffice-calc "
                           "libreoffice-impress"),
    )
    exe = _find_executable(
        settings.engines.libreoffice,
        ["soffice.com", "soffice"],
        ["LibreOffice/program/soffice.com", "LibreOffice/program/soffice.exe"],
    )
    if exe is None:
        return status
    status.available = True
    status.path = str(exe)
    # soffice.com'un sürüm kaynağı yok; aynı klasördeki soffice.exe'ninkini oku.
    status.version = _file_version(exe.with_name("soffice.exe"))
    if status.version is None and not on_windows():
        status.version = _libreoffice_linux_version(exe)
    v = _version_tuple(status.version)
    if v and v[:2] < MIN_LIBREOFFICE:
        status.warnings.append(
            f"Bu LibreOffice sürümü ({status.version}) artık güvenlik güncellemesi almıyor; "
            "başkasından gelen belgeleri çevirmeden önce güncelle"
            + (": winget upgrade TheDocumentFoundation.LibreOffice" if on_windows() else "."))
    if is_snap_executable(exe):
        status.warnings.append(
            "LibreOffice Snap paketi olarak kurulu; geçici dosyalar ~/snap/libreoffice/common "
            "altında işlenecek. Sorun çıkarsa dağıtım paketini kur: "
            "sudo apt install libreoffice-writer libreoffice-calc libreoffice-impress")
    return status


def detect_tesseract(settings: Settings) -> EngineStatus:
    status = EngineStatus(
        key="tesseract",
        name="Tesseract OCR",
        available=False,
        needed_for="Taranmış PDF'i aranabilir yapma (OCR)",
        install_hint=_hint("winget install UB-Mannheim.TesseractOCR",
                           "sudo apt install tesseract-ocr tesseract-ocr-tur tesseract-ocr-eng"),
    )
    exe = _find_executable(
        settings.engines.tesseract, ["tesseract"], ["Tesseract-OCR/tesseract.exe"],
        _bundled("tesseract/tesseract.exe"),
    )
    if exe is None:
        return status
    status.available = True
    status.path = str(exe)
    out = _query(exe, "--version")
    if m := re.search(r"tesseract\s+v?([\d.]+)", out, re.IGNORECASE):
        status.version = m.group(1)
    langs_out = _query(exe, "--list-langs", exe.parent / "tessdata")
    # İlk satır "List of available languages in ...:" başlığıdır.
    langs = {line.strip() for line in langs_out.splitlines()[1:] if line.strip()}
    missing = [lang for lang in REQUIRED_OCR_LANGS if lang not in langs]
    if missing:
        status.problems.append(f"Eksik dil paketi: {', '.join(missing)}")
        if not on_windows():
            pkgs = " ".join(f"tesseract-ocr-{lang}" for lang in missing)
            status.install_hint = f"sudo apt install {pkgs}"
    return status


def detect_ghostscript(settings: Settings) -> EngineStatus:
    status = EngineStatus(
        key="ghostscript",
        name="Ghostscript",
        available=False,
        needed_for="OCR ve güçlü sıkıştırma",
        install_hint=_hint("ghostscript.com/releases adresinden Windows 64-bit kurulum dosyası",
                           "sudo apt install ghostscript"),
    )
    exe = _find_executable(
        settings.engines.ghostscript,
        ["gswin64c", "gswin32c", "gs"],
        ["gs/gs*/bin/gswin64c.exe"],
        _bundled("ghostscript/bin/gswin64c.exe"),
    )
    if exe is None:
        return status
    status.available = True
    status.path = str(exe)
    if out := _query(exe, "--version"):
        status.version = out.strip().splitlines()[0] if out.strip() else None
    v = _version_tuple(status.version)
    if v and v < MIN_GHOSTSCRIPT:
        status.warnings.append(
            f"Ghostscript {status.version} bilinen güvenlik açıkları içeren eski bir sürüm "
            f"({'.'.join(map(str, MIN_GHOSTSCRIPT))} ya da yenisini kur).")
    return status


def detect_browser(settings: Settings) -> EngineStatus:
    status = EngineStatus(
        key="browser",
        name="Edge / Chrome",
        available=False,
        needed_for="Markdown / HTML → PDF baskısı",
        install_hint=_hint("Microsoft Edge Windows ile birlikte gelir; kaldırıldıysa yeniden kur",
                           "Chromium, Google Chrome ya da Microsoft Edge kur (ör. sudo apt install "
                           "chromium)"),
    )
    exe = _find_executable(
        settings.engines.browser,
        # Linux / macOS: PATH'teki adlar. Windows'ta bunlar PATH'te olmaz, aşağıdaki yollar aranır.
        [] if os.name == "nt" else ["microsoft-edge", "microsoft-edge-stable", "google-chrome",
                                    "google-chrome-stable", "chromium", "chromium-browser"],
        [
            "Microsoft/Edge/Application/msedge.exe",
            "Google/Chrome/Application/chrome.exe",
        ],
    )
    if exe is None:
        return status
    status.available = True
    status.path = str(exe)
    low = exe.name.lower()
    status.name = ("Microsoft Edge" if "edge" in low else "Chromium" if "chromium" in low
                   else "Google Chrome")
    status.version = _file_version(exe)
    if status.version is None and not on_windows() and (
            m := re.search(r"(\d+\.[\d.]+)", _run([str(exe), "--version"]) or "")):
        status.version = m.group(1)
    if is_snap_executable(exe):
        status.warnings.append(
            "Tarayıcı Snap paketi olarak kurulu; Snap kısıtı yüzünden Markdown/HTML baskısı "
            "ya da pencere kipi sorun çıkarabilir. Google Chrome (.deb) ya da dağıtımın "
            "Chromium paketini kurman önerilir.")
    return status


LATEX_ENGINES = ("pdflatex", "xelatex", "lualatex")


def _exe_name(name: str) -> str:
    return name + ".exe" if on_windows() else name


def _latex_bin_dirs() -> list[Path]:
    """MiKTeX (kullanıcı ya da yönetici kurulumu) ve TeX Live'ın bilinen Windows klasörleri;
    TeX Live'da en yeni yıl önce."""
    if not on_windows():
        return []
    dirs = [base / "MiKTeX/miktex/bin/x64" for base in _program_files()]
    dirs += [base / "Programs/MiKTeX/miktex/bin/x64" for base in _program_files()]
    roots = [Path(os.environ.get("SYSTEMDRIVE", "C:") + "\\") / "texlive"]
    for root in roots:
        for year in sorted(glob.glob(str(root / "20*")), reverse=True):
            dirs += [Path(year) / "bin/windows", Path(year) / "bin/win64", Path(year) / "bin/win32"]
    return dirs


def find_tex(override: str = "") -> Path | None:
    """pdflatex'in yolu. Ayardaki yol pdflatex'in kendisi ya da bulunduğu klasör olabilir."""
    if override:
        p = Path(override)
        if p.is_dir():
            p = p / _exe_name("pdflatex")
        return p if p.is_file() else None
    if found := find_on_path("pdflatex"):
        return found
    for d in _latex_bin_dirs():
        if (p := d / _exe_name("pdflatex")).is_file():
            return p
    return None


def latex_engine_path(tex: Path, name: str) -> Path | None:
    """pdflatex'in yanındaki araç (xelatex, biber, bibtex, makeindex…); yoksa PATH'teki."""
    if (p := tex.parent / _exe_name(name)).is_file():
        return p
    return find_on_path(name)


def luatex_version(exe: str | Path) -> tuple[int, ...] | None:
    """`lualatex --version`'dan LuaTeX sürümü ("This is LuaHBTeX, Version 1.25.7 (…)");
    okunamazsa None (çağıran eski sürüm sayar)."""
    out = _query(Path(exe), "--version")
    m = re.search(r"\bLua\w*TeX,?\s+Version\s+(\d+(?:\.\d+)+)", out)
    return _version_tuple(m.group(1)) if m else None


def luatex_problem(version: tuple[int, ...] | None, *, chosen_by_user: bool) -> str | None:
    """Bu LuaTeX sürümünde lualatex çalıştırılmamalıysa nedeni (bkz. MIN_LUATEX)."""
    shown = ".".join(map(str, version)) if version else "bilinmeyen sürüm"
    fix = _hint("MiKTeX Console'dan güncelle", "TeX Live 2024 ya da yenisini kur")
    if version is None or version < MIN_LUATEX:
        return (f"LuaTeX ({shown}) güvenlik açığı içeren eski bir sürüm; belge kabuk yasağını "
                f"atlatabilir. lualatex çalıştırılmadı: {fix} ya da başka motor seç.")
    if version < SAFE_LUATEX and not chosen_by_user:
        return (f"Belge lualatex istiyor ama LuaTeX {shown} proje klasörü dışındaki dosyaları "
                f"silmeye izin veriyor; kendiliğinden seçilmedi. Belgeye güveniyorsan motoru "
                f"elle lualatex seç ya da {fix}.")
    return None


def is_miktex(tex: str | Path) -> bool:
    p = Path(tex)
    return "miktex" in str(p).lower() or (p.parent / _exe_name("initexmf")).is_file()


def detect_latex(settings: Settings) -> EngineStatus:
    status = EngineStatus(
        key="latex",
        name="LaTeX (MiKTeX / TeX Live)",
        available=False,
        needed_for="LaTeX (.tex / Overleaf projesi) → PDF",
        optional=True,
        install_hint=_hint("winget install MiKTeX.MiKTeX",
                           "sudo apt install texlive-latex-extra texlive-xetex texlive-luatex "
                           "texlive-lang-european biber cm-super"),
    )
    engine = find_tex(settings.engines.latex)
    if engine is None:
        return status
    status.available = True
    status.path = str(engine)
    out = _query(engine, "--version")
    if m := re.search(r"\(MiKTeX\s+([\d.]+)\)", out):
        status.name, status.version = "MiKTeX", m.group(1)
    elif m := re.search(r"TeX Live\s+(\d{4})", out):
        status.name, status.version = "TeX Live", m.group(1)
    missing = [e for e in LATEX_ENGINES[1:] if latex_engine_path(engine, e) is None]
    if missing:
        status.warnings.append(f"{' ve '.join(missing)} yok; fontspec kullanan belgeler "
                               "derlenemez (pdflatex çalışır).")
    if "lualatex" not in missing:
        lua = luatex_version(latex_engine_path(engine, "lualatex"))
        if lua is None or lua < SAFE_LUATEX:
            shown = ".".join(map(str, lua)) if lua else "sürümü okunamadı"
            status.warnings.append(
                f"LuaTeX ({shown}) bilinen güvenlik açıkları içeren eski bir sürüm; lualatex "
                + ("kullanılmıyor." if lua is None or lua < MIN_LUATEX
                   else "yalnız elle seçilince çalışır.")
                + " Güncelle: " + _hint("MiKTeX Console", "TeX Live 2024 ya da yenisi"))
    # MiKTeX'te cm-super ilk derlemede kendiliğinden kurulur (convert/latex.py); TeX Live'da
    # kullanıcı kurmalı, yoksa T1 belgeler bitmap yazı tipiyle çıkar.
    kpse = None if is_miktex(engine) else latex_engine_path(engine, "kpsewhich")
    if kpse and not (_run([str(kpse), "sfrm1000.pfb"]) or "").strip().endswith(".pfb"):
        status.warnings.append("cm-super yazı tipleri yok; T1 kodlamalı belgeler bulanık "
                               "çıkar. Kur: " + _hint("tlmgr install cm-super",
                                                     "sudo apt install cm-super"))
    return status


def python_libraries() -> dict[str, str | None]:
    out = {}
    for pkg in ("pymupdf", "pikepdf", "fastapi"):
        try:
            out[pkg] = version(pkg)
        except PackageNotFoundError:
            out[pkg] = None
    return out


def detect_all(settings: Settings) -> list[EngineStatus]:
    """Bütün motorlar, aynı anda. Ayarlar'daki "yenile" buradan geçer: hatırlanan sürümler
    atılır."""
    _version_cache.clear()
    detectors = (detect_libreoffice, detect_browser, detect_tesseract, detect_ghostscript,
                 detect_latex)
    with ThreadPoolExecutor(len(detectors), thread_name_prefix="motor") as pool:
        return list(pool.map(lambda detect: detect(settings), detectors))
