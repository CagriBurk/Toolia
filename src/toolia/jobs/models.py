"""İş isteklerinin şemaları. Her tür ayrı doğrulanır (Pydantic, `type` alanına göre)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from toolia.core.content import MAX_OPS, Op
from toolia.core.paper import PAPERS
from toolia.formats import ALL_CONVERT_TARGETS
from toolia.recipes import PipelineStep

FileId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Passwords = dict[FileId, str]
# Çıktı adı (dosya adı 80 karaktere kısaltılır; sınır yalnız iş kaydının şişmesini önler, M-02).
OutputName = Annotated[str, Field(max_length=1000)]


class _Base(BaseModel):
    model_config = {"extra": "forbid"}
    # Şifreler yalnızca bellekte tutulur; iş kaydına yazılmaz.
    passwords: Passwords = Field(default_factory=dict, exclude=True)


class PageItem(BaseModel):
    model_config = {"extra": "forbid"}
    file: FileId | None = None
    page: int = Field(default=0, ge=0)
    rotate: int = 0
    blank: bool = False
    width: float | None = Field(default=None, gt=0, le=14400)
    height: float | None = Field(default=None, gt=0, le=14400)

    @model_validator(mode="after")
    def _check(self) -> PageItem:
        if not self.blank and self.file is None:
            raise ValueError("Sayfa için 'file' gerekli (boş sayfa değilse).")
        if self.rotate % 90:
            raise ValueError("Döndürme 90'ın katı olmalı.")
        return self


class ComposeRequest(_Base):
    type: Literal["compose"]
    items: list[PageItem] = Field(min_length=1, max_length=20_000)
    target: Literal["version", "new"] = "new"
    base_file: FileId | None = None  # target="version" ise sürümü eklenecek dosya
    name: OutputName | None = None
    keep_bookmarks: bool = True

    @model_validator(mode="after")
    def _check(self) -> ComposeRequest:
        if self.target == "version" and not self.base_file:
            raise ValueError("Yeni sürüm için 'base_file' gerekli.")
        return self


class MergeRequest(_Base):
    type: Literal["merge"]
    files: list[FileId] = Field(min_length=2, max_length=500)
    bookmark_per_file: bool = False
    name: OutputName | None = None


class SplitRequest(_Base):
    type: Literal["split"]
    file: FileId
    mode: Literal["her", "n", "aralik", "yer-imi"] = "her"
    every: int = Field(default=1, ge=1, le=10_000)
    spec: str = Field(default="", max_length=2000)


class ImagesToPdfRequest(_Base):
    type: Literal["images_to_pdf"]
    files: list[FileId] = Field(min_length=1, max_length=2000)
    page_size: Literal[(*PAPERS, "resim")] = "A4"  # type: ignore[valid-type]
    orientation: Literal["otomatik", "dikey", "yatay"] = "otomatik"
    margin_mm: float = Field(default=0, ge=0, le=50)
    name: OutputName | None = None


class PdfToImagesRequest(_Base):
    type: Literal["pdf_to_images"]
    file: FileId
    dpi: int = Field(default=150, ge=36, le=600)
    fmt: Literal["png", "jpg"] = "png"
    spec: str = Field(default="", max_length=2000)


class PdfToWordRequest(_Base):
    type: Literal["pdf_to_word"]
    file: FileId
    spec: str = Field(default="", max_length=2000)


class PdfToExcelRequest(_Base):
    type: Literal["pdf_to_excel"]
    file: FileId
    spec: str = Field(default="", max_length=2000)
    layout: Literal["tek", "ayri"] = "tek"
    numbers: bool = True


class PdfToMarkdownRequest(_Base):
    type: Literal["pdf_to_md"]
    file: FileId
    pages: str = Field(default="", max_length=2000)
    extract_images: bool = True
    password: str | None = Field(default=None, max_length=128, exclude=True)
    name: str | None = None


class MdOptionsModel(BaseModel):
    model_config = {"extra": "forbid"}
    theme: Literal["ders", "rapor", "sade"] | None = None
    paper: Literal[PAPERS] | None = None  # type: ignore[valid-type]
    landscape: bool | None = None
    margin_mm: float | None = Field(default=None, ge=0, le=60)
    toc: bool | None = None
    toc_depth: int | None = Field(default=None, ge=1, le=6)
    cover: bool | None = None
    page_numbers: bool | None = None
    font_size_pt: float | None = Field(default=None, ge=6, le=24)


class MdToPdfRequest(_Base):
    type: Literal["md_to_pdf"]
    file: FileId | None = None  # ya yüklenmiş .md ...
    # ... ya da düzenlenmiş metin. Kayda yazılmaz (5 MB'a kadar; her yoklamada gönderilirdi).
    text: str | None = Field(default=None, max_length=5_000_000, exclude=True)
    name: OutputName = "belge.md"
    attachments: list[FileId] = Field(default_factory=list, max_length=2000)
    options: MdOptionsModel = Field(default_factory=MdOptionsModel)

    @model_validator(mode="after")
    def _check(self) -> MdToPdfRequest:
        if self.file is None and self.text is None:
            raise ValueError("'file' ya da 'text' gerekli.")
        return self


class OfficeToPdfRequest(_Base):
    """Office / HTML / düz metin dosyalarını PDF'e çevirir. Bozuk bir dosya diğerlerini
    durdurmaz; uyarı olarak bildirilir. `merge` ise başarılı çıktılar tek PDF'te birleştirilir."""

    type: Literal["office_to_pdf"]
    files: list[FileId] = Field(min_length=1, max_length=500)
    pdfa: bool = False
    merge: bool = False
    name: OutputName | None = None


