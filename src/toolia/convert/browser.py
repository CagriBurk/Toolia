"""Baskı için çevrimdışı ve yalıtılmış tarayıcı. Yazdırılan belge güvenilir değildir.

"Dosyalar internete çıkmaz" vaadi burada korunur. Katmanlar:
1. Tarayıcı ölü bir vekil sunucu (proxy) ile başlar: ağ yığınından çıkan her şey (http, WebSocket,
   DNS ön yükleme, tarayıcının kendi arka plan istekleri) oraya gider ve düşer. WebSocket
   `page.route`'a takılmadığı için asıl koruması budur. (`page.route_web_socket` kullanılmaz:
   Playwright'ın eşzamanlı API'sinde sayfa açılışını kilitliyor.)
2. `context.route` her isteği (açılır pencereler dahil) denetler: yalnızca `allow_file`'ın izin
   verdiği yerel dosyalar açılır.
   Bir belge `<iframe src="file:///...">` ile diskteki başka bir dosyayı PDF'e gömemez.
   Sunucu adlı `file://SUNUCU/...` adresleri hiç yerel sayılmaz: tarayıcı onları UNC yolu
   olarak açar ve SMB bağlantısı proxy'den geçmez (`file_url_path`).
3. Betiği çalışan belge `file://` kökeninde açılmaz, `VIRTUAL_ORIGIN`'den sunulur. Belgenin
   açtığı pencerenin ilk isteği arada bir 2. katmana takılmadan çıkıyordu; http kökenindeki
   belge `file:` adresini hiç açamaz, Chromium isteği başlatmadan durdurur.
"""

from __future__ import annotations

import contextlib
import mimetypes
import re
import threading
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote, unquote, urlparse
from urllib.request import url2pathname

from toolia.safepath import is_network_path, safe_relative

# 9 numaralı port (discard) dinlenmez; bağlantı hemen reddedilir. Tarayıcı varsayılan olarak
# loopback'i vekilden muaf tutar; `<-loopback>` bu muafiyeti kaldırır.
OFFLINE_ARGS = [
    "--proxy-server=http://127.0.0.1:9",
    "--proxy-bypass-list=<-loopback>",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-sync",
    "--no-first-run",
    "--no-default-browser-check",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
]
_LOCAL_SCHEMES = ("data:", "about:", "blob:")
# HTML belge bu sanal kökenden sunulur: `file://` adresinde betik `location.href` ile
# bilgisayardaki tam yolu (kullanıcı adı dahil) okuyup PDF'e yazabiliyordu (D-01). `.invalid`
# alan adı hiçbir zaman çözülmez; istek `context.route`'ta karşılanır, ağa çıkmaz.
VIRTUAL_ORIGIN = "http://belge.toolia.invalid/"
# Komut satırındaki belgenin klasörü. Kökte değil: `../a.png` buranın dışına düşer ve engellenir.
FOLDER_URL = VIRTUAL_ORIGIN + "belge/"
# Chromium'un http kökeninden `file:` açılmasını durdurunca konsola yazdığı ileti; istek
# `context.route`'a hiç gelmediği için uyarı buradan üretilir.
_LOCAL_REFUSED = "Not allowed to load local resource: "
# Windows kayıt defterindeki eşlemeler karışmasın (`.js` orada `text/plain` olabiliyor).
_MIME = mimetypes.MimeTypes()


MARKER_FLAG = "--pa-isaret"


def launch_offline(playwright, executable_path: str, marker: str | None = None):
    """Başsız, ağsız tarayıcı. `marker`: komut satırına eklenen (tarayıcının yok saydığı) işaret;
    takılan ya da iptal edilen baskıda süreç ağacı bununla bulunup öldürülür
    (`OfflineBrowser`)."""
    from toolia import engines

    args = OFFLINE_ARGS + ([f"{MARKER_FLAG}={marker}"] if marker else [])
    overrides = {}
    if snap_tmp := engines.snap_temp_base(executable_path):
        overrides["TMPDIR"] = str(snap_tmp)
    env = engines.engine_environment(
        include_profile=True,
        include_display=not engines.on_windows(),
        overrides=overrides or None,
    )
    return playwright.chromium.launch(
        executable_path=executable_path, headless=True, args=args, env=env,
    )


