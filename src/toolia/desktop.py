"""Masaüstü uygulaması: sunucu + uygulama penceresi (`pythonw -m toolia uygulama`).

- **Pencere**: kurulu Edge `--app` kipinde, ayrı bir profil klasörüyle açılır (adres çubuğu yok,
  kullanıcının kendi Edge oturumuna karışmaz). Başlattığımız Edge süreci, uygulamanın son penceresi
  kapanınca çıkar; o zaman sunucu da kapanır.
- **Tek örnek**: çalışan bir uygulama varsa (`calisiyor.json` + `/api/health`), yeni sunucu
  açılmaz; aynı profille yeni bir pencere açılır (Edge onu çalışan örneğe devreder).
- **Öksüz süreç yok**: süreç bir Windows iş nesnesine (Job Object, "kapanınca öldür") alınır;
  uygulama Görev Yöneticisi'nden zorla kapatılsa bile LibreOffice / OCR / Edge alt süreçleri
  onunla birlikte kapanır.
- Konsol yok (`pythonw`): çıktılar günlük dosyasına; açılış hatası ileti kutusuyla gösterilir.
- **Telefon modu** Ayarlar'dan açılır (`lan = true`): sunucu yerel ağdan da dinler, pencere
  127.0.0.1'e bağlı kalır. Port ya da telefon modu değişince sunucu pencere kapanmadan yeniden
  başlar (`_Server` / `_start_server`; `toolia serve` de aynısını kullanır).
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

from toolia import engines
from toolia.settings import Settings, load_settings, migrate_on_startup

log = logging.getLogger("toolia.desktop")
LOCK_NAME = "calisiyor.json"
WINDOW_PROFILE = "pencere-profili"
CONNECT_TIMEOUT_S = 0.3
STARTING_TIMEOUT_S = 15


# --- yardımcılar ------------------------------------------------------------------------------

def _has_display() -> bool:
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def message_box(text: str, title: str = "Toolia", error: bool = True) -> None:
    """Konsolsuz çalışırken kullanıcıya görünür ileti."""
    if not engines.on_windows():
        print(text, file=sys.stderr)
        if not _has_display():
            return
        for tool, args in (
            ("zenity", ["--error" if error else "--info", f"--title={title}", f"--text={text}"]),
            ("kdialog", ["--error" if error else "--msgbox", text, "--title", title]),
            ("notify-send", ["-u", "critical" if error else "normal", title, text]),
        ):
            if exe := engines.find_on_path(tool):
                with contextlib.suppress(OSError, subprocess.SubprocessError):
                    subprocess.run([str(exe), *args], timeout=30, capture_output=True)
                return
        return
    import ctypes

    ctypes.windll.user32.MessageBoxW(None, text, title, 0x10 if error else 0x40)


def _listening(host: str, port: int) -> bool:
    """Bu bilgisayardaki adresi dinleyen var mı? Kapalı porta bağlanmayı Windows ~2 sn yeniden dener
    (reddedilse de); dinleyen varsa çekirdek bağlantıyı sunucu meşgulken bile hemen kabul eder.
    `port_free` burada kullanılmaz: telefon modunda (0.0.0.0) Windows 127.0.0.1'e `bind`'a izin
    verir, çalışan uygulama yok sanılırdı."""
    try:
        with socket.create_connection((host, port), timeout=CONNECT_TIMEOUT_S):
            return True
    except OSError:
        return False


def is_our_server(url: str, timeout: float = 2) -> bool:
    try:
        address = urllib.parse.urlsplit(url)
        if not address.hostname or not address.port or not _listening(
                address.hostname, address.port):
            return False
        # S310: adres her zaman kendi http://127.0.0.1:<port> sunucumuz
        with urllib.request.urlopen(f"{url}/api/health", timeout=timeout) as resp:  # noqa: S310
            return json.load(resp).get("app") == "toolia"
    except (OSError, ValueError):
        return False


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        # uvicorn POSIX'te SO_REUSEADDR ile dinler: yeni kapanmış portun TIME_WAIT bağlantıları onu
        # engellemez, bu denetim de engellenmemeli (yoksa yeniden başlatma başka porta kaçar).
        # Windows'ta aynı seçenek dolu portu paylaşmaya izin verir: orada konmaz.
        if os.name != "nt":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def pick_port(preferred: int) -> int:
    """Tercih edilen port boşsa o; değilse işletim sisteminin verdiği boş bir port."""
    if port_free(preferred):
        return preferred
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _listen(settings: Settings) -> socket.socket | None:
    """Sunucunun portunu şimdiden dinler: pencere hemen açılır, sayfa isteği sunucu hazır olana
    kadar çekirdekte sırada bekler. Port alınamazsa None (uvicorn kendisi dener)."""
    host = "0.0.0.0" if settings.lan else "127.0.0.1"  # noqa: S104 — telefon modu
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name != "nt":  # bkz. port_free
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, settings.port))
        sock.listen(128)
    except OSError:
        sock.close()
        return None
    return sock


def read_lock(settings: Settings) -> dict | None:
    try:
        return json.loads((settings.data_dir / LOCK_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def running_url(settings: Settings) -> str | None:
    """Çalışan bir uygulama örneğinin adresi (yoksa None)."""
    info = read_lock(settings)
    port = info.get("port") if info else None
    if type(port) is not int or not 1 <= port <= 65535:  # bool de int sayılır (D-01)
        return None
    url = f"http://127.0.0.1:{info['port']}"
    # Port dinleniyorsa yanıt beklenir: öteki örnek yeni açılmış, sunucusu hazırlanıyor olabilir.
    return url if is_our_server(url, timeout=STARTING_TIMEOUT_S) else None


def _write_lock(settings: Settings) -> None:
    info = {"pid": os.getpid(), "port": settings.port}
    if read_lock(settings) == info:
        return
    # Tek adımda yer değiştirir: aynı anda açılan ikinci örnek yarım dosya okumasın.
    tmp = settings.data_dir / f"{LOCK_NAME}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(info), encoding="utf-8")
    tmp.replace(settings.data_dir / LOCK_NAME)


def _remove_lock(settings: Settings) -> None:
    with contextlib.suppress(OSError):
        if (read_lock(settings) or {}).get("pid") == os.getpid():
            (settings.data_dir / LOCK_NAME).unlink()


# --- iş nesnesi (Job Object) ------------------------------------------------------------------

def kill_children_on_exit() -> bool:
    """Bu süreci "kapanınca öldür" iş nesnesine alır: süreç ölünce (zorla kapatılsa da) bütün
    alt süreçleri ölür. İç içe iş nesnesi desteklenmiyorsa sessizce vazgeçer."""
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class IoCounters(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BasicLimits),
                    ("IoInfo", IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    # 64-bit tutamaklar int'e sığmaz: imzalar açıkça verilmeli.
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                            wintypes.DWORD]
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = k32.CreateJobObjectW(None, None)
    if not job:
        return False
    info = ExtendedLimits()
    # KILL_ON_JOB_CLOSE | BREAKAWAY_OK (winget gibi uzun kurulumlar bilerek dışarıda başlatılır)
    info.BasicLimitInformation.LimitFlags = 0x2000 | 0x0800
    if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        return False
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    if not k32.AssignProcessToJobObject(job, k32.GetCurrentProcess()):
        log.info("İş nesnesine alınamadı (hata %s); alt süreçler yine kapanışta durdurulur",
                 ctypes.get_last_error())
        return False
    # Tutamak bilerek kapatılmaz: süreç ölünce işletim sistemi kapatır, iş nesnesi tetiklenir.
    globals()["_JOB_HANDLE"] = job
    return True


# --- pencere ----------------------------------------------------------------------------------

def window_command(browser: str, url: str, profile: Path) -> list[str]:
    cmd = [browser, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run",
           "--no-default-browser-check", "--disable-background-mode", "--window-size=1320,900"]
    if "edge" in Path(browser).name.lower():
        cmd.append("--disable-features=msEdgeStartupBoost")
    if not engines.on_windows():
        # GNOME / KDE görev çubuğu pencereyi `toolia.desktop` (StartupWMClass=Toolia) ile eşlesin.
        cmd.append("--class=Toolia")
    return cmd


def open_window(settings: Settings, url: str) -> subprocess.Popen | None:
    """Uygulama penceresini açar. Edge/Chrome/Chromium yoksa varsayılan tarayıcıda açar ve
    None döner."""
    browser = engines.detect_browser(settings).path
    if not browser:
        # Varsayılan tarayıcı iş nesnesinin dışında açılsın (uygulama kapanınca o kapanmasın).
        from toolia.kurulum import spawn_detached

        if engines.on_windows():
            spawn_detached([engines.windows_program(engines.CMD), "/c", "start", "", url])
        elif xdg := engines.find_on_path("xdg-open"):
            spawn_detached([str(xdg), url])
        else:
            webbrowser.open(url)
        return None
    if snap_tmp := engines.snap_temp_base(browser):
        # Snap tarayıcıları ~/.local altındaki gizli klasörleri okuyamaz; common altı erişilebilir.
        profile = snap_tmp.parent / WINDOW_PROFILE
    else:
        profile = settings.data_dir / WINDOW_PROFILE
    profile.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(window_command(browser, url, profile))


@contextlib.contextmanager
def _termination_event():
    """POSIX'te SIGTERM/SIGHUP gelince kapanışı tetikleyen olay (ana iş parçacığında)."""
    stop = threading.Event()
    if os.name == "nt" or threading.current_thread() is not threading.main_thread():
        yield stop
        return
    sigs = [s for s in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGHUP", None))
            if s is not None]
    prev = {s: signal.getsignal(s) for s in sigs}
    for s in sigs:
        signal.signal(s, lambda _signum, _frame: stop.set())
    try:
        yield stop
    finally:
        for s, handler in prev.items():
            signal.signal(s, handler)