class ApplyRequest(_Base):
    """Editör, filigran ve sayfa numarası: işlem listesi (bkz. core/content.py). Resim ve
    imzaların `asset` alanı depodaki resim dosyasının kimliğidir."""

    type: Literal["apply"]
    file: FileId
    ops: list[Op] = Field(min_length=1, max_length=MAX_OPS)
    target: Literal["version", "new"] = "version"
    name: OutputName | None = None

    @model_validator(mode="after")
    def _check(self) -> ApplyRequest:
        for op in self.ops:
            asset = getattr(op, "asset", None)
            if asset is not None and not all(c in "0123456789abcdef" for c in asset):
                raise ValueError(f"Geçersiz resim kimliği: {asset}")
        return self


class CompressRequest(_Base):
    type: Literal["compress"]
    files: list[FileId] = Field(min_length=1, max_length=500)
    level: Literal["kayipsiz", "dengeli", "guclu"] = "dengeli"


class OcrRequest(_Base):
    type: Literal["ocr"]
    file: FileId
    mode: Literal["skip", "redo", "force"] = "skip"
    langs: list[Literal["tur", "eng"]] = Field(default_factory=lambda: ["tur", "eng"],
                                               min_length=1, max_length=2)
    target: Literal["version", "new"] = "new"


class EncryptRequest(_Base):
    type: Literal["encrypt"]
    file: FileId
    # Yeni şifreler de kayda yazılmaz.
    user_password: str = Field(min_length=4, max_length=128, exclude=True)
    owner_password: str | None = Field(default=None, max_length=128, exclude=True)
    allow_print: bool = True
    allow_copy: bool = True
    allow_modify: bool = True


class _SingleFile(_Base):
    file: FileId
    target: Literal["version", "new"] = "new"


class DecryptRequest(_SingleFile):
    type: Literal["decrypt"]


class CleanMetadataRequest(_SingleFile):
    type: Literal["clean_metadata"]


class RepairRequest(_SingleFile):
    type: Literal["repair"]