# Yedek tarayıcı: iş bitince aynı iş parçacığında boş bir tarayıcı açılır, sıradaki baskı onu
# alır (açılış ~1 sn sürüyordu). Her belge yine kendi tarayıcısında basılır: belge görmüş tarayıcı
# geri konmaz, çünkü ele geçirilmiş süreç sonraki belgeyi okuyabilirdi (K6). İş parçacığına
# bağlıdır: Playwright'ın eşzamanlı API'si açıldığı parçacıkta kullanılır ve orada aynı anda tek
# örnek olabilir.
_idle = threading.local()


def prepare_spare(executable_path: str) -> None:
    """Bu iş parçacığı için boş tarayıcı açar (varsa dokunmaz)."""
    _stop_used()
    spare = getattr(_idle, "spare", None)
    if spare is not None and spare.executable_path == executable_path and spare.usable():
        return
    drop_spare()
    spare = OfflineBrowser(executable_path)
    spare._launch()
    _idle.spare = spare


def drop_spare() -> None:
    _stop_used()
    spare = getattr(_idle, "spare", None)
    _idle.spare = None
    if spare is not None:
        spare.stop()


def stop_later(used: OfflineBrowser) -> None:
    """Kapanış (~0,5 sn) sonucu bekletmesin: `prepare_spare`, `drop_spare` ya da sıradaki
    `start` kapatır."""
    _stop_used()
    _idle.used = used


def _stop_used() -> None:
    used = getattr(_idle, "used", None)
    _idle.used = None
    if used is not None:
        used.stop()


class OfflineBrowser:
    """Playwright + işaretli tarayıcı. Kesilemeyen çağrıları (`page.pdf`, `evaluate`) `guard`
    ile korur: süre dolunca ya da iş iptal edilince tarayıcı süreç ağacı öldürülür, çağrı
    hatayla döner ve `TimedOut` / `Cancelled` yükselir. Sunucu kapanırken de öldürülür.

        with OfflineBrowser(path) as ob:
            with ob.guard(timeout=120):
                page = new_offline_page(ob.browser, ...)
                ...
    """

    def __init__(self, executable_path: str) -> None:
        self.executable_path = executable_path
        self.browser = None
        self._pw = None
        self._marker = ""
        self._key: int | None = None

    def _kill(self) -> None:
        from toolia import proc

        if self._marker:
            proc.kill_marked(self._marker)

    def usable(self) -> bool:
        """Boşta beklerken ölmüş olabilir; Playwright bunu ancak bir çağrıda fark eder."""
        if self.browser is None:
            return False
        try:
            self.browser.new_context().close()
            return True
        except Exception:
            return False

    def start(self) -> None:
        _stop_used()
        spare = getattr(_idle, "spare", None)
        if spare is not None:
            _idle.spare = None
            if spare.executable_path == self.executable_path and spare.usable():
                self.browser, self._pw = spare.browser, spare._pw
                self._marker = spare._marker
                proc_key, spare._key = spare._key, None
                self._rekey(proc_key)
                return
            spare.stop()
        self._launch()

    def _rekey(self, old: int | None) -> None:
        """Kapanış temizliğindeki kayıt artık bu nesnenin."""
        from toolia import proc

        self._key = proc.register(self._kill)
        if old is not None:
            proc.unregister(old)

    def _launch(self) -> None:
        import uuid

        from playwright.sync_api import sync_playwright

        from toolia import proc

        self._marker = uuid.uuid4().hex
        self._pw = sync_playwright().start()
        try:
            self.browser = launch_offline(self._pw, self.executable_path, self._marker)
        except Exception:
            self._pw.stop()
            self._pw = None
            raise
        self._key = proc.register(self._kill)

    def ensure(self) -> None:
        """Önceki baskıda öldürüldüyse yeniden başlatır (çok dosyalı baskı sürsün)."""
        if self.browser is not None and self.browser.is_connected():
            return
        self.stop()
        self.start()

    def stop(self) -> None:
        from toolia import proc

        try:
            if self.browser is not None and self.browser.is_connected():
                self.browser.close()
        except Exception:
            self._kill()
        finally:
            self.browser = None
            if self._key is not None:
                proc.unregister(self._key)
                self._key = None
            if self._pw is not None:
                with contextlib.suppress(Exception):
                    self._pw.stop()
                self._pw = None

    @contextlib.contextmanager
    def guard(self, timeout: float):
        from toolia import proc

        with proc.Watchdog(self._kill, timeout) as dog:
            try:
                yield
            except Exception:
                dog.check()  # tarayıcıyı bekçi öldürdüyse asıl neden: iptal / zaman aşımı
                raise
            dog.check()

    def __enter__(self) -> OfflineBrowser:
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop()