# --- ana akış ---------------------------------------------------------------------------------

def run(config: Path | None = None, *, wait_window: bool = True) -> int:
    """Uygulamayı açar; pencere kapanınca döner. Çıkış kodu.

    Ayarlar'da port ya da telefon modu değişince arayüz yeniden başlatma ister
    (`/api/restart`): sunucu kapanır, ayarlar yeniden okunur, yenisi açılır; pencere açık kalır
    ve arayüz yeni adrese geçer."""
    migrate_on_startup(config)  # 0.12.0: PdfAtolye → Toolia (ayarlar okunmadan önce)
    settings = load_settings(config)
    settings.ensure_dirs()
    _quiet_console(settings)
    url = running_url(settings)
    if url:
        log.info("Uygulama zaten çalışıyor (%s); yeni pencere açılıyor", url)
        open_window(settings, url)
        return 0

    kill_children_on_exit()
    window: subprocess.Popen | None = None
    previous_port: int | None = None
    opened = False  # tarayıcı yoksa `open_window` None döner: ikinci kez açılmasın
    with _termination_event() as stop:
        while True:
            if previous_port is not None:  # yeniden başlatma: ayarları dosyadan yeniden oku
                settings = load_settings(config)
                settings.ensure_dirs()
            sock = None
            if not opened:  # ilk açılış: pencere sunucunun hazırlanmasını (~2 sn) beklemesin
                settings.port = pick_port(settings.port)
                if sock := _listen(settings):
                    _write_lock(settings)  # bu sırada ikinci kez açılırsa bizi bulsun
                    window = open_window(settings, f"http://127.0.0.1:{settings.port}")
                    opened = True
            try:
                server = _start_server(settings, previous_port, sock=sock)
            except Exception:
                log.exception("Sunucu açılamadı")
                server = None
            if server is None:
                if window is not None:
                    with contextlib.suppress(OSError):
                        window.terminate()
                _remove_lock(settings)
                message_box("Toolia başlatılamadı. Ayrıntı günlük dosyasında:\n"
                            f"{settings.logs_dir / 'toolia.log'}")
                return 1
            log.info("Masaüstü uygulaması açıldı: %s%s", server.url,
                     " (telefon modu)" if settings.lan else "")
            try:
                if not opened:
                    window = open_window(settings, server.url)
                    opened = True
                reason = server.wait(window if wait_window else None, stop)
            finally:
                server.stop()
            if reason != "restart":
                log.info("Masaüstü uygulaması kapandı")
                return 0
            previous_port = settings.port
            log.info("Yeni ayarlarla yeniden başlatılıyor")


