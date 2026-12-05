"""Dosya uçları: yükle, listele, indir, sürüm geri al, sabitle, sil, ZIP."""

from __future__ import annotations

import io
import os
import tempfile
import zipfile
from pathlib import Path

import pymupdf
from fastapi import APIRouter, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from toolia.api.limits import space_problem
from toolia.api.security import SANDBOX_CSP
from toolia.core.images import MAX_RENDER_PIXELS
from toolia.core.info import inspect_pdf
from toolia.core.pdfio import base_name, open_pdf, safe_filename, strip_ext
from toolia.core.textio import decode_text
from toolia.errors import BrokenPdfError, EncryptedPdfError, TooliaError
from toolia.jobs.workers import with_display_name
from toolia.storage import FileInUseError

router = APIRouter(prefix="/api")

THUMB_MAX_HEIGHT = 2400  # küçük resmin en çok yüksekliği (piksel)
ZIP_MAX_FILES = 1000
ZIP_MAX_BYTES = 4 * 1024**3  # bir ZIP indirmesinin en çok toplam boyutu


def store(request: Request):
    return request.app.state.store


@router.post("/files")
def upload(request: Request, files: list[UploadFile]) -> list[dict]:
    out = []
    for f in files:
        out.append(store(request).add_stream(f.file, f.filename or "dosya").to_dict())
    return out


@router.get("/files")
def list_files(request: Request) -> list[dict]:
    return [m.to_dict() for m in store(request).list()]


@router.get("/files/{file_id}")
def get_file(request: Request, file_id: str) -> dict:
    """Meta veri. Arayüz açık dosyayı bununla düzenli aralıklarla yoklar: dosya kullanımda
    sayılır, otomatik temizlik silmez."""
    meta = store(request).get(file_id)
    store(request).touch(file_id)
    return meta.to_dict()


MAX_TEXT_BYTES = 5_000_000


@router.get("/files/{file_id}/text")
def text(request: Request, file_id: str) -> dict:
    """Not / metin dosyasının içeriği; kod çözümü sunucuda tek yerde (`core.textio`): UTF-8
    değilse Windows-1254 olarak okunur ve not düşülür."""
    s = store(request)
    meta = s.get(file_id)
    if meta.kind not in ("markdown", "text"):
        raise TooliaError(f"'{meta.name}' bir metin dosyası değil.")
    path = s.path(file_id)
    if path.stat().st_size > MAX_TEXT_BYTES:
        raise TooliaError(f"'{meta.name}' düzenlemek için çok büyük (en fazla 5 MB).")
    s.touch(file_id)
    body, note = decode_text(path.read_bytes(), meta.name)
    # Satır sonları \n: Windows dosyası \r\n içerir, arayüzdeki metin alanı \n kullanır.
    return {"text": body.replace("\r\n", "\n").replace("\r", "\n"), "note": note}


def _file_response(request: Request, file_id: str, version: int | None, disposition: str):
    s = store(request)
    meta = s.get(file_id)
    s.touch(file_id)
    path = s.path(file_id, version)
    headers = {"Cache-Control": "no-store"}
    media = "application/pdf" if meta.kind == "pdf" else None
    if meta.kind != "pdf":
        # Yüklenen HTML/SVG uygulamanın kökeninde betik çalıştıramasın: kum havuzu, ve resim
        # olmayan her şey sayfa olarak değil indirme olarak sunulur.
        headers["Content-Security-Policy"] = SANDBOX_CSP
        if meta.kind != "image":
            disposition = "attachment"
    return FileResponse(path, media_type=media, filename=meta.name,
                        content_disposition_type=disposition, headers=headers)


@router.get("/files/{file_id}/raw")
def raw(request: Request, file_id: str, v: int | None = None):
    return _file_response(request, file_id, v, "inline")


@router.get("/files/{file_id}/download")
def download(request: Request, file_id: str, v: int | None = None):
    return _file_response(request, file_id, v, "attachment")


class PasswordBody(BaseModel):
    password: str = Field(max_length=1000)


@router.post("/files/{file_id}/password")
def check_password(request: Request, file_id: str, body: PasswordBody) -> dict:
    """Şifreyi doğrular. Şifre sunucuda saklanmaz; arayüz bellekte tutar ve işlere ekler."""
    try:
        info = inspect_pdf(store(request).path(file_id), body.password)
    except TooliaError as e:
        raise with_display_name(e, store(request)) from e
    return {"ok": True, "page_count": info.page_count}


