"""FastAPI uygulaması: API + derlenmiş arayüzün (web/dist) sunulması."""

from __future__ import annotations

import gzip
import logging
import mimetypes
import threading
import uuid
from collections.abc import Sequence
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.middleware.trustedhost import TrustedHostMiddleware

from toolia import __version__, access, engines, lan, native, paths, tempdirs
from toolia.api import (
    routes_content,
    routes_files,
    routes_jobs,
    routes_md,
    routes_recipes,
    routes_settings,
    routes_snippets,
)
from toolia.api.limits import RequestLimits
from toolia.api.security import COOKIE, SecurityHeaders, SessionGuard, Sessions, app_csp
from toolia.convert.markdown.document import ASSETS as MD_ASSETS
from toolia.convert.markdown.document import katex_script_hash
from toolia.errors import (
    DiskFullError,
    QuotaExceededError,
    TooliaError,
    error_id,
    unexpected_message,
)
from toolia.jobs import JobManager
from toolia.settings import Settings
from toolia.storage import FileNotInStoreError, FileStore

WEB_DIST = paths.web_dist()  # pakette toolia/web, geliştirmede web/dist
CLEANUP_INTERVAL_S = 3600
log = logging.getLogger("toolia")

NO_UI_PAGE = """<!doctype html><html lang="tr"><meta charset="utf-8">
<title>Toolia</title>
<body style="font-family:system-ui;max-width:40rem;margin:4rem auto;padding:0 1rem">
<h1>Toolia</h1>
<p>Sunucu çalışıyor ama arayüz henüz derlenmemiş.</p>
<pre>npm --prefix web install
npm --prefix web run build</pre>
<p>API durumu: <a href="/api/engines">/api/engines</a></p>
</body></html>"""

LAN_LOCKED_PAGE = """<!doctype html><html lang="tr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Toolia</title>
<body style="font-family:system-ui;max-width:30rem;margin:3rem auto;padding:0 1rem">
<h1>Toolia</h1>
<p>Bu bilgisayar telefon modunda. Bağlanmak için bilgisayardaki <b>Ayarlar</b> sayfasındaki QR
kodu telefonun kamerasıyla okut. QR kod tek kullanımlıktır ve birkaç dakika geçerlidir; önceden
okutulmuşsa Ayarlar'daki yeni kodu kullan. Bağlantı birkaç saat sonra ya da telefonun ağ adresi
değişince kendiliğinden kapanır; o zaman QR kodu yeniden okut.</p>
</body></html>"""


