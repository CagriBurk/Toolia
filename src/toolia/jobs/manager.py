"""İş kuyruğu: iş parçacığı havuzları, tür başına eşzamanlılık sınırı, ilerleme, iptal, kayıt.

Redis/Celery gibi dış bir kuyruk yok; tek kullanıcılı yerel uygulama için gereksiz.

- Sınırlı türlerin (tarayıcı, LibreOffice, OCR) her birinin kendi tek iş parçacıklı sırası var:
  sırada bekleyen dört OCR işi genel havuzu tutmaz, basit bir birleştirme beklemeden çalışır.
- İptal bir bayraktır (`threading.Event`). Çekirdek ilerleme bildirirken (`report`), alt süreç
  beklerken (`proc.run`/`spawn`) ve tarayıcı baskısında (`OfflineBrowser.guard`) görülür;
  alt süreç ağacı hemen öldürülür.
- İşin kullandığı dosyalar, iş sıraya girdiği andan bitene kadar temizlikten korunur.
- İş kayıtları diskte JSON; dosya saklama süresiyle aynı sürede silinir.
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, fields
from pathlib import Path

from toolia import access, engines, proc
from toolia.convert import browser
from toolia.errors import TooliaError, error_id, is_disk_full, unexpected_message
from toolia.jobs import workers
from toolia.storage import file_ids_in

log = logging.getLogger("toolia.jobs")

# Aynı anda en fazla kaç tane: tarayıcı/LibreOffice/OCR bellek ve işlemci yer. LaTeX
# derlemeleri MiKTeX paket veritabanı / biber önbellek kilitlerine, motor kurulumları da
# winget'e birlikte çarpmasın diye tek tek çalışır.
LIMITS = {
    "md_to_pdf": 1,
    "office_to_pdf": 1,
    "convert": 1,
    "ocr": 1,
    "compress": 2,
    "tex_to_pdf": 1,
    "install_engine": 1,
    "pdf_to_word": 1,
    "pdf_to_excel": 1,
    "pdf_to_md": 1,
    "pdf_to_images": 1,
    "pipeline": 1,
}
# Aynı dış motoru kullanan türler tek iş parçacıklı ortak havuzu paylaşır: LibreOffice; OCR
# (reçetenin OCR adımı da Tesseract açar, ayrı havuzda tek OCR sınırı aşılıyordu).
SHARED_POOLS = {
    "office_to_pdf": "libreoffice",
    "convert": "libreoffice",
    "ocr": "ocr",
    "pipeline": "ocr",
}
DONE_STATUSES = frozenset({"bitti", "hata", "iptal"})
GENERAL_WORKERS = 4
SPARE_IDLE_S = 120  # boş bekleyen yedek tarayıcı (~250 MB) bu süre sonra kapanır
KEEP_JOBS = 200  # bellekte ve diskte tutulan en fazla kayıt
# Bir sahibin (bu bilgisayar ya da eşleşmiş bir cihaz) aynı anda bitmemiş en fazla iş sayısı
# (M-02). Arayüz her eylemde tek iş açar; sınır yalnız sıraya sınırsız iş yığılmasını (bellek,
# disk kaydı, temizlikten korunan dosyalar) önler. Sahip başına: cihaz bilgisayarı kilitleyemez.
MAX_PENDING_JOBS = 100
# Yanıtlarda `request`in yalnızca küçük alanları gider (arayüz `file` vb. kullanır); sayfa
# listesi ya da işlem listesi gibi büyük alanlar her yoklamada gönderilmez.
SUMMARY_MAX_STR = 300
SUMMARY_MAX_LIST = 50

# Eski ad: iptal artık bütün katmanlarda ortak.
JobCancelled = proc.Cancelled


@dataclass
class Job:
    id: str
    type: str
    status: str  # bekliyor | calisiyor | bitti | hata | iptal
    created: float
    request: dict
    progress: float = 0.0
    message: str = ""
    started: float | None = None
    finished: float | None = None
    outputs: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    error_code: str | None = None
    rev: int = 0  # her değişiklikte artar; canlı izleme (SSE) farkı buradan anlar
    # None: bu bilgisayar; metin: eşleşmiş cihaz. İş bu kimlikle çalışır (`toolia.access`).
    owner: str | None = None
    _held: set[str] = field(default_factory=set, repr=False)

    @property
    def done(self) -> bool:
        return self.status in DONE_STATUSES

    def to_dict(self) -> dict:
        # Eşzamanlı worker mutasyonlarına karşı kopyalar
        outputs = list(self.outputs)
        warnings = list(self.warnings)
        req = dict(self.request) if isinstance(self.request, dict) else self.request
        return {
            "id": self.id,
            "type": self.type,
            "status": self.status,
            "created": self.created,
            "request": req,
            "progress": self.progress,
            "message": self.message,
            "started": self.started,
            "finished": self.finished,
            "outputs": outputs,
            "warnings": warnings,
            "error": self.error,
            "error_code": self.error_code,
            "rev": self.rev,
            "owner": self.owner,
        }

    def view(self) -> dict:
        """API yanıtı: büyük istek alanları çıkarılmış."""
        d = self.to_dict()
        d.pop("owner", None)
        d["request"] = request_summary(d["request"])
        return d


_JOB_FIELDS = {f.name for f in fields(Job) if not f.name.startswith("_")}


def request_summary(request: dict) -> dict:
    out = {}
    for key, value in request.items():
        if isinstance(value, str) and len(value) > SUMMARY_MAX_STR:
            continue
        if isinstance(value, list) and (len(value) > SUMMARY_MAX_LIST or not all(
                isinstance(v, (str, int, float, bool)) for v in value)):
            continue
        if isinstance(value, dict) and len(json.dumps(value)) > SUMMARY_MAX_STR * 4:
            continue
        out[key] = value
    return out


class JobManager:
    def __init__(self, store, settings, max_workers: int = GENERAL_WORKERS) -> None:
        self.store = store
        self.settings = settings
        self.dir = Path(settings.jobs_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="is")
        shared: dict[str, ThreadPoolExecutor] = {}
        self._limited: dict[str, ThreadPoolExecutor] = {}
        for t, n in LIMITS.items():
            group = SHARED_POOLS.get(t)
            if group is not None:
                if group not in shared:
                    shared[group] = ThreadPoolExecutor(
                        max_workers=n, thread_name_prefix=f"is-{group}"
                    )
                self._limited[t] = shared[group]
            else:
                self._limited[t] = ThreadPoolExecutor(
                    max_workers=n, thread_name_prefix=f"is-{t}"
                )
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()  # iş kayıtlarının diske yazılması (`_persist`)
        self._jobs: dict[str, Job] = {}
        self._cancel: dict[str, threading.Event] = {}
        self._closing = False
        self._spare_timer: threading.Timer | None = None
        self._spare_queued = False
        self._load()

    # --- kayıt ---

    def _load(self) -> None:
        for tmp in self.dir.glob("*.tmp"):
            tmp.unlink(missing_ok=True)
        files = sorted(self.dir.glob("*.json"), key=lambda p: p.stat().st_mtime)
        for f in files[:-KEEP_JOBS]:
            f.unlink(missing_ok=True)
        for f in files[-KEEP_JOBS:]:
            try:
                raw = json.loads(f.read_text(encoding="utf-8"))
                job = Job(**{k: v for k, v in raw.items() if k in _JOB_FIELDS})
            except (OSError, ValueError, TypeError) as e:
                log.warning("Bozuk iş kaydı atlandı: %s (%s)", f.name, e)
                continue
            if not job.done:  # önceki çalıştırmada yarım kalmış
                job.error = "Sunucu iş bitmeden kapandı."
                job.finished = job.finished or time.time()
                job.status = "hata"
                self._persist(job)
            self._jobs[job.id] = job

    def snapshot(self, job: Job) -> dict:
        """İşin kilit altında tutarlı anlık görüntüsünü (`to_dict`) döndürür."""
        with self._lock:
            return job.to_dict()

    def view(self, job: Job) -> dict:
        """İşin kilit altında tutarlı API görüntüsünü (`view`) döndürür."""
        with self._lock:
            return job.view()

    def _persist(self, job: Job) -> None:
        # Görüntü alma ve yazma aynı kilit altında: önce görüntü alıp geç yazan çağrı diskteki
        # yeni kaydın üstüne eskisini yazamaz. Kayıtlar küçük; tek kilit yeter.
        with self._write_lock:
            self._persist_locked(job)

    def _persist_locked(self, job: Job) -> None:
        path = self.dir / f"{job.id}.json"
        tmp = self.dir / f"{job.id}.{uuid.uuid4().hex[:8]}.tmp"
        data = self.snapshot(job)
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            for attempt in range(5):
                try:
                    tmp.replace(path)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.01)
        except OSError:  # kayıt yazılamadı (disk dolu?): iş yine de bellekte doğru durumda
            tmp.unlink(missing_ok=True)
            log.exception("İş kaydı yazılamadı: %s", job.id)

    def _update(self, job: Job, persist: bool = False, **changes) -> None:
        with self._lock:
            # `status` en sona yazılır: yarı güncellenmiş "bitti" + boş `outputs` görülmesin.
            status = changes.pop("status", None)
            for k, v in changes.items():
                setattr(job, k, v)
            if status is not None:
                job.status = status
            job.rev += 1
        if persist:
            self._persist(job)

    def cleanup(self, retention_hours: float) -> int:
        """Bitmiş ve saklama süresi dolmuş iş kayıtlarını (bellek + disk) siler."""
        limit = time.time() - retention_hours * 3600
        with self._lock:
            old = [j for j in self._jobs.values()
                   if j.done and (j.finished or j.created) < limit]
            done = sorted((j for j in self._jobs.values() if j.done), key=lambda j: j.created)
            old += done[:max(0, len(self._jobs) - KEEP_JOBS)]
            for j in old:
                self._jobs.pop(j.id, None)
        for j in old:
            (self.dir / f"{j.id}.json").unlink(missing_ok=True)
        return len({j.id for j in old})

    # --- dışa açık ---

    def submit(self, req) -> Job:
        if self._closing:
            raise TooliaError("Sunucu kapanıyor; iş başlatılamadı.")
        dumped = req.model_dump(mode="json")  # şifreler ve not metni `exclude` ile dışarıda
        held = file_ids_in(dumped)  # sıraya girdiği andan itibaren temizlikten korunur
        if access.is_device():
            for fid in held:  # başkasının dosyası: iş hiç başlamaz (404)
                self.store.get(fid)
        job = Job(id=uuid.uuid4().hex, type=req.type, status="bekliyor", created=time.time(),
                  request=dumped, owner=access.current(), _held=set(held))
        self.store.hold(held)
        with self._lock:
            waiting = sum(1 for j in self._jobs.values() if j.owner == job.owner and not j.done)
            if waiting < MAX_PENDING_JOBS:
                self._jobs[job.id] = job
                self._cancel[job.id] = threading.Event()
        if waiting >= MAX_PENDING_JOBS:
            self.store.release(held)
            raise TooliaError(f"Sırada çok fazla iş var (en fazla {MAX_PENDING_JOBS}). "
                              "Bazılarının bitmesini bekle ya da iptal et.")
        self._persist(job)
        pool = self._limited.get(req.type, self._pool)
        try:
            pool.submit(self._run, job, req, held)
        except RuntimeError:  # havuz kapandı (sunucu kapanıyor)
            with self._lock:
                job._held = set()
            self.store.release(held)
            self._update(job, True, status="hata", finished=time.time(),
                         error="Sunucu kapanıyor; iş başlatılamadı.", message="Hata")
        return job

    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
            owner = job.owner if job is not None else None
        if job is None or not access.can_see(owner):
            raise TooliaError("İş bulunamadı.")
        return job

    def list(self, limit: int = 50) -> list[Job]:
        with self._lock:
            snapshot = list(self._jobs.values())
        jobs = sorted((j for j in snapshot if access.can_see(j.owner)),
                      key=lambda j: j.created, reverse=True)
        return jobs[:limit]

    def cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        persist = False
        with self._lock:
            event = self._cancel.get(job_id)
            if not job.done and event is not None:
                event.set()
                if job.status == "bekliyor":
                    job.finished = time.time()
                    job.message = "İptal edildi"
                    job.status = "iptal"
                    job.rev += 1
                    persist = True
        if persist:
            self._persist(job)
        return job

    def wait(self, job_id: str, timeout: float = 120) -> Job:
        """Testler ve komut satırı için: iş bitene kadar bekler."""
        end = time.time() + timeout
        job = self.get(job_id)
        while time.time() < end:
            with self._lock:
                if job.done:
                    return job
            time.sleep(0.05)
        return job

    def shutdown(self) -> None:
        """Sunucu kapanıyor: bekleyenler iptal, çalışanların alt süreçleri (LibreOffice, OCR,
        tarayıcı) öldürülür; öksüz süreç kalmaz."""
        self._closing = True
        with self._lock:
            events = list(self._cancel.values())
        for event in events:
            event.set()
        printer = self._limited["md_to_pdf"]
        with self._lock:
            if self._spare_timer is not None:
                self._spare_timer.cancel()
        with contextlib.suppress(RuntimeError):
            printer.submit(browser.drop_spare)
        for pool in {self._pool, *self._limited.values()} - {printer}:
            pool.shutdown(wait=False, cancel_futures=True)
        # Yedek tarayıcıyı kendi iş parçacığı kapatmalı; bekleyen baskılar iptal bayrağını görüp
        # hemen biter.
        printer.shutdown(wait=False)
        killed = proc.kill_all()
        if killed:
            log.info("Kapanış: %d alt süreç durduruldu", killed)
        to_release: set[str] = set()
        to_persist: list[Job] = []
        with self._lock:
            for job in self._jobs.values():
                if job._held:
                    to_release.update(job._held)
                    job._held = set()
                if job.status == "bekliyor":
                    job.finished = time.time()
                    job.message = "İptal edildi"
                    job.status = "iptal"
                    job.rev += 1
                    to_persist.append(job)
        if to_release:
            self.store.release(to_release)
        for job in to_persist:
            self._persist(job)

    # --- yedek tarayıcı ---

    def warm_browser(self) -> None:
        """Markdown baskısının iş parçacığında boş bir tarayıcı hazırlar (`browser.prepare_spare`).
        Baskıdan sonra ve kullanıcı önizleme yaparken çağrılır; boşta kalırsa kapanır."""
        with self._lock:
            if self._closing or self._spare_queued:
                return
            self._spare_queued = True
        with contextlib.suppress(RuntimeError):  # havuz kapandı
            self._limited["md_to_pdf"].submit(self._prepare_spare)

    def _prepare_spare(self) -> None:
        with self._lock:
            self._spare_queued = False
            if self._closing:
                return
        try:
            if path := engines.detect_browser(self.settings).path:
                browser.prepare_spare(path)
        except Exception as e:  # yedek açılamadı: sıradaki baskı kendi tarayıcısını açar
            log.info("Yedek tarayıcı açılamadı: %s", e)
        with self._lock:
            if self._spare_timer is not None:
                self._spare_timer.cancel()
            if self._closing:
                return
            self._spare_timer = threading.Timer(SPARE_IDLE_S, self._close_spare)
            self._spare_timer.daemon = True
            self._spare_timer.start()

    def _close_spare(self) -> None:
        with contextlib.suppress(RuntimeError):
            self._limited["md_to_pdf"].submit(browser.drop_spare)

    # --- çalıştırma ---

    def _run(self, job: Job, req, held: set[str]) -> None:
        # İş parçacığı havuzu bağlamı taşımaz: iş, başlatanın kimliğiyle çalışır; böylece
        # yalnızca onun dosyalarını okur ve çıktılar ona yazılır.
        with access.acting_as(job.owner):
            self._run_as_owner(job, req, held)

    def _run_as_owner(self, job: Job, req, held: set[str]) -> None:
        with self._lock:
            event = self._cancel.get(job.id) or threading.Event()
        try:
            cancelled_early = False
            with self._lock:
                if job.status == "iptal" or event.is_set():
                    if not job.done:
                        job.finished = time.time()
                        job.message = "İptal edildi"
                        job.status = "iptal"
                        job.rev += 1
                    cancelled_early = True
                else:
                    job.started = time.time()
                    job.message = "Çalışıyor"
                    job.status = "calisiyor"
                    job.rev += 1
            self._persist(job)
            if cancelled_early:
                return

            def report(progress: float, message: str = "") -> None:
                if event.is_set():
                    raise JobCancelled()
                self._update(job, progress=max(0.0, min(progress, 1.0)),
                             message=message or job.message)

            with proc.cancel_scope(event.is_set):
                result = workers.run(self, req, report, job.id)
            self._update(job, True, status="bitti", progress=1.0, finished=time.time(),
                         outputs=[m.id for m in result.outputs], warnings=result.warnings,
                         message="Tamamlandı")
        except BaseException as e:
            self._fail(job, e, event)
            if not isinstance(e, Exception):
                raise
        finally:
            with self._lock:
                to_release = set(job._held)
                job._held = set()
                self._cancel.pop(job.id, None)
            if to_release:
                self.store.release(to_release)
            if job.type == "md_to_pdf":
                self.warm_browser()

    def _fail(self, job: Job, e: BaseException, event: threading.Event) -> None:
        now = time.time()
        if event.is_set() or isinstance(e, JobCancelled):
            # Tarayıcı/LibreOffice öldürülünce çağrı başka bir hatayla da dönebilir: bayrak
            # kalktıysa sonuç "iptal"dir.
            self._update(job, True, status="iptal", finished=now, message="İptal edildi")
        elif isinstance(e, (TooliaError, FileNotFoundError, ValueError)):
            code = e.code if isinstance(e, TooliaError) else None
            self._update(job, True, status="hata", finished=now, error=str(e), error_code=code,
                         message="Hata")
        elif is_disk_full(e):
            self._update(job, True, status="hata", finished=now, message="Hata",
                         error="Diskte yer kalmadı. Biraz yer aç ve yeniden dene.",
                         error_code="DISK_FULL")
        else:  # beklenmeyen: kullanıcıya kısa, loga ayrıntılı
            eid = error_id()
            log.error("[%s] İş %s (%s) beklenmedik hata", eid, job.id, job.type, exc_info=e)
            self._update(job, True, status="hata", finished=now,
                         error=unexpected_message(e, eid), message="Hata")