@router.get("/files/{file_id}/info")
def info(request: Request, file_id: str) -> dict:
    """PDF incelemesi (metin var mı, sayfa boyutları...). Arayüz "metin yok → OCR?" önerir."""
    s = store(request)
    meta = s.get(file_id)
    s.touch(file_id)
    if meta.kind != "pdf":
        raise TooliaError(f"'{meta.name}' bir PDF değil.")
    try:
        result = inspect_pdf(s.path(file_id)).to_dict()
    except TooliaError as e:
        raise with_display_name(e, s) from e
    result.pop("path", None)  # arayüz yol görmez
    return result


@router.post("/files/{file_id}/undo")
def undo(request: Request, file_id: str) -> dict:
    return store(request).undo(file_id).to_dict()


class PinBody(BaseModel):
    pinned: bool


@router.post("/files/{file_id}/pin")
def pin(request: Request, file_id: str, body: PinBody) -> dict:
    return store(request).set_pinned(file_id, body.pinned).to_dict()


class RenameBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)


@router.post("/files/{file_id}/rename")
def rename(request: Request, file_id: str, body: RenameBody) -> dict:
    return store(request).rename(file_id, body.name).to_dict()


@router.delete("/files/{file_id}")
def delete(request: Request, file_id: str) -> dict:
    try:
        store(request).delete(file_id)  # yoksa ya da başkasınınsa 404
    except FileInUseError as e:
        raise HTTPException(409, str(e)) from None
    return {"ok": True}