class EngineCache:
    """Motor taraması birkaç alt süreç çalıştırır; sonucu saklayıp istendiğinde yeniler."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        self._value: list[engines.EngineStatus] | None = None

    def get(self, refresh: bool = False) -> list[engines.EngineStatus]:
        with self._lock:
            if refresh or self._value is None:
                self._value = engines.detect_all(self._settings)
            return self._value


def _setup_logging(settings: Settings) -> None:
    target = settings.logs_dir / "toolia.log"
    for h in [h for h in log.handlers if isinstance(h, RotatingFileHandler)]:
        if Path(h.baseFilename) == target.resolve():
            return
        log.removeHandler(h)  # başka veri klasörüyle yeniden oluşturuldu (testler)
        h.close()
    handler = RotatingFileHandler(target, maxBytes=2_000_000,
                                  backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)


def _cleanup_loop(store: FileStore, jobs: JobManager, settings: Settings,
                  stop: threading.Event) -> None:
    while True:
        # Saklama süresi Ayarlar'dan değişebilir: her turda güncel değer okunur.
        hours = settings.retention_hours
        try:
            removed = store.cleanup(hours)
            if removed:
                log.info("Temizlik: %d eski dosya silindi", removed)
            old = jobs.cleanup(hours)
            if old:
                log.info("Temizlik: %d eski iş kaydı silindi", old)
            # Silinemeyip %TEMP%'te kalan geçici klasörler (şifresi çözülmüş PDF kopyası
            # olabilir): açılışta ve her turda bir günden eskiler silinir.
            tempdirs.sweep_stale()
        except Exception:
            log.exception("Temizlik başarısız")
        if stop.wait(CLEANUP_INTERVAL_S):
            return


WEB_MIME_TYPES = {
    ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
    ".wasm": "application/wasm", ".json": "application/json", ".svg": "image/svg+xml",
    ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf",
}


def register_mime_types() -> None:
    """Python dosya türünü Windows kayıt defterinden okur. Bazı makinelerde `.mjs` hiç yoktur ya da
    `.js` `text/plain` olarak kayıtlıdır (bazı programlar bunu bozar): tarayıcı modül betiğini
    reddeder, pdf.js yüklenmez, arayüzde hiçbir sayfa çizilmez. Kayıt defterine güvenilmez."""
    for ext, mime in WEB_MIME_TYPES.items():
        mimetypes.add_type(mime, ext)


def _log_safe(value: object) -> str:
    """Günlük enjeksiyonunu önler: satır sonu karakterlerini boşlukla değiştirir."""
    return str(value).replace("\r", " ").replace("\n", " ")


def create_app(settings: Settings, *, start_background: bool = True) -> FastAPI:
    register_mime_types()
    if not settings.lan and settings.host not in lan.LOOPBACK_HOSTS:
        # Telefon modu dışında eşleştirme yok: bu bilgisayara özgü oturum herkese verilirdi.
        raise ValueError(f"host = \"{settings.host}\" güvenli değil: yerel ağdan bağlanmak için "
                         "host ayarını kaldırıp lan = true kullan.")
    settings.ensure_dirs()
    _setup_logging(settings)
    store = FileStore(settings.files_dir, settings.max_upload_mb)
    jobs = JobManager(store, settings)
    stop = threading.Event()
    sessions = Sessions(lan=settings.lan)
    if settings.lan:
        settings.allowed_hosts = list(dict.fromkeys([*settings.allowed_hosts, *lan.lan_ips()]))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if start_background:
            threading.Thread(target=_cleanup_loop,
                             args=(store, jobs, settings, stop),
                             daemon=True, name="temizlik").start()
        yield
        stop.set()
        jobs.shutdown()

    # API belgeleri kapalı: CDN'den yüklenir (çevrimdışı açılmaz) ve kullanıcıya gerekmez.
    app = FastAPI(title="Toolia", version=__version__, docs_url=None, redoc_url=None,
                  openapi_url=None, lifespan=lifespan)
    # Sıra önemli: dıştaki (son eklenen) önce çalışır. Başlıklar her yanıtta, önce Host, sonra
    # oturum, sonra boyut. Boyut sınırı oturumun içinde: önceden en dıştaydı ve oturumsuz bir
    # istemci sahte büyük Content-Length ile 507 yanıtından sürücü harfini ve boş alanı,
    # güvenlik başlıkları olmadan öğrenebiliyordu (GUVENLIK_DENETIM_RAPORU.md, M-03). Gövde yine
    # okunmadan reddedilir: oturum denetimi gövdeye dokunmaz.
    app.add_middleware(RequestLimits, request_mb=settings.max_request_mb,
                       data_dir=settings.data_dir)
    app.add_middleware(SessionGuard, sessions=sessions, allowed_hosts=settings.allowed_hosts)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    app.add_middleware(SecurityHeaders, csp=app_csp(katex_script_hash()))
    app.state.settings = settings
    access.register_host_paths(settings.data_dir, settings.vault_path)  # cihaza gösterilmez
    app.state.store = store
    app.state.jobs = jobs
    app.state.sessions = sessions
    # Yeniden başlatma kancasını sunucuyu açan döngü koyar (desktop._Server: masaüstü ve `serve`).
    app.state.restart = None
    app.state.restart_pending = set()
    app.state.preview_assets = routes_md.PreviewAssets()
    engine_cache = EngineCache(settings)

    @app.exception_handler(TooliaError)
    async def _app_error(request: Request, exc: TooliaError):
        status = (
            404 if isinstance(exc, FileNotInStoreError) else
            413 if isinstance(exc, QuotaExceededError) else
            507 if isinstance(exc, DiskFullError) else
            400
        )
        body: dict[str, str] = {"detail": access.redact(str(exc))}
        if exc.code:
            body["error_code"] = exc.code
        return JSONResponse(body, status_code=status)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        eid = error_id()
        log.error("[%s] %s %s beklenmedik hata", eid, _log_safe(request.method),
                  _log_safe(request.url.path), exc_info=exc)
        return JSONResponse({"detail": access.redact(unexpected_message(exc, eid))},
                            status_code=500)

    @app.exception_handler(ValidationError)
    async def _validation_error(request: Request, exc: ValidationError):
        return JSONResponse({"detail": _first_error(exc.errors())}, status_code=422)

    @app.exception_handler(RequestValidationError)
    async def _request_validation_error(request: Request, exc: RequestValidationError):
        return JSONResponse({"detail": _first_error(exc.errors())}, status_code=422)

    instance = uuid.uuid4().hex[:12]

    @app.get("/api/health")
    def health() -> JSONResponse:
        # "app" alanı: aynı portta başka bir uygulama varsa onu bizimki sanmayalım. "instance":
        # yeniden başlatmadan sonra arayüz yeni sunucunun açıldığını buradan anlar. Arayüz port
        # değişince yeni adresi (başka köken) okumadan yoklar: yalnızca bu yanıt köken dışına
        # verilebilir (içeriği yine okunamaz, CORS yok).
        return JSONResponse({"status": "ok", "app": "toolia", "version": __version__,
                             "instance": instance},
                            headers={"Cross-Origin-Resource-Policy": "cross-origin",
                                     "Cache-Control": "no-store"})

    @app.get("/api/session")
    def session(request: Request) -> JSONResponse:
        if not _same_windows_user(request):
            return JSONResponse({"detail": OTHER_USER_MESSAGE}, status_code=403)
        if settings.lan and not _trusted(request, sessions):
            return JSONResponse({"detail": "Telefon modunda bağlanmak için bilgisayardaki QR "
                                           "kodu okut."}, status_code=403)
        resp = JSONResponse({"ok": True, "version": __version__})
        # Eşleşmiş cihaz kendi çerezini korur; bu bilgisayarın oturumu ona verilmez.
        if not settings.lan or _is_local(request):
            _set_cookie(resp, sessions.local)
        return resp

    @app.get("/api/engines")
    def get_engines(refresh: bool = False) -> dict:
        # Telefon modundaki cihaz: motorları yeniden yoklatamaz (alt süreç başlatır) ve bu
        # bilgisayarın klasör yollarını (kullanıcı adı dahil) görmez (GUVENLIK_DENETIM_RAPORU.md,
        # M-03).
        local = not access.is_device()
        found = [e.to_dict() for e in engine_cache.get(refresh and local)]
        if not local:
            for e in found:
                e["path"] = None

        def host(value) -> str | None:
            return str(value) if value and local else None

        return {
            "engines": found,
            "libraries": engines.python_libraries(),
            "data_dir": host(settings.data_dir) or "",
            "config_file": host(settings.config_file),
            "vault_path": host(settings.vault_path),
            "retention_hours": settings.retention_hours,
            "log_file": host(settings.logs_dir / "toolia.log") or "",
            "version": __version__,
            "installed": paths.install_root() is not None,
            "windows": engines.on_windows(),
            "install_dir": host(paths.install_root()),
        }

    @app.get("/api/update")
    def check_update() -> dict:
        """Yalnızca kullanıcı isteyince: GitHub'daki son sürümle karşılaştırır (dosya gitmez).
        Yalnız bu bilgisayardan: telefondaki cihaz bilgisayara dış istek attıramaz (M-03)."""
        from toolia import update

        if access.is_device():
            raise TooliaError("Güncellemeyi yalnızca uygulamanın çalıştığı bilgisayar "
                              "denetleyebilir.")
        return update.check(__version__)

    @app.get("/api/lan")
    def lan_info(request: Request, ip: str | None = None) -> dict:
        if not settings.lan:
            return {"enabled": False}
        if not _is_local(request):
            raise TooliaError("QR kod yalnızca sunucunun çalıştığı bilgisayarda gösterilir.")
        ips = lan.lan_ips()
        token = sessions.pair_token
        urls = [f"http://{addr}:{settings.port}/?t={token}" for addr in ips]
        selected_ip = ip if ip and ip in ips else (ips[0] if ips else None)
        selected_url = (f"http://{selected_ip}:{settings.port}/?t={token}"
                        if selected_ip else None)
        return {
            "enabled": True,
            "urls": urls,
            "ips": ips,
            "selected_ip": selected_ip,
            "port": settings.port,
            "qr_svg": lan.qr_svg(selected_url) if selected_url else None,
            "devices": [{"ip": d.ip, "paired_at": d.paired_at} for d in sessions.devices()],
        }

    @app.delete("/api/lan/devices")
    def revoke_devices(request: Request) -> dict:
        if not _is_local(request):
            raise TooliaError("Bağlantıları yalnızca sunucunun çalıştığı bilgisayar kesebilir.")
        revoked = sessions.revoke_devices()
        routes_snippets.forget_devices(settings.data_dir)  # cihazların şablonları (G-11)
        store.forget_devices()  # dosyaları ve imzaları (M-01)
        return {"revoked": revoked}

    app.include_router(routes_files.router)
    app.include_router(routes_jobs.router)
    app.include_router(routes_md.router)
    app.include_router(routes_snippets.router)
    app.include_router(routes_content.router)
    app.include_router(routes_recipes.router)
    app.include_router(routes_settings.router)
    app.mount("/api/md/katex", StaticFiles(directory=MD_ASSETS / "katex"), name="katex")
    _mount_ui(app, WEB_DIST, sessions, lan_mode=settings.lan)
    return app


def _first_error(errors: Sequence) -> str:
    if not errors:
        return "Geçersiz istek."
    e = errors[0]
    where = ".".join(str(p) for p in e.get("loc", ()) if p not in ("body",))
    msg = str(e.get("msg", "geçersiz")).removeprefix("Value error, ")
    return f"{where}: {msg}" if where else msg


def _is_local(request: Request) -> bool:
    host = request.client.host if request.client else ""
    return host in lan.LOOPBACK_HOSTS


OTHER_USER_MESSAGE = ("Toolia bu bilgisayardaki başka bir kullanıcı hesabı için çalışıyor; "
                      "onun dosyalarına erişilemez.")


def _same_windows_user(request: Request) -> bool:
    """Loopback'ten gelen istek bu kullanıcı hesabının (Windows, Linux) bir sürecinden mi?
    Paylaşılan bilgisayarda başka bir kullanıcı oturum çerezini alamaz (GUVENLIK_PLANI.md,
    adım 8)."""
    client = request.client
    if not client or client.host not in lan.LOOPBACK_HOSTS:
        return True  # yerel ağdan gelen istek: telefon modu kuralları geçerli
    return native.loopback_peer_is_same_user(client.host, client.port)


def _trusted(request: Request, sessions: Sessions) -> bool:
    """Bu bilgisayardan mı, yoksa daha önce eşleşmiş (geçerli çerezli) bir cihazdan mı?"""
    ip = request.client.host if request.client else ""
    return _is_local(request) or sessions.is_valid(request.cookies.get(COOKIE), ip)


def _set_cookie(resp, token: str) -> None:
    resp.set_cookie(COOKIE, token, httponly=True, samesite="strict", path="/")


def _static_files(dist: Path) -> dict[str, Path]:
    """Arayüz klasöründeki (assets dışı: simgeler, tema.js) dosyalar, açılışta bir kez.

    İstekteki yol yalnız bu sözlükte aranır; güvenilmeyen yolla dosya sistemine hiç dokunulmaz.
    Önceden `dist / path` kullanılıyordu: Windows'ta `/%5c%5csunucu%5cpay%5ca` (ya da
    `///sunucu/pay/a`) onu UNC yoluna çeviriyor, `resolve()`/`is_file()` daha klasör denetiminden
    önce SMB bağlantısı açıp kullanıcının NTLMv2 özetini sızdırıyordu. Bu uç oturum istemez:
    herhangi bir web sitesi `<img src="http://127.0.0.1:8790/...">` ile tetikleyebiliyordu
    (GUVENLIK_DENETIM_RAPORU.md, G-03). /assets'i Starlette sunar (mutlak yolları reddeder)."""
    if not dist.is_dir():
        return {}
    files = {}
    for p in dist.rglob("*"):
        rel = p.relative_to(dist)
        if rel.parts[0] != "assets" and p.is_file() and not p.is_symlink():
            files[rel.as_posix()] = p
    return files


