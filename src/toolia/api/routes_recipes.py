"""İş akışı reçeteleri API uçları: listele, özel reçete kaydet, özel reçete sil.

Okuma (`GET /api/recipes`) eşleşmiş telefonlara da açıktır ama telefon yalnız yerleşik
reçeteleri görür: özel reçeteler bu bilgisayarın kullanıcısınındır (adları, filigran
metinleri kişisel olabilir; G-11'deki şablon yalıtımıyla aynı ilke). Kaydetme ve silme
yalnızca bu bilgisayardan yapılabilir (GUVENLIK_KURALLARI.md, K7).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from toolia.api.routes_settings import is_local, require_local
from toolia.recipes import BUILTIN_RECIPES, RecipeCreate, RecipeNotFoundError, RecipeStore

router = APIRouter(prefix="/api/recipes")


def _store(request: Request) -> RecipeStore:
    return RecipeStore(request.app.state.settings.data_dir)


@router.get("")
def list_recipes(request: Request) -> dict:
    local = is_local(request)
    recipes = _store(request).list_all() if local else list(BUILTIN_RECIPES)
    return {"recipes": [r.to_dict() for r in recipes], "local": local}


@router.post("")
def create_recipe(request: Request, body: RecipeCreate) -> dict:
    require_local(request, "Reçete kaydetmek")
    recipe = _store(request).save(body.name, body.steps, description=body.description)
    return recipe.to_dict()


@router.delete("/{recipe_id}")
def delete_recipe(request: Request, recipe_id: str) -> dict:
    require_local(request, "Reçete silmek")
    try:
        _store(request).delete(recipe_id)
    except RecipeNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return {"ok": True}