def _image_thumb(path: Path, name: str, w: int) -> Response:
    """Resim dosyasının küçültülmüş kopyası (JPEG). Tarayıcı aslını çözmez: küçük bir PNG
    20.000 × 20.000 piksele açılıp sekmeyi kilitleyebiliyordu. Piksel sınırı resim araçlarıyla
    aynı (`MAX_RENDER_PIXELS`); Pillow'un sıkıştırma bombası koruması da reddeder (K5)."""
    too_large = HTTPException(400, f"'{name}' küçük resim için çok büyük.")
    try:
        img = Image.open(path)
    except Image.DecompressionBombError as e:
        raise too_large from e
    except (UnidentifiedImageError, OSError) as e:
        raise HTTPException(400, f"'{name}' için küçük resim üretilemedi.") from e
    try:
        with img:
            if img.width * img.height > MAX_RENDER_PIXELS:
                raise too_large
            img.draft("RGB", (w, THUMB_MAX_HEIGHT))  # JPEG: küçültülerek çözülür
            img.thumbnail((w, THUMB_MAX_HEIGHT), Image.Resampling.LANCZOS)
            frame = ImageOps.exif_transpose(img)
            if frame.mode in ("RGBA", "LA", "PA") or (
                frame.mode == "P" and "transparency" in frame.info
            ):
                rgba = frame.convert("RGBA")
                out = Image.new("RGB", rgba.size, (255, 255, 255))
                out.paste(rgba, mask=rgba.getchannel("A"))
            else:
                out = frame.convert("RGB")
            buf = io.BytesIO()
            out.save(buf, "JPEG", quality=80)
    except Image.DecompressionBombError as e:
        raise too_large from e
    except (OSError, ValueError, SyntaxError) as e:  # bozuk ya da yarım resim verisi
        raise HTTPException(400, f"'{name}' için küçük resim üretilemedi.") from e
    return Response(content=buf.getvalue(), media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=3600"})


@router.get("/files/{file_id}/thumb/{page_num}")
def thumb(request: Request, file_id: str, page_num: int,
          w: int = Query(default=240), v: int | None = None,
          peek: bool = Query(default=False),
          x_pdf_password: str | None = Header(default=None, alias="x-pdf-password")):
    """Sayfa önizlemesi (küçük resim): hedef genişliğe göre orantılı JPEG üretir. PDF'te
    istenen sayfa, resimde (yalnız sayfa 0) küçültülmüş kopya.

    `peek=1`: dosya listesindeki rozetler içindir; dosya kullanımda sayılmaz (`touch` yok),
    yoksa yalnız listelemek dosyaları otomatik temizlikten sonsuza dek korurdu."""
    s = store(request)
    meta = s.get(file_id)  # dosya yoksa ya da başkasınınsa FileNotInStoreError (404)
    if meta.kind not in ("pdf", "image"):
        raise HTTPException(400, f"'{meta.name}' bir PDF ya da resim dosyası değil.")
    if not peek:
        s.touch(file_id)
    path = s.path(file_id, v)
    w = max(100, min(w, 600))

    if meta.kind == "image":
        if page_num != 0:
            raise HTTPException(
                404, f"Geçersiz sayfa numarası: {page_num} (resmin tek sayfası var).")
        return _image_thumb(path, meta.name, w)

    password = x_pdf_password or request.headers.get("x-pdf-password")

    doc = None
    try:
        doc = open_pdf(path, password)
        if page_num < 0 or page_num >= doc.page_count:
            raise HTTPException(
                404,
                f"Geçersiz sayfa numarası: {page_num} (toplam {doc.page_count} sayfa).",
            )
        page = doc[page_num]
        rect = page.rect
        # Yükseklik de sınırlı: 1 × 14.400 pt sayfa yalnız genişliğe göre ölçeklenince 600 ×
        # 8,6 milyon piksel (~15 GB) ayırıyordu (GUVENLIK_DENETIM_RAPORU.md, M-01).
        scale = min(w / max(rect.width, 1.0), THUMB_MAX_HEIGHT / max(rect.height, 1.0))
        mat = pymupdf.Matrix(scale, scale)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        data = pix.tobytes("jpeg", jpg_quality=80)
        return Response(content=data, media_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=3600"})
    except EncryptedPdfError as e:
        if e.wrong_password:
            raise HTTPException(403, f"'{meta.name}' için girilen şifre yanlış.") from e
        raise HTTPException(401, f"'{meta.name}' şifreli. Açmak için şifresini gir.") from e
    except BrokenPdfError as e:
        raise HTTPException(400, str(e)) from e
    finally:
        if doc is not None:
            doc.close()


@router.get("/zip")
def zip_files(request: Request, ids: str = Query(max_length=40_000),
              name: str = "dosyalar.zip"):
    """Birden çok çıktıyı tek ZIP'te indirir (aynı adlar numaralanır)."""
    s = store(request)
    # Tekilleştir ve sınırla: aynı 1 GB'lık dosya kimliği 1.200 kez verilince ZIP 1,2 TB'a
    # kadar diske yazılıyordu (GUVENLIK_DENETIM_RAPORU.md, M-01).
    file_ids = list(dict.fromkeys(i for i in ids.split(",") if i))
    if not file_ids:
        raise TooliaError("ZIP için dosya seçilmedi.")
    if len(file_ids) > ZIP_MAX_FILES:
        raise TooliaError(f"Bir ZIP'e en çok {ZIP_MAX_FILES} dosya konabilir.")
    total = sum(s.path(fid).stat().st_size for fid in file_ids)  # yoksa 404
    if total > ZIP_MAX_BYTES:
        raise TooliaError(f"Seçilen dosyalar ZIP için çok büyük ({total // 1024**2} MB; en çok "
                          f"{ZIP_MAX_BYTES // 1024**2} MB). Daha az dosya seç.")
    if problem := space_problem(total, request.app.state.settings.data_dir):
        raise TooliaError(problem)
    fd, tmp_name = tempfile.mkstemp(prefix="pa-zip-", suffix=".zip")
    os.close(fd)
    used: set[str] = set()
    try:
        with zipfile.ZipFile(tmp_name, "w", zipfile.ZIP_STORED) as zf:
            for fid in file_ids:
                meta = s.get(fid)
                arc, stem, ext, i = meta.name, Path(meta.name).stem, Path(meta.name).suffix, 2
                while arc.lower() in used:
                    arc, i = f"{stem} ({i}){ext}", i + 1
                used.add(arc.lower())
                zf.write(s.path(fid), arc)
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    zip_name = safe_filename(strip_ext(base_name(name), ".zip"), fallback="dosyalar") + ".zip"
    return FileResponse(tmp_name, media_type="application/zip", filename=zip_name,
                        background=BackgroundTask(Path(tmp_name).unlink, missing_ok=True))
