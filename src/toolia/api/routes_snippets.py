"""Markdown → PDF "Şablon ekle" menüsündeki kullanıcı şablonları (bkz. `toolia.snippets`).

Oturum çerezi her uçta zorunlu (SessionGuard). Telefon modunda eşleşmiş cihaz, dosyalar ve
imzalar gibi yalnız kendi şablonlarını görür: kendi klasöründe (`_cihazlar/<özet>`) çalışır, bu
bilgisayarın şablonlarını okuyamaz, silemez, değiştiremez; şablon klasörünün yolu ona
gösterilmez. Önceden tek klasör ortaktı (GUVENLIK_DENETIM_RAPORU.md, G-11).
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from toolia import access
from toolia.snippets import DIR_NAME, MAX_BODY_CHARS, SnippetStore

DEVICE_DIR = "_cihazlar"  # SnippetStore yalnız kökteki .md'leri listeler: bu klasör görünmez

router = APIRouter(prefix="/api/md/snippets")

# Asıl sınırlar `snippets` modülünde (Türkçe mesajla); bunlar yalnızca aşırı büyük isteği keser.
NAME_LIMIT = 500
BODY_LIMIT = MAX_BODY_CHARS * 4


class NewSnippet(BaseModel):
    name: str = Field(max_length=NAME_LIMIT)
    body: str = Field(max_length=BODY_LIMIT)


class SnippetChange(BaseModel):
    new_name: str | None = Field(default=None, max_length=NAME_LIMIT)
    body: str | None = Field(default=None, max_length=BODY_LIMIT)


def _store(request: Request) -> SnippetStore:
    root = request.app.state.settings.data_dir / DIR_NAME
    if owner := access.current():
        root = root / DEVICE_DIR / hashlib.sha256(owner.encode()).hexdigest()[:16]
    return SnippetStore(root)


def forget_devices(data_dir: Path) -> None:
    """Cihaz bağlantıları kesilince onların şablonları da silinir."""
    shutil.rmtree(data_dir / DIR_NAME / DEVICE_DIR, ignore_errors=True)


@router.get("")
def list_snippets(request: Request) -> dict:
    store = _store(request)
    folder = "" if access.is_device() else str(store.root)  # host yolu cihaza gösterilmez
    return {"folder": folder, "items": [s.to_dict() for s in store.list()]}


@router.post("")
def add_snippet(request: Request, body: NewSnippet) -> dict:
    return _store(request).add(body.name, body.body).to_dict()


@router.put("/{name}")
def update_snippet(request: Request, name: str, body: SnippetChange) -> dict:
    return _store(request).update(name, new_name=body.new_name, body=body.body).to_dict()


@router.delete("/{name}")
def delete_snippet(request: Request, name: str) -> dict:
    _store(request).delete(name)
    return {"ok": True}
