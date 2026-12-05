"""İş uçları: başlat, durum, canlı ilerleme (SSE), iptal."""

from __future__ import annotations

import asyncio
import json
from typing import Annotated

from fastapi import APIRouter, Body, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import TypeAdapter

from toolia import access
from toolia.api.security import COOKIE
from toolia.errors import TooliaError
from toolia.jobs import JobRequest
from toolia.jobs.manager import DONE_STATUSES
from toolia.lan import LOOPBACK_HOSTS
from toolia.storage import FileNotInStoreError

router = APIRouter(prefix="/api")
_adapter = TypeAdapter(JobRequest)


def _is_local(request: Request) -> bool:
    return (request.client.host if request.client else "") in LOOPBACK_HOSTS


def job_view(
    request: Request,
    job,
    files_cache: dict[str, dict] | None = None,
    snap: dict | None = None,
) -> dict:
    """İş + çıktı dosyalarının meta verisi (silinmiş çıktılar atlanır)."""
    data = request.app.state.jobs.view(job) if snap is None else snap
    files = []
    store = request.app.state.store
    for fid in data["outputs"]:
        if files_cache is not None and fid in files_cache:
            files.append(files_cache[fid])
            continue
        try:
            meta_dict = store.get(fid).to_dict()
            if files_cache is not None:
                files_cache[fid] = meta_dict
            files.append(meta_dict)
        except FileNotInStoreError:
            continue
    view = data | {"files": files}
    if access.is_device():  # iletilerde bilgisayarın yolları ve kullanıcı adı yok (K10)
        for key in ("error", "message"):
            value = view.get(key)
            if isinstance(value, str):
                view[key] = access.redact(value)
        view["warnings"] = [access.redact(w) for w in view.get("warnings") or []]
    return view


@router.post("/jobs")
def submit(request: Request, payload: Annotated[dict, Body()]) -> dict:
    req = _adapter.validate_python(payload)
    if req.type == "install_engine" and not _is_local(request):
        # Telefon modunda eşleşmiş bir cihaz bu bilgisayara program kurduramaz.
        raise TooliaError("Program kurulumu yalnızca bu bilgisayardan başlatılabilir.")
    if req.type == "tex_to_pdf" and not _is_local(request):
        # TeX bilgisayardaki dosyaları okuyabilir; eşleşmiş cihaz bunu kullanamaz.
        raise TooliaError("LaTeX derlemesi yalnızca bu bilgisayardan yapılabilir.")
    return job_view(request, request.app.state.jobs.submit(req))


@router.get("/jobs")
def list_jobs(request: Request, limit: int = Query(default=50, ge=1, le=500)) -> list[dict]:
    return [job_view(request, j) for j in request.app.state.jobs.list(limit)]


@router.get("/jobs/{job_id}")
def get_job(request: Request, job_id: str) -> dict:
    return job_view(request, request.app.state.jobs.get(job_id))


@router.post("/jobs/{job_id}/cancel")
def cancel(request: Request, job_id: str) -> dict:
    return job_view(request, request.app.state.jobs.cancel(job_id))


@router.get("/jobs/{job_id}/events")
async def events(request: Request, job_id: str):
    manager = request.app.state.jobs
    job = manager.get(job_id)
    sessions = request.app.state.sessions
    token, ip, owner = (request.cookies.get(COOKIE), request.client.host if request.client
                        else "", access.current())

    async def stream():
        last = -1
        files_cache: dict[str, dict] = {}
        while True:
            if await request.is_disconnected():
                return
            # Akış dakikalarca açık kalabilir: cihazın bağlantısı kesilince ya da oturumu
            # düşünce durur (GUVENLIK_DENETIM_RAPORU.md, M-03).
            if sessions.identify(token, ip) != (True, owner):
                return
            snap = manager.view(job)
            done = snap["status"] in DONE_STATUSES
            if snap["rev"] != last:
                last = snap["rev"]
                payload = job_view(request, job, files_cache, snap=snap)
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            if done:
                return
            await asyncio.sleep(0.25)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