class _Server:
    """Arka planda çalışan uvicorn sunucusu + yeniden başlatma isteği. Masaüstü uygulaması ve
    `toolia serve` (baslat.bat) ortak kullanır. `lock`: tek örnek kilidi (yalnızca masaüstü)."""

    def __init__(self, settings: Settings, *, host: str = "127.0.0.1", lock: bool = True,
                 sock: socket.socket | None = None) -> None:
        import uvicorn

        from toolia.api.app import create_app

        self.settings = settings
        self.lock = lock
        self.restart = threading.Event()
        self.app = create_app(settings)
        self.app.state.restart = self.restart.set
        # Telefon modu: yerel ağdan da dinler. Pencere yine 127.0.0.1'e bağlanır.
        if settings.lan:
            host = "0.0.0.0"  # noqa: S104 — telefon modu: bilerek yerel ağa açık
        local = "127.0.0.1" if host == "0.0.0.0" else host  # noqa: S104
        self.url = f"http://{local}:{settings.port}"
        # Kapanışta açık bağlantı (ör. bir işin canlı durum akışı) süresiz beklenmez: süre dolunca
        # uvicorn onları keser, lifespan kapanışı (temizlik iş parçacığı, iş kuyruğu) yine çalışır.
        # Yoksa yeniden başlatmada eski sunucu yarı açık kalırdı (stop() 15 sn bekleyip bırakır).
        # proxy_headers=False: önümüzde vekil sunucu yok. Açıkken (uvicorn varsayılanı)
        # loopback'ten gelen herkes `X-Forwarded-For` ile istemci adresini değiştirebiliyordu;
        # aynı bilgisayardaki başka bir kullanıcı süreç sahibi denetimini atlayıp oturum çerezini
        # alıyordu (GUVENLIK_DENETIM_RAPORU.md, G-02).
        self.server = uvicorn.Server(uvicorn.Config(self.app, host=host, port=settings.port,
                                                    proxy_headers=False, server_header=False,
                                                    log_level="warning", log_config=None,
                                                    timeout_graceful_shutdown=5))
        # `sock`: önceden dinlenen port (`_listen`); kapanışta uvicorn kapatır.
        self.thread = threading.Thread(target=self.server.run, daemon=True, name="sunucu",
                                       args=([sock],) if sock else ())

    def start(self, timeout: float = 60) -> bool:
        self.thread.start()
        deadline = time.monotonic() + timeout
        # Uvicorn'un kendi işareti: kapalı porta bağlanmayı denemek Windows'ta boşa bekletir.
        while not self.server.started:
            if not self.thread.is_alive() or time.monotonic() > deadline:
                return False
            time.sleep(0.02)
        if self.lock:
            _write_lock(self.settings)
        return True

    def wait(self, window: subprocess.Popen | None,
             stop: threading.Event | None = None) -> str:
        """Pencere kapanana ("closed") ya da yeniden başlatma istenene ("restart") kadar bekler.
        Pencere yoksa (Edge/Chrome bulunamadı; `serve`) sunucu süreç sonlanana ya da `stop`
        gelene kadar açık kalır. Sunucu kendiliğinden durursa "crashed"."""
        while True:
            if self.restart.wait(0.25):
                return "restart"
            if window is not None and window.poll() is not None:
                return "closed"
            if stop is not None and stop.is_set():
                return "closed"
            if not self.thread.is_alive():
                return "crashed" if window is None else "closed"

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=15)
        if self.lock:
            _remove_lock(self.settings)


