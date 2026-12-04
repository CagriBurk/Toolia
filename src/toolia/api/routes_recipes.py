"""İş akışı reçeteleri API uçları: listele, özel reçete kaydet, özel reçete sil.

Okuma (`GET /api/recipes`) eşleşmiş telefonlara da açıktır; kaydetme ve silme yalnızca
sunucunun çalıştığı bilgisayardan (loopback) yapılabilir.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from toolia import lan
from toolia.recipes import RecipeCreate, RecipeNotFoundError, RecipeStore

router = APIRouter(prefix="/api/recipes")


def _is_local(request: Request) -> bool:
    host = request.client.host if request.client else ""
    return host in lan.LOOPBACK_HOSTS


def _require_local(request: Request, action: str) -> None:
    if not _is_local(request):
        raise HTTPException(
            status_code=403,
            detail=f"{action} yalnızca uygulamanın çalıştığı bilgisayardan yapılabilir.",
        )


def _store(request: Request) -> RecipeStore:
    return RecipeStore(request.app.state.settings.data_dir)


@router.get("")
def list_recipes(request: Request) -> dict:
    return {
        "recipes": [r.to_dict() for r in _store(request).list_all()],
        "local": _is_local(request),
    }


@router.post("")
def create_recipe(request: Request, body: RecipeCreate) -> dict:
    _require_local(request, "Reçete kaydetmek")
    recipe = _store(request).save(body.name, body.steps, description=body.description)
    return recipe.to_dict()


@router.delete("/{recipe_id}")
def delete_recipe(request: Request, recipe_id: str) -> dict:
    _require_local(request, "Reçete silmek")
    try:
        _store(request).delete(recipe_id)
    except RecipeNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return {"ok": True}