class _Assets(StaticFiles):
    """Derlenmiş arayüz dosyaları. Adları içerik özeti taşır: tarayıcı bir daha sormaz.

    Telefona betik ve stiller gzip ile gider (ilk açılış 655 → 196 KB). Yalnız bu klasör: herkese
    açık, sır içermeyen dosyalar. `/api` yanıtları sıkıştırılmaz (BREACH, canlı akış)."""

    GZIP_SUFFIXES = (".js", ".mjs", ".css", ".svg")

    def __init__(self, directory: Path) -> None:
        super().__init__(directory=directory)
        self._gzipped: dict[Path, bytes] = {}

    async def get_response(self, path: str, scope):
        resp = await super().get_response(path, scope)
        if resp.status_code not in (200, 304):
            return resp
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        if not isinstance(resp, FileResponse) or not path.endswith(self.GZIP_SUFFIXES):
            return resp
        resp.headers["Vary"] = "Accept-Encoding"
        request = Headers(scope=scope)
        client = scope.get("client")
        if (scope["method"] != "GET" or "range" in request
                or "gzip" not in request.get("accept-encoding", "")
                or not client or client[0] in lan.LOOPBACK_HOSTS):
            return resp
        file = Path(resp.path)
        if file not in self._gzipped:
            self._gzipped[file] = await run_in_threadpool(
                lambda: gzip.compress(file.read_bytes(), 6, mtime=0))
        headers = {k: v for k, v in resp.headers.items() if k in ("cache-control", "vary")}
        return Response(self._gzipped[file], media_type=resp.media_type,
                        headers=headers | {"Content-Encoding": "gzip"})