def _start_server(settings: Settings, previous_port: int | None,
                  **server_options) -> _Server | None:
    """Sunucuyu açar. Yeniden başlatmada istenen port bir süre beklenir (eski sunucu yeni
    kapandı); hâlâ doluysa eski port kullanılır (pencere onu biliyor), o da doluysa boş bir port."""
    wanted = settings.port
    if previous_port is not None:
        deadline = time.monotonic() + 5
        while not port_free(wanted) and time.monotonic() < deadline:
            time.sleep(0.2)
        if not port_free(wanted):
            log.warning("Port %s kullanımda; %s ile devam ediliyor", wanted, previous_port)
            wanted = previous_port
    sock = server_options.get("sock")
    if sock is None:
        settings.port = pick_port(wanted)
    try:
        server = _Server(settings, **server_options)
    except BaseException:
        if sock is not None:
            sock.close()
        raise
    try:
        if server.start():
            return server
    except BaseException:  # Ctrl+C açılışın ortasında: yarım sunucu (ve işleri) kalmasın
        server.stop()
        raise
    server.stop()
    return None


def _quiet_console(settings: Settings) -> None:
    """pythonw'da stdout/stderr yoktur (None): yazmaya çalışan kütüphane çöker. Günlüğe yönlenir."""
    if sys.stdout is None or sys.stderr is None:
        stream = open(settings.logs_dir / "konsol.log", "a", encoding="utf-8",  # noqa: SIM115
                      buffering=1)
        sys.stdout = sys.stdout or stream
        sys.stderr = sys.stderr or stream