LOCAL_FILE_HOSTS = ("", "localhost")


def file_url_path(url: str) -> Path | None:
    """file: adresinin yerel yolu; çözülemezse ya da adres başka bir bilgisayarı gösteriyorsa
    (`file://SUNUCU/...`) None.

    Sunucu adı atılıp yalnızca yola bakılırsa betik, kendi yolunu (`location.pathname`) bir
    sunucu adının arkasına ekleyerek denetimi geçerdi: `file://saldirgan/C:/.../belge.html`
    "belgenin kendisi" sayılır, tarayıcı ise onu UNC yolu olarak açıp proxy'yi atlayarak SMB ile
    bağlanırdı (NTLM özeti sızar; GUVENLIK_PLANI.md, adım 3).

    Sunucu adı yola da saklanabilir: `file:////sunucu/pay/a` (boş sunucu adı) ve
    `file://localhost//sunucu/pay/a` yolu `\\\\sunucu\\pay\\a` UNC yoluna çözülür; çağıranın
    `resolve()`'u SMB bağlantısı açardı (GUVENLIK_DENETIM_RAPORU.md, G-04). Onlar da None."""
    try:
        parsed = urlparse(url)
        if parsed.netloc.lower() not in LOCAL_FILE_HOSTS:
            return None
        if is_network_path(parsed.path):
            return None
        path = url2pathname(parsed.path)
        return None if is_network_path(path) else Path(path)
    except (ValueError, OSError):
        return None


def is_remote_file_url(url: str) -> bool:
    """Başka bir bilgisayarı gösteren file: adresi (sunucu adı adreste ya da yolda)."""
    try:
        if not url.startswith("file:"):
            return False
        parsed = urlparse(url)
        return (parsed.netloc.lower() not in LOCAL_FILE_HOSTS or is_network_path(parsed.path)
                or is_network_path(url2pathname(parsed.path)))
    except (ValueError, OSError):
        return True


def folder_url(source: Path) -> str:
    return FOLDER_URL + quote(source.name)


def serve_folder(source: Path) -> Callable[[str], Path | None]:
    """`source` (çözülmüş yol) ile klasöründeki dosyaları `FOLDER_URL` altında bulan işlev.
    Klasörün dışı None döner; yazım denetimi diske dokunmadan önce yapılır (K1)."""
    base = source.parent

    def find(url: str) -> Path | None:
        address = url.split("#", 1)[0].split("?", 1)[0]
        if not address.startswith(FOLDER_URL):
            return None
        rel = unquote(address[len(FOLDER_URL):])
        if rel == source.name:
            return source
        path = safe_relative(base, rel)
        if path is None:
            return None
        try:
            real = path.resolve()
        except (OSError, ValueError):
            return None
        return real if real.is_relative_to(base) else None

    return find


