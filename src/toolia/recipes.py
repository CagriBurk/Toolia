"""İş akışı reçeteleri (PDF → PDF adım zincirleri): yerleşik ve kullanıcı reçeteleri.

Düzen: veri klasöründe tek dosya (`recipes.json`). Atomik yazma (`.tmp` + `replace`) ve kilitli
erişim kullanılır. Şifre alanları adım ve reçete şemalarında reddedilir, diske asla yazılmaz.
"""

from __future__ import annotations

import json
import logging
import shutil
import threading
import time
import unicodedata
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter, ValidationError, field_validator

from toolia.core.content import Position
from toolia.core.paper import PAPERS
from toolia.errors import TooliaError, disk_full_error, is_disk_full

log = logging.getLogger("toolia.recipes")

FILENAME = "recipes.json"
SCHEMA_VERSION = 1
MAX_CUSTOM_RECIPES = 50
MIN_STEPS = 1
MAX_STEPS = 8
MAX_NAME_LEN = 80
MAX_DESC_LEN = 240
MAX_FILE_BYTES = 1_000_000

_LOCK = threading.Lock()
_FORBIDDEN_KEYS = frozenset({"password", "passwords", "user_password", "owner_password"})


class RecipeNotFoundError(TooliaError):
    def __init__(self, recipe_id: str) -> None:
        super().__init__(f"Reçete bulunamadı: {recipe_id}")


# --- adım şemaları (PDF → PDF zinciri) ----------------------------------------------------------


class _StepBase(BaseModel):
    model_config = {"extra": "forbid"}


class OcrStep(_StepBase):
    type: Literal["ocr"] = "ocr"
    lang: Literal["tur+eng", "tur", "eng"] = "tur+eng"


class CompressStep(_StepBase):
    type: Literal["compress"] = "compress"
    level: Literal["kayipsiz", "dengeli", "guclu"] = "dengeli"


class CleanMetadataStep(_StepBase):
    type: Literal["clean_metadata"] = "clean_metadata"


class RepairStep(_StepBase):
    type: Literal["repair"] = "repair"


