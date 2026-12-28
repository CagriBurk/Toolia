"""Markdown canlı önizleme. Önizleme kullanıcının kendi tarayıcısında çizilir (KaTeX dahil);
PDF baskısıyla aynı HTML ve CSS kullanılır, yalnızca kağıt görünümü eklenir."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
from collections import OrderedDict
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from toolia import access
from toolia.api.security import SANDBOX_CSP
from toolia.convert.markdown.document import (
    MERMAID_SCRIPT_NAME,
    MdOptions,
    build_html,
    has_mermaid,
    mermaid_script_path,
    preview_csp,
    resolve_options,
)
from toolia.convert.markdown.parser import parse_markdown
from toolia.jobs.models import FileId, MdOptionsModel

router = APIRouter(prefix="/api/md")
MAX_ASSETS = 2000  # sahip başına
MAX_DEVICES = 16  # tablosu tutulan en çok cihaz (en son kullananlar)


class PreviewAssets:
    """Önizlemedeki yerel resimler için tahmin edilemez belirteç → dosya yolu eşlemesi.

    Böylece istemci hiçbir zaman dosya yolu göndermez/görmez (yol geçişi saldırısı olmaz).
    Tablo sahip başınadır (`toolia.access`): eşleşmiş cihaz bu bilgisayarın belirtecini
    çözemez, kendi isteğiyle onun tablosunu boşaltamaz. Anahtar oturum belirteci değil,
    yalnız buna ait rastgele bir anahtardır (GUVENLIK_DENETIM_RAPORU.md, M-03).
    """

    def __init__(self) -> None:
        self._secret = secrets.token_bytes(32)
        self._lock = threading.Lock()
        self._maps: OrderedDict[str | None, OrderedDict[str, Path]] = OrderedDict()

    def url_for(self, path: Path) -> str:
        owner = access.current()
        token = hmac.new(self._secret, f"{owner or ''}\0{path}".encode(),
                         hashlib.sha256).hexdigest()[:40]
        with self._lock:
            table = self._maps.setdefault(owner, OrderedDict())
            self._maps.move_to_end(owner)
            table[token] = path
            table.move_to_end(token)
            while len(table) > MAX_ASSETS:
                table.popitem(last=False)
            # Bağlantısı kesilmiş cihazların tabloları birikmesin (bu bilgisayarınki kalır).
            for o in [o for o in self._maps if o is not None][:-MAX_DEVICES]:
                del self._maps[o]
        return f"/api/md/asset/{token}"

    def get(self, token: str) -> Path | None:
        with self._lock:
            table = self._maps.get(access.current())
            return table.get(token) if table else None


class PreviewBody(BaseModel):
    text: str = Field(max_length=5_000_000)
    attachments: list[FileId] = Field(default_factory=list, max_length=2000)
    options: MdOptionsModel = Field(default_factory=MdOptionsModel)


@router.post("/preview")
def preview(request: Request, body: PreviewBody) -> dict:
    state = request.app.state
    attachments = {}
    for fid in body.attachments:
        meta = state.store.get(fid)
        attachments[meta.name] = state.store.path(fid)
    # Kasa bu bilgisayarın: telefon modunda eşleşmiş cihaz ondan resim çekemez (adım 5).
    vault = None if access.is_device() else state.settings.vault_path
    # Not bir klasörde değil: göreli resimler yalnızca eklerden ve (varsa) kasadan çözülür.
    empty = state.settings.data_dir / "bos"
    parsed = parse_markdown(body.text, base_dir=vault or empty, vault=vault,
                            url_for=state.preview_assets.url_for, attachments=attachments,
                            confine=True)
    if not access.is_device():
        state.jobs.warm_browser()  # yazan kullanıcı birazdan basacak: ilk baskı da beklemesin
    warnings = list(parsed.warnings)
    defaults = MdOptions(theme=state.settings.default_theme, paper=state.settings.default_paper)
    opts = resolve_options(MdOptions(**body.options.model_dump()), parsed.front_matter, warnings,
                           defaults)
    origin = str(request.base_url).rstrip("/")
    nonce = secrets.token_urlsafe(16)
    # Mermaid çizicisi satır içi verilemez: srcdoc çerçevesi uygulamanın CSP'sini de devralır,
    # o yalnız KaTeX başlatıcısının özetine izin verir. Sabit uçtan yüklenir; diyagram yoksa
    # CSP'ye de girmez (diyagram eklenince kabuk değişir, çerçeve baştan yüklenir).
    mermaid_dir = f"{origin}/api/md/mermaid"
    mermaid_url = (f"{mermaid_dir}/{MERMAID_SCRIPT_NAME}"
                   if has_mermaid(parsed.body_html) and mermaid_script_path() else "")
    csp = preview_csp(nonce, f"{origin}/api/md/katex/", f"{origin}/api/md/asset/", mermaid_url)
    html = build_html(parsed, opts, katex_dir=f"{origin}/api/md/katex", preview=True,
                      csp=csp, nonce=nonce, mermaid_dir=mermaid_dir)
    return {"html": html, "warnings": warnings, "title": parsed.title,
            "options": {"theme": opts.theme, "paper": opts.paper, "toc": opts.toc,
                        "cover": opts.cover, "landscape": opts.landscape}}


@router.get("/mermaid/mermaid-offline.js")  # = MERMAID_SCRIPT_NAME (K7 denetimi sabit yol okur)
def mermaid_script() -> FileResponse:
    """Önizleme çerçevesinin Mermaid çizicisi. Tek, sabit dosya: istekteki hiçbir değer dosya
    yoluna dönüşmez (K1). Gizli bir şey içermez; yine de oturumlu (telefon da kullanır)."""
    path = mermaid_script_path()
    if path is None:
        raise HTTPException(404, "Mermaid çizicisi bulunamadı.")
    return FileResponse(path, media_type="text/javascript; charset=utf-8",
                        headers={"Cache-Control": "no-cache",
                                 "X-Content-Type-Options": "nosniff"})


@router.get("/asset/{token}")
def asset(request: Request, token: str):
    path = request.app.state.preview_assets.get(token)
    if path is None or not path.is_file():
        raise HTTPException(404, "Önizleme resmi bulunamadı.")
    return FileResponse(path, headers={"Cache-Control": "no-store",
                                       "Content-Security-Policy": SANDBOX_CSP})