def _mount_ui(app: FastAPI, dist: Path, sessions: Sessions, *, lan_mode: bool) -> None:
    index = dist / "index.html"
    if (dist / "assets").is_dir():
        app.mount("/assets", _Assets(dist / "assets"), name="assets")
    static = _static_files(dist)

    # Tek sayfalık uygulama: /api dışındaki her yol index.html'e düşer.
    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str, request: Request, t: str = ""):
        if path.startswith("api/"):
            return JSONResponse({"detail": "Bulunamadı"}, status_code=404)
        if file := static.get(path):
            return FileResponse(file)
        if lan_mode and not _trusted(request, sessions):
            host = request.client.host if request.client else "?"
            device_token = sessions.pair(t, host) if t else None
            if device_token is None:
                return HTMLResponse(LAN_LOCKED_PAGE, status_code=403)
            # Eşleşti: cihaza kendi çerezini ver, belirteci adres çubuğundan sil.
            log.info("Telefon modu: yeni cihaz eşleşti (%s)", _log_safe(host))
            resp = RedirectResponse("/", status_code=303)
            _set_cookie(resp, device_token)
            return resp
        if not _same_windows_user(request):
            return HTMLResponse(f"<!doctype html><meta charset=utf-8><p>{OTHER_USER_MESSAGE}",
                                status_code=403)
        resp = FileResponse(index) if index.is_file() else HTMLResponse(NO_UI_PAGE)
        # Sayfa oturum çerezini verir ve hangi sürümün betiklerinin yükleneceğini seçer.
        resp.headers["Cache-Control"] = "no-cache"
        if not lan_mode or _is_local(request):
            _set_cookie(resp, sessions.local)
        return resp