class WatermarkStep(_StepBase):
    type: Literal["watermark"] = "watermark"
    text: str = Field(min_length=1, max_length=200)
    opacity: float = Field(default=0.2, ge=0.05, le=1.0)
    angle: float = Field(default=45.0, ge=-180.0, le=180.0)

    @field_validator("text")
    @classmethod
    def _clean_text(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Filigran metni boş olamaz.")
        return cleaned


class PageNumbersStep(_StepBase):
    type: Literal["page_numbers"] = "page_numbers"
    position: Position = "bottom-center"
    start: int = Field(default=1, ge=0, le=1_000_000)
    skip_first: bool = False


class NupStep(_StepBase):
    type: Literal["nup"] = "nup"
    per_sheet: Literal[1, 2, 4, 6, 9, 16] = 2
    notes_side: bool = False
    paper: Literal[*PAPERS] = "A4"  # type: ignore[valid-type]


class BookletStep(_StepBase):
    type: Literal["booklet"] = "booklet"
    paper: Literal[*PAPERS] = "A4"  # type: ignore[valid-type]
    binding: Literal["sol", "sag"] = "sol"


PipelineStep = Annotated[
    OcrStep
    | CompressStep
    | CleanMetadataStep
    | RepairStep
    | WatermarkStep
    | PageNumbersStep
    | NupStep
    | BookletStep,
    Field(discriminator="type"),
]

_STEPS_ADAPTER = TypeAdapter(list[PipelineStep])


# --- reçete modelleri ---------------------------------------------------------------------------


class Recipe(BaseModel):
    model_config = {"extra": "forbid"}

    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*$")
    name: str = Field(min_length=1, max_length=MAX_NAME_LEN)
    description: str = Field(default="", max_length=MAX_DESC_LEN)
    steps: list[PipelineStep] = Field(min_length=MIN_STEPS, max_length=MAX_STEPS)
    builtin: bool = False

    def to_dict(self) -> dict:
        return self.model_dump(mode="json")


class RecipeCreate(BaseModel):
    model_config = {"extra": "forbid"}

    name: str = Field(min_length=1, max_length=MAX_NAME_LEN)
    description: str = Field(default="", max_length=MAX_DESC_LEN)
    steps: list[PipelineStep] = Field(min_length=MIN_STEPS, max_length=MAX_STEPS)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        return clean_recipe_name(value)

    @field_validator("description")
    @classmethod
    def _clean_description(cls, value: str) -> str:
        return clean_description(value)


def clean_recipe_name(name: str) -> str:
    cleaned = unicodedata.normalize("NFC", " ".join(name.split()))
    if not cleaned:
        raise ValueError("Reçete adı boş olamaz.")
    if len(cleaned) > MAX_NAME_LEN:
        raise ValueError(f"Reçete adı en fazla {MAX_NAME_LEN} karakter olabilir.")
    if any(ord(c) < 32 or ord(c) == 127 for c in cleaned):
        raise ValueError("Reçete adında denetim karakterleri kullanılamaz.")
    return cleaned


def clean_description(description: str) -> str:
    cleaned = unicodedata.normalize("NFC", " ".join(description.split()))
    if len(cleaned) > MAX_DESC_LEN:
        raise ValueError(f"Açıklama en fazla {MAX_DESC_LEN} karakter olabilir.")
    if any(ord(c) < 32 or ord(c) == 127 for c in cleaned):
        raise ValueError("Açıklamada denetim karakterleri kullanılamaz.")
    return cleaned


def _reject_password_keys(value: object) -> None:
    """Şifre anahtarları hiçbir biçimde reçete verisine giremez."""
    stack = [value]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            for key, item in cur.items():
                if str(key).casefold() in _FORBIDDEN_KEYS:
                    raise TooliaError("Şifre alanları reçeteye kaydedilemez.")
                stack.append(item)
        elif isinstance(cur, list):
            stack.extend(cur)


# --- 4 yerleşik (salt okunur) reçete ------------------------------------------------------------

BUILTIN_RECIPES: tuple[Recipe, ...] = (
    Recipe(
        id="taranmis-ders-notu",
        name="Taranmış ders notu",
        description="Taranmış PDF'e OCR uygular, ardından dengeli sıkıştırır.",
        steps=[OcrStep(lang="tur+eng"), CompressStep(level="dengeli")],
        builtin=True,
    ),
    Recipe(
        id="paylasima-hazirla",
        name="Paylaşıma hazırla",
        description="Meta verileri temizler ve paylaşım için dengeli sıkıştırır.",
        steps=[CleanMetadataStep(), CompressStep(level="dengeli")],
        builtin=True,
    ),
    Recipe(
        id="arsiv-belgesi",
        name="Arşiv belgesi",
        description="Sayfa numarası ekler, meta verileri temizler ve dengeli sıkıştırır.",
        steps=[
            PageNumbersStep(position="bottom-center", start=1, skip_first=False),
            CleanMetadataStep(),
            CompressStep(level="dengeli"),
        ],
        builtin=True,
    ),
    Recipe(
        id="sunum-slayt-paketi",
        name="Ders slaytı paketi",
        description=(
            "Yaprak başına 2 slayt + not çizgileri yerleştirir, ardından dengeli sıkıştırır."
        ),
        steps=[
            NupStep(per_sheet=2, notes_side=True, paper="A4"),
            CompressStep(level="dengeli"),
        ],
        builtin=True,
    ),
)

BUILTIN_IDS: frozenset[str] = frozenset(r.id for r in BUILTIN_RECIPES)


# --- depo ---------------------------------------------------------------------------------------


class RecipeStore:
    """Özel reçeteleri `data_dir / "recipes.json"` içinde atomik ve kilitli olarak saklar."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / FILENAME

    def _read_custom_unlocked(self, *, for_write: bool = False) -> list[Recipe]:
        """Özel reçeteler. Listelemede okunamayan dosya/kayıt atlanır. Yazmadan önce
        (`for_write`) okunamayan dosya yazmayı durdurur; atlanan kayıt varsa özgün dosya
        `recipes.json.bozuk-…` olarak saklanır: tek bir okuma hatası bütün özel reçeteleri
        sessizce silmesin (GUVENLIK_KURALLARI.md, K4)."""
        try:
            if not self.path.is_file():
                return []
            if self.path.stat().st_size > MAX_FILE_BYTES:
                log.warning("Reçete dosyası çok büyük, atlandı: %s", self.path.name)
                self._keep_broken(for_write)
                return []
            text = self.path.read_text(encoding="utf-8")
        except OSError as e:
            if for_write:
                raise TooliaError("Reçete dosyası şu an okunamıyor (başka bir program "
                                  "kullanıyor olabilir); biraz sonra yeniden dene.") from e
            log.warning("Reçete dosyası okunamadı, yerleşik reçeteler kullanılacak: %s",
                        e.strerror or type(e).__name__)
            return []
        try:
            raw = json.loads(text)
        except ValueError as e:
            log.warning("Reçete dosyası bozuk, özel reçeteler atlandı: %s", e)
            self._keep_broken(for_write)
            return []

        items = raw.get("recipes") if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            log.warning("Reçete dosyası geçersiz biçimde; özel reçeteler atlandı.")
            self._keep_broken(for_write)
            return []

        out: list[Recipe] = []
        seen: set[str] = set(BUILTIN_IDS)
        dropped = False
        for entry in items:
            if len(out) >= MAX_CUSTOM_RECIPES:
                dropped = True
                break
            if not isinstance(entry, dict):
                dropped = True
                continue
            try:
                _reject_password_keys(entry)
                cleaned = {**entry, "builtin": False}
                recipe = Recipe.model_validate(cleaned)
            except (ValidationError, TooliaError) as e:
                log.warning("Geçersiz reçete kaydı atlandı: %s", e)
                dropped = True
                continue
            if recipe.id in seen:
                dropped = True
                continue
            seen.add(recipe.id)
            out.append(recipe)
        if dropped:
            self._keep_broken(for_write)
        return out

    def _keep_broken(self, for_write: bool) -> None:
        """Yazmadan önce, okunamayan içeriği yedekler (üzerine yazılıp kaybolmasın)."""
        if not for_write:
            return
        backup = self.path.with_name(f"{FILENAME}.bozuk-{time.strftime('%Y%m%d-%H%M%S')}")
        try:
            shutil.copyfile(self.path, backup)
        except OSError as e:
            raise TooliaError("Reçete dosyası okunamadı ve yedeklenemedi; özel reçeteler "
                              "kaybolmasın diye kaydedilmedi.") from e
        log.warning("Okunamayan reçete kayıtları %s dosyasına yedeklendi.", backup.name)

    def _write_custom_unlocked(self, recipes: list[Recipe]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema": SCHEMA_VERSION,
            "recipes": [r.model_dump(mode="json") for r in recipes],
        }
        tmp = self.data_dir / f".recipes.{uuid.uuid4().hex[:8]}.tmp"
        try:
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            for attempt in range(5):
                try:
                    tmp.replace(self.path)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.01)
        except OSError as e:
            tmp.unlink(missing_ok=True)
            if is_disk_full(e):
                raise disk_full_error() from e
            raise

    def list_custom(self) -> list[Recipe]:
        with _LOCK:
            return self._read_custom_unlocked()

    def list_all(self) -> list[Recipe]:
        return [*BUILTIN_RECIPES, *self.list_custom()]

    def save(
        self,
        name: str,
        steps: Sequence[PipelineStep | dict],
        description: str = "",
    ) -> Recipe:
        _reject_password_keys(steps)
        try:
            cleaned_name = clean_recipe_name(name)
            cleaned_desc = clean_description(description)
            validated_steps = _STEPS_ADAPTER.validate_python(steps)
        except (ValueError, ValidationError) as e:
            raise TooliaError(str(e)) from e

        if not (MIN_STEPS <= len(validated_steps) <= MAX_STEPS):
            raise TooliaError(
                f"Reçetede en az {MIN_STEPS}, en fazla {MAX_STEPS} adım olabilir."
            )

        with _LOCK:
            custom = self._read_custom_unlocked(for_write=True)
            if len(custom) >= MAX_CUSTOM_RECIPES:
                raise TooliaError(
                    f"En fazla {MAX_CUSTOM_RECIPES} özel reçete kaydedilebilir; "
                    "kullanmadıklarını sil."
                )
            recipe = Recipe(
                id=f"ozel-{uuid.uuid4().hex[:12]}",
                name=cleaned_name,
                description=cleaned_desc,
                steps=validated_steps,
                builtin=False,
            )
            custom.append(recipe)
            self._write_custom_unlocked(custom)
            return recipe

    def delete(self, recipe_id: str) -> None:
        if recipe_id in BUILTIN_IDS:
            raise TooliaError("Yerleşik reçeteler silinemez.")
        with _LOCK:
            custom = self._read_custom_unlocked(for_write=True)
            remaining =[r for r in custom if r.id != recipe_id]
            if len(remaining) == len(custom):
                raise RecipeNotFoundError(recipe_id)
            self._write_custom_unlocked(remaining)