class LayoutRequest(_Base):
    type: Literal["layout"]
    file: FileId
    mode: Literal["nup", "crop", "poster", "resize", "booklet"] = "nup"
    spec: str = Field(default="", max_length=2000)
    paper: Literal[*PAPERS] = "A4"  # type: ignore[valid-type]
    orientation: Literal["otomatik", "dikey", "yatay"] = "otomatik"
    binding: Literal["sol", "sag"] = "sol"
    per_sheet: Literal[1, 2, 4, 6, 9, 16] = 2
    notes_side: bool = False
    margin_mm: float = Field(default=6, ge=0, le=50)
    gap_mm: float = Field(default=4, ge=0, le=30)
    border: bool = True
    crop_mode: Literal["auto", "manual"] = "auto"
    crop_top_mm: float = Field(default=0, ge=0, le=150)
    crop_right_mm: float = Field(default=0, ge=0, le=150)
    crop_bottom_mm: float = Field(default=0, ge=0, le=150)
    crop_left_mm: float = Field(default=0, ge=0, le=150)
    poster_cols: int = Field(default=2, ge=1, le=6)
    poster_rows: int = Field(default=2, ge=1, le=6)
    overlap_mm: float = Field(default=5, ge=0, le=40)


class ConvertRequest(_Base):
    """PDF dışı biçim dönüştürme: resim ↔ resim (Pillow), Office ↔ Office (LibreOffice, aynı
    aile içinde: Word / tablo / sunum). Hedefe uymayan ya da bozuk dosya diğerlerini durdurmaz;
    hata olarak bildirilir. Hedefler: `formats.ALL_CONVERT_TARGETS`."""

    type: Literal["convert"]
    files: list[FileId] = Field(min_length=1, max_length=2000)
    target: str = Field(pattern=r"^\.[a-z]{3,4}$")
    quality: int = Field(default=90, ge=1, le=100)  # JPG / WEBP
    background: str = Field(default="#ffffff", pattern=r"^#[0-9a-fA-F]{6}$")  # saydam → JPG
    max_side: int | None = Field(default=None, ge=64, le=16000)

    @model_validator(mode="after")
    def _check(self) -> ConvertRequest:
        if self.target not in ALL_CONVERT_TARGETS:
            raise ValueError(f"Desteklenmeyen hedef biçim: {self.target}")
        return self


class TexToPdfRequest(_Base):
    """LaTeX → PDF: Overleaf'ten indirilen proje .zip'i ya da ana .tex ile yanındaki dosyalar
    (.bib, .sty, resimler). Ana dosya `main` boşsa `documentclass` satırından bulunur. Yalnızca bu
    bilgisayardan istenebilir (TeX diskteki dosyaları okuyabilir)."""

    type: Literal["tex_to_pdf"]
    files: list[FileId] = Field(min_length=1, max_length=500)
    main: str | None = Field(default=None, max_length=300)
    engine: Literal["auto", "pdflatex", "xelatex", "lualatex"] = "auto"
    name: OutputName | None = None
    offline: bool = False


class InstallEngineRequest(_Base):
    """Eksik motoru kullanıcının onayıyla kurar (winget). Yalnızca bu bilgisayardan istenebilir."""

    type: Literal["install_engine"]
    engine: Literal["libreoffice", "miktex"]


class PipelineRequest(_Base):
    """Birden çok PDF işlemini sırayla tek bir geçici zincirde çalıştırır."""

    type: Literal["pipeline"]
    file: FileId
    steps: list[PipelineStep] = Field(min_length=1, max_length=8)
    recipe_name: str | None = Field(default=None, max_length=80)
    password: str | None = Field(default=None, max_length=128, exclude=True)
    name: str | None = Field(default=None, max_length=200)


JobRequest = Annotated[
    ComposeRequest | MergeRequest | SplitRequest | ImagesToPdfRequest | PdfToImagesRequest
    | PdfToWordRequest | PdfToExcelRequest | PdfToMarkdownRequest | MdToPdfRequest
    | OfficeToPdfRequest | ApplyRequest
    | CompressRequest | OcrRequest | LayoutRequest
    | EncryptRequest | DecryptRequest | CleanMetadataRequest | RepairRequest
    | ConvertRequest | InstallEngineRequest | TexToPdfRequest | PipelineRequest,
    Field(discriminator="type"),
]