def _content_type(path: Path) -> str:
    kind = _MIME.guess_type(path.name, strict=False)[0] or "application/octet-stream"
    if kind == "text/html":
        # Bildirilmemiş UTF-8'i Chromium yalnız `file:` belgesinde kendisi tanır.
        raw = path.read_bytes()
        if not re.search(rb"charset", raw[:1024], re.IGNORECASE):
            with contextlib.suppress(UnicodeDecodeError):
                raw.decode("utf-8")
                kind += "; charset=utf-8"
    return kind


def new_offline_page(browser, allow_file: Callable[[Path], bool], blocked: list[str],
                     serve: Callable[[str], Path | None] | None = None):
    """Kendi bağlamında sayfa açar. Engellenen adresler `blocked`'a eklenir. `serve`: sanal
    kökendeki (`VIRTUAL_ORIGIN`) adres → sunulacak dosya; None dönen adres engellenir. İşin
    bitince `page.context.close()` çağır."""
    context = browser.new_context(service_workers="block")
    page = context.new_page()

    def route(r) -> None:
        url = r.request.url
        if url.startswith(VIRTUAL_ORIGIN):
            path = serve(url) if serve is not None else None
            # `file:` kökeninde betik komşu dosyayı `fetch` ile okuyamazdı; burada da okuyamaz.
            if path is not None and r.request.resource_type not in ("fetch", "xhr"):
                try:
                    r.fulfill(path=str(path), content_type=_content_type(path))
                except OSError:  # klasörde yok ya da okunamıyor: engel değil, uyarı da yok
                    r.abort()
                return
            if url != VIRTUAL_ORIGIN + "favicon.ico":  # tarayıcı kendisi ister; uyarı olmasın
                blocked.append(url)
            r.abort()
            return
        if url.startswith(_LOCAL_SCHEMES):
            r.continue_()
            return
        if url.startswith("file:"):
            path = file_url_path(url)
            if path is not None:
                try:
                    allowed = allow_file(path.resolve())
                except (OSError, ValueError):
                    allowed = False
                if allowed:
                    r.continue_()
                    return
        blocked.append(url)
        r.abort()

    # Bağlamın tamamına: `window.open(...)` ya da `<a target=_blank>` ile açılan yeni sayfanın
    # kendi `page.route`'u yoktu; `file://sunucu/...` isteği denetimsiz çıkıp SMB ile
    # bağlanabiliyordu (GUVENLIK_DENETIM_RAPORU.md, G-05).
    context.route("**/*", route)

    def console(message) -> None:
        if message.type == "error" and message.text.startswith(_LOCAL_REFUSED):
            blocked.append(message.text.removeprefix(_LOCAL_REFUSED).strip())

    if serve is not None:
        context.on("console", console)
    return page


def blocked_warnings(blocked: list[str], prefix: str = "") -> list[str]:
    """Engellenen adresler için kullanıcıya gösterilecek uyarılar."""
    out = []
    for url in dict.fromkeys(blocked):
        if url.startswith(VIRTUAL_ORIGIN):
            name = url[len(VIRTUAL_ORIGIN):].split("?", 1)[0].split("#", 1)[0] or url
            out.append(f"{prefix}Belgenin dışındaki yerel dosya güvenlik için açılmadı: {name}")
        elif is_remote_file_url(url):
            out.append(f"{prefix}Başka bir bilgisayardaki dosya güvenlik için açılmadı: {url}")
        elif url.startswith("file:"):
            path = file_url_path(url)
            name = path.name if path is not None else url
            out.append(f"{prefix}Belgenin dışındaki yerel dosya güvenlik için açılmadı: {name}")
        else:
            out.append(f"{prefix}Uzak kaynak çevrimdışı olduğu için yüklenmedi: {url}")
    return out
