"""İş kuyruğu eşzamanlılık, SSE son olay garantisi, shutdown kaydı ve LibreOffice ortak havuzu."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from toolia import engines
from toolia.api import app as app_module
from toolia.api import routes_jobs
from toolia.api.security import COOKIE
from toolia.jobs import workers
from toolia.jobs.manager import LIMITS, Job, JobManager
from toolia.jobs.models import ConvertRequest, OcrRequest, OfficeToPdfRequest
from toolia.settings import Settings
from toolia.storage import FileStore


@pytest.fixture
def manager(settings: Settings):
    store = FileStore(settings.files_dir)
    m = JobManager(store, settings)
    try:
        yield m
    finally:
        m.shutdown()


def _fake_pdf(store: FileStore, tmp_path: Path, name: str = "a.pdf") -> str:
    p = tmp_path / name
    p.write_bytes(b"%PDF-1.4\n%%EOF\n")
    return store.add_file(p, name, source="upload").id


# --- 1. eşzamanlı list() ve sözlük güvenliği ----------------------------------------------------


def test_concurrent_list_does_not_raise_during_mutations(manager: JobManager):
    errors: list[BaseException] = []
    stop = threading.Event()

    def writer():
        try:
            for i in range(150):
                j = Job(
                    id=f"{i:032x}",
                    type="merge",
                    status="bitti",
                    created=float(i),
                    request={},
                    finished=float(i),
                )
                with manager._lock:
                    manager._jobs[j.id] = j
                if i % 10 == 0:
                    manager.cleanup(0)
        except BaseException as e:  # pragma: no cover - hata olmamalı
            errors.append(e)
        finally:
            stop.set()

    def reader():
        try:
            while not stop.is_set():
                manager.list(50)
        except BaseException as e:  # pragma: no cover - hata olmamalı
            errors.append(e)

    readers = [threading.Thread(target=reader) for _ in range(4)]
    wt = threading.Thread(target=writer)
    for t in (*readers, wt):
        t.start()
    for t in (*readers, wt):
        t.join(timeout=15)
    assert not errors


# --- 2. eşzamanlı _persist() ve .tmp temizliği --------------------------------------------------


def test_concurrent_persist_uses_unique_tmp_and_no_leftovers(manager: JobManager):
    job = Job(id="1" * 32, type="merge", status="calisiyor", created=time.time(), request={})
    with manager._lock:
        manager._jobs[job.id] = job

    errors: list[BaseException] = []
    barrier = threading.Barrier(8)

    def worker(idx: int):
        try:
            barrier.wait(timeout=5)
            for step in range(10):
                manager._update(job, True, progress=(idx * 10 + step) / 80.0, message=f"m{step}")
        except BaseException as e:  # pragma: no cover - hata olmamalı
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert not errors
    assert list(manager.dir.glob("*.tmp")) == []
    saved = json.loads((manager.dir / f"{job.id}.json").read_text(encoding="utf-8"))
    assert saved["id"] == job.id and saved["rev"] >= 1


def test_persist_cleans_tmp_on_replace_error(manager: JobManager, monkeypatch: pytest.MonkeyPatch):
    job = Job(id="2" * 32, type="merge", status="bitti", created=time.time(), request={})
    real_replace = Path.replace

    def fail_replace(self: Path, target):
        if self.suffix == ".tmp":
            raise OSError(28, "No space left on device")
        return real_replace(self, target)

    monkeypatch.setattr(Path, "replace", fail_replace)
    manager._persist(job)
    assert list(manager.dir.glob("*.tmp")) == []


def test_persist_older_snapshot_never_overwrites_newer(
    manager: JobManager, monkeypatch: pytest.MonkeyPatch
):
    """Anlık görüntü kilit altında, yazma dışında alınıyordu: önce görüntü alan ama geç yazan
    çağrı, diskteki yeni kaydın üstüne eskisini yazabiliyordu (iş diskte 'calisiyor' kalır)."""
    from toolia.jobs import manager as manager_mod

    job = Job(id="7" * 32, type="merge", status="calisiyor", created=time.time(), request={})
    with manager._lock:
        manager._jobs[job.id] = job
    first_in = threading.Event()
    go = threading.Event()
    calls = 0

    def slow_dumps(data, **kw):
        nonlocal calls
        calls += 1
        if calls == 1:  # ilk yazar görüntüyü aldı, yazmadan önce bekliyor
            first_in.set()
            go.wait(5)
        return json.dumps(data, **kw)

    monkeypatch.setattr(manager_mod, "json", SimpleNamespace(dumps=slow_dumps, loads=json.loads))
    a = threading.Thread(target=manager._persist, args=(job,))
    a.start()
    assert first_in.wait(5)
    manager._update(job, status="bitti")  # yeni durum (rev artar)
    b = threading.Thread(target=manager._persist, args=(job,))
    b.start()
    b.join(0.3)  # düzeltmeden önce B burada bitip yeni kaydı yazıyordu
    go.set()
    a.join(5)
    b.join(5)
    saved = json.loads((manager.dir / f"{job.id}.json").read_text(encoding="utf-8"))
    assert saved["status"] == "bitti" and saved["rev"] == job.rev


# --- 3. _update() status sırası ve kilitli snapshot --------------------------------------------


def test_update_writes_status_last_and_snapshot_never_sees_partial_done(manager: JobManager):
    job = Job(id="3" * 32, type="merge", status="calisiyor", created=time.time(), request={})
    with manager._lock:
        manager._jobs[job.id] = job

    order: list[str] = []
    real_setattr = Job.__setattr__

    def tracked_setattr(self, name, value):
        if self is job and name in ("status", "outputs", "finished", "progress"):
            order.append(name)
        real_setattr(self, name, value)

    try:
        Job.__setattr__ = tracked_setattr  # type: ignore[method-assign]
        manager._update(
            job,
            False,
            status="bitti",
            outputs=["a" * 32],
            progress=1.0,
            finished=time.time(),
        )
    finally:
        Job.__setattr__ = real_setattr  # type: ignore[method-assign]

    assert order[-1] == "status"
    snap = manager.snapshot(job)
    view = manager.view(job)
    assert snap["status"] == "bitti" and snap["outputs"] == ["a" * 32]
    assert view["status"] == "bitti" and view["outputs"] == ["a" * 32]
    assert "owner" not in view


# --- 4. SSE son olay garantisi -----------------------------------------------------------------


def test_sse_emits_final_done_event_when_job_finishes_mid_iteration(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
):
    """rev=1 ('calisiyor') gönderilirken iş 'bitti'ye geçse bile SSE son olayı göndermeden
    kapanmamalı."""
    monkeypatch.setattr(engines, "detect_all", lambda _s: [])
    app = app_module.create_app(settings, start_background=False)
    with TestClient(app) as client:
        assert client.get("/api/session").status_code == 200
        manager: JobManager = app.state.jobs
        job = Job(
            id="4" * 32,
            type="merge",
            status="calisiyor",
            created=time.time(),
            request={"type": "merge"},
            rev=1,
        )
        with manager._lock:
            manager._jobs[job.id] = job

        real_job_view = routes_jobs.job_view
        triggered = False

        def finish_during_first_view(request, j, files_cache=None, snap=None):
            nonlocal triggered
            res = real_job_view(request, j, files_cache, snap=snap)
            if not triggered:
                triggered = True
                # İlk olay istemciye yazılırken iş hemen bitiyor: eski kod burada `job.done`
                # görüp rev=2'yi göndermeden çıkıyordu.
                manager._update(
                    job,
                    False,
                    status="bitti",
                    progress=1.0,
                    finished=time.time(),
                    outputs=[],
                    message="Tamamlandı",
                )
            return res

        monkeypatch.setattr(routes_jobs, "job_view", finish_during_first_view)

        async def collect_events() -> list[dict]:
            async def not_disconnected() -> bool:
                return False

            # Akış her turda oturumu yeniden denetler (M-03): bu bilgisayarın oturumu verilir.
            fake_req = SimpleNamespace(app=app, is_disconnected=not_disconnected,
                                       cookies={COOKIE: app.state.sessions.local},
                                       client=SimpleNamespace(host="127.0.0.1"))
            resp = await routes_jobs.events(fake_req, job.id)  # type: ignore[arg-type]
            chunks: list[dict] = []
            async for chunk in resp.body_iterator:
                text = chunk.decode("utf-8") if isinstance(chunk, bytes) else chunk
                for line in text.splitlines():
                    if line.startswith("data: "):
                        chunks.append(json.loads(line[6:]))
            return chunks

        received = asyncio.run(collect_events())
        assert [e["status"] for e in received] == ["calisiyor", "bitti"]
        assert received[-1]["rev"] == 2


# --- 5. shutdown() ve _run_as_owner() erken iptal disk kaydı -----------------------------------


def test_shutdown_persists_pending_cancelled_jobs(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    store = FileStore(settings.files_dir)
    fid = _fake_pdf(store, tmp_path)
    started = threading.Event()
    release = threading.Event()

    def slow_ocr(store_, settings_, req, report, tmp, job_id):
        started.set()
        release.wait(10)
        return workers.WorkResult([])

    monkeypatch.setattr(workers, "ocr", slow_ocr)
    m = JobManager(store, settings)
    try:
        j1 = m.submit(OcrRequest(type="ocr", file=fid))
        assert started.wait(5)
        j2 = m.submit(OcrRequest(type="ocr", file=fid))
        assert m.snapshot(j2)["status"] == "bekliyor"
        m.shutdown()
        assert m.snapshot(j2)["status"] == "iptal"
        disk = json.loads((m.dir / f"{j2.id}.json").read_text(encoding="utf-8"))
        assert disk["status"] == "iptal" and disk["finished"] is not None
        assert j1.id != j2.id
    finally:
        release.set()


def test_run_as_owner_early_cancel_persists_to_disk(manager: JobManager):
    job = Job(id="5" * 32, type="merge", status="bekliyor", created=time.time(), request={})
    ev = threading.Event()
    ev.set()
    with manager._lock:
        manager._jobs[job.id] = job
        manager._cancel[job.id] = ev
    manager._persist(job)

    manager._run_as_owner(job, SimpleNamespace(type="merge"), set())

    assert manager.snapshot(job)["status"] == "iptal"
    disk = json.loads((manager.dir / f"{job.id}.json").read_text(encoding="utf-8"))
    assert disk["status"] == "iptal" and disk["finished"] is not None


# --- 6. office_to_pdf + convert ortak tek LibreOffice havuzu ve LIMITS -------------------------


def test_libreoffice_shared_pool_and_limits(
    manager: JobManager, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    assert LIMITS["office_to_pdf"] == 1
    assert LIMITS["convert"] == 1
    assert LIMITS["pdf_to_word"] == 1
    assert LIMITS["pdf_to_excel"] == 1
    assert LIMITS["pdf_to_images"] == 1
    assert manager._limited["office_to_pdf"] is manager._limited["convert"]

    doc_path = tmp_path / "ornek.docx"
    doc_path.write_bytes(b"PK\x03\x04")
    fid = manager.store.add_file(doc_path, "ornek.docx", source="upload").id

    active = 0
    max_active = 0
    lock = threading.Lock()
    first_entered = threading.Event()
    release_first = threading.Event()
    order: list[str] = []

    def fake_office(store_, settings_, req, report, tmp, job_id):
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
            order.append("office_start")
        first_entered.set()
        release_first.wait(5)
        with lock:
            order.append("office_end")
            active -= 1
        return workers.WorkResult([])

    def fake_convert(store_, settings_, req, report, tmp, job_id):
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
            order.append("convert_start")
        time.sleep(0.05)
        with lock:
            order.append("convert_end")
            active -= 1
        return workers.WorkResult([])

    monkeypatch.setattr(workers, "office_to_pdf", fake_office)
    monkeypatch.setattr(workers, "convert", fake_convert)

    j_office = manager.submit(OfficeToPdfRequest(type="office_to_pdf", files=[fid]))
    assert first_entered.wait(5)
    j_convert = manager.submit(ConvertRequest(type="convert", files=[fid], target=".odt"))
    time.sleep(0.15)  # convert, office_to_pdf bitmeden başlamamalı
    assert order == ["office_start"]
    release_first.set()

    assert manager.wait(j_office.id, timeout=10).status == "bitti"
    assert manager.wait(j_convert.id, timeout=10).status == "bitti"
    assert max_active == 1
    assert order == ["office_start", "office_end", "convert_start", "convert_end"]


# --- 7. reçete (pipeline) OCR ile aynı tek havuzda -----------------------------------------------


def test_pipeline_shares_single_ocr_pool(
    manager: JobManager, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Reçetenin OCR adımı kendi havuzunda çalışıyordu: OCR işiyle aynı anda iki Tesseract
    (bellek/işlemci) açılabiliyordu; tek OCR sınırı aşılıyordu."""
    from toolia.jobs.models import PipelineRequest

    assert manager._limited["pipeline"] is manager._limited["ocr"]
    fid = _fake_pdf(manager.store, tmp_path)
    active = max_active = 0
    lock = threading.Lock()
    first_in = threading.Event()
    release = threading.Event()

    def fake(name):
        def run(store_, settings_, req, report, tmp, job_id):
            nonlocal active, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
            first_in.set()
            release.wait(5)
            with lock:
                active -= 1
            return workers.WorkResult([])
        return run

    monkeypatch.setattr(workers, "ocr", fake("ocr"))
    monkeypatch.setattr(workers, "pipeline", fake("pipeline"))
    j_ocr = manager.submit(OcrRequest(type="ocr", file=fid))
    assert first_in.wait(5)
    j_pipe = manager.submit(PipelineRequest(type="pipeline", file=fid,
                                            steps=[{"type": "ocr"}]))
    time.sleep(0.15)
    release.set()
    assert manager.wait(j_ocr.id, timeout=10).status == "bitti"
    assert manager.wait(j_pipe.id, timeout=10).status == "bitti"
    assert max_active == 1
