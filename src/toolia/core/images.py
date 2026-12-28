"""Resim → PDF ve PDF → resim."""

from __future__ import annotations

import io
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import pymupdf
from PIL import Image, ImageOps, UnidentifiedImageError

from toolia import proc
from toolia.core.paper import PAPERS, PT_PER_MM, size_pt
from toolia.core.pdfio import opened, safe_filename, save_pdf
from toolia.core.ranges import parse_ranges
from toolia.errors import ImageTooLargeError, PageRangeError, TooliaError, UnsupportedFileError

try:  # iPhone fotoğrafları (HEIC/HEIF)
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:  # pragma: no cover - isteğe bağlı
    pass

PAGE_SIZES_PT = {name: size_pt(name) for name in PAPERS}
# "resim" sayfa boyutunda DPI bilgisi olmayan/saçma olan resimler için varsayım.
DEFAULT_DPI = 150
# Tek sayfa için üretilecek en büyük resim (piksel). 300 DPI'da A0 ≈ 139 MP (RGB ≈ 420 MB
# bellek); pafta çizimleri baskı kalitesinde çıkabilsin.
MAX_RENDER_PIXELS = 150_000_000
# Pillow'a kopya piksel başına 4 bayt daha ister (K5): daha büyük sayfayı MuPDF kendisi yazar.
MAX_PILLOW_PIXELS = 40_000_000
# MuPDF gömerken PNG'yi açıp yeniden sıkıştırır; burada sıkıştırmaya harcanan süre boşa gider.
EMBED_PNG_LEVEL = 1
# Çok kareli resimde (TIFF, GIF) çevrilecek en çok kare (M-02).
MAX_FRAMES = 1_000


@dataclass
class _Frame:
    data: bytes  # PDF'e gömülecek bayt (JPEG veya PNG)
    width: int  # piksel, yönlendirme uygulanmış
    height: int
    dpi: float | None


def _frames(path: Path) -> Iterator[_Frame]:
    """Resmi (çok sayfalı TIFF dahil) PDF'e gömülmeye hazır karelere çevirir.

    Yönlendirmesi doğru bir JPEG baytları olduğu gibi kullanılır (yeniden sıkıştırma = kalite
    kaybı olmasın). Diğerleri EXIF'e göre döndürülüp PNG (saydamlık/çizim) ya da JPEG
    (fotoğraf) olarak yeniden kodlanır.
    """
    try:
        img = Image.open(path)
    except Image.DecompressionBombError as e:
        raise ImageTooLargeError(path) from e
    except (UnidentifiedImageError, OSError) as e:
        raise UnsupportedFileError(path, "resim") from e

    with img:
        fmt = (img.format or "").upper()
        n_frames = getattr(img, "n_frames", 1)
        if n_frames > MAX_FRAMES:
            raise TooliaError(f"'{path.name}' {n_frames} kareli; en çok {MAX_FRAMES} kare "
                              "çevrilebilir.")
        for index in range(n_frames):
            proc.raise_if_cancelled()
            try:
                img.seek(index)
            except Image.DecompressionBombError as e:
                raise ImageTooLargeError(path) from e
            # Pillow sıkıştırma bombası denetimini yalnız ilk karede yapar; sonraki kare dev
            # olabilir (GUVENLIK_DENETIM_RAPORU.md, M-02).
            if img.width * img.height > (Image.MAX_IMAGE_PIXELS or MAX_RENDER_PIXELS) * 2:
                raise ImageTooLargeError(path)
            dpi_info = img.info.get("dpi")
            dpi = float(dpi_info[0]) if dpi_info and dpi_info[0] else None
            orientation = img.getexif().get(0x0112, 1)

            if fmt == "JPEG" and n_frames == 1 and orientation == 1 and img.mode in ("RGB", "L"):
                yield _Frame(path.read_bytes(), img.width, img.height, dpi)
                continue

            frame = ImageOps.exif_transpose(img)
            converted: Image.Image | None = None
            try:
                width, height = frame.width, frame.height
                has_alpha = frame.mode in ("RGBA", "LA", "PA") or (
                    frame.mode == "P" and "transparency" in frame.info
                )
                buf = io.BytesIO()
                if has_alpha or fmt in ("PNG", "GIF", "BMP", "TIFF"):
                    converted = frame.convert("RGBA" if has_alpha else "RGB")
                    converted.save(buf, "PNG", compress_level=EMBED_PNG_LEVEL)
                else:
                    converted = frame.convert("RGB")
                    converted.save(buf, "JPEG", quality=92, subsampling=0)
                data = buf.getvalue()
            finally:
                if converted is not None and converted is not frame and converted is not img:
                    converted.close()
                if frame is not img:
                    frame.close()
            yield _Frame(data, width, height, dpi)


def _page_size(frame: _Frame, page_size: str, orientation: str) -> tuple[float, float]:
    if page_size == "resim":
        dpi = frame.dpi if frame.dpi and 50 <= frame.dpi <= 1200 else DEFAULT_DPI
        return frame.width * 72 / dpi, frame.height * 72 / dpi
    if page_size not in PAGE_SIZES_PT:
        raise ValueError(f"Bilinmeyen sayfa boyutu: {page_size}")
    w, h = PAGE_SIZES_PT[page_size]
    landscape = (
        orientation == "yatay"
        or (orientation == "otomatik" and frame.width > frame.height)
    )
    return (h, w) if landscape else (w, h)


def images_to_pdf(
    images: Sequence[Path],
    output: Path,
    *,
    page_size: str = "A4",
    orientation: str = "otomatik",
    margin_mm: float = 0,
    on_progress: Callable[[float, str], None] | None = None,
) -> Path:
    """Resimleri sırayla PDF sayfası yapar.

    page_size: `paper.PAPERS`'tan biri (A0–A5, Letter, Legal) veya 'resim' (sayfa = resim boyutu).
    orientation: 'otomatik' (resme göre), 'dikey', 'yatay'. 'resim' boyutunda yok sayılır.
    Resim sayfaya oranı korunarak sığdırılır ve ortalanır.
    """
    if not images:
        raise ValueError("En az bir resim gerekli.")
    if orientation not in ("otomatik", "dikey", "yatay"):
        raise ValueError(f"Bilinmeyen yön: {orientation}")
    report = on_progress or (lambda _f, _m: None)
    total = len(images)
    doc = pymupdf.open()
    try:
        for index, path in enumerate(images):
            proc.raise_if_cancelled()
            report(index / total * 0.95, f"Resim ekleniyor: {index + 1}/{total}")
            for frame in _frames(Path(path)):
                proc.raise_if_cancelled()
                width, height = _page_size(frame, page_size, orientation)
                page = doc.new_page(width=width, height=height)
                margin = 0 if page_size == "resim" else margin_mm * PT_PER_MM
                box = pymupdf.Rect(margin, margin, width - margin, height - margin)
                if box.is_empty:
                    raise ValueError("Kenar boşluğu sayfadan büyük.")
                page.insert_image(box, stream=frame.data, keep_proportion=True)
        proc.raise_if_cancelled()
        report(0.95, "Kaydediliyor")
        return save_pdf(doc, Path(output))
    finally:
        doc.close()


def _save_pixmap(pix: pymupdf.Pixmap, target: Path, fmt: str, dpi: int, quality: int) -> None:
    """Çizilen sayfayı yazar. Pikseller MuPDF'in yazdığıyla aynı; Pillow taranmış sayfada PNG'yi
    ~3,5, JPEG'i ~4 kat hızlı kodlar ve bu sırada GIL'i bırakır (sunucu donmaz)."""
    if pix.width * pix.height > MAX_PILLOW_PIXELS:
        pix.save(target, jpg_quality=quality)
        return
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples_mv)
    if fmt == "png":
        img.save(target, "PNG", compress_level=4, dpi=(dpi, dpi))
    else:
        img.save(target, "JPEG", quality=quality, subsampling=0, optimize=True, dpi=(dpi, dpi))


def pdf_to_images(
    input: Path,
    output_dir: Path,
    *,
    dpi: int = 150,
    fmt: str = "png",
    spec: str = "",
    jpg_quality: int = 90,
    password: str | None = None,
    name_stem: str | None = None,
) -> list[Path]:
    """Sayfaları resim dosyası olarak kaydeder: '<ad>_<sayfa>.png'."""
    fmt = fmt.lower().replace("jpeg", "jpg")
    if fmt not in ("png", "jpg"):
        raise ValueError("Biçim 'png' ya da 'jpg' olmalı.")
    if not 36 <= dpi <= 600:
        raise ValueError("Çözünürlük 36 ile 600 DPI arasında olmalı.")
    input, output_dir = Path(input), Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    outputs: list[Path] = []
    base_stem = name_stem or safe_filename(input.stem) or "belge"
    with opened(input, password) as doc:
        pages = parse_ranges(spec, doc.page_count)
        width = len(str(doc.page_count))
        for p in dict.fromkeys(pages):  # tekrarları at, sırayı koru
            proc.raise_if_cancelled()
            page = doc[p]
            scale = dpi / 72
            pixels = page.rect.width * scale * page.rect.height * scale
            if pixels > MAX_RENDER_PIXELS:
                fits = int(dpi * (MAX_RENDER_PIXELS / pixels) ** 0.5)
                raise PageRangeError(
                    f"{p + 1}. sayfa {dpi} DPI'da çok büyük bir resim olur; en fazla {fits} DPI "
                    "seç."
                )
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            target = output_dir / f"{base_stem}_{p + 1:0{width}d}.{fmt}"
            _save_pixmap(pix, target, fmt, dpi, jpg_quality)
            outputs.append(target)
    return outputs


def xref_image_size(doc: pymupdf.Document, xref: int) -> tuple[int, int] | None:
    """Görüntü nesnesinin (genişlik, yükseklik) pikseli, resmi çözmeden; okunamazsa None.

    Sözlükteki /Width ve /Height, MuPDF'in resmi açarken ayırdığı boyuttur. JPX'te (JPEG 2000)
    boyut akışın içindedir ve sözlüktekinden büyük olabilir; `extract_image` JPX'i çözmeden ham
    akış olarak döndürür, boyut oradan okunur. Diğer biçimlerde `extract_image` çağrılmaz: Flate
    gibi akışları PNG'ye çevirmek için resmin tamamını belleğe açar (sıkıştırma bombası, M-02).
    """
    try:
        w = int(doc.xref_get_key(xref, "Width")[1])
        h = int(doc.xref_get_key(xref, "Height")[1])
        if "JPXDecode" in doc.xref_get_key(xref, "Filter")[1]:
            data = doc.extract_image(xref)
            w, h = int(data["width"]), int(data["height"])
    except (RuntimeError, ValueError, TypeError, KeyError, pymupdf.mupdf.FzErrorBase):
        return None
    return (w, h) if w > 0 and h > 0 else None


def extract_images(
    input: Path, output_dir: Path, *, min_size: int = 16, password: str | None = None
) -> list[Path]:
    """PDF'e gömülü resimleri yeniden kodlamadan, özgün biçimleriyle çıkarır."""
    input, output_dir = Path(input), Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[Path] = []
    seen: set[int] = set()
    base_stem = safe_filename(input.stem) or "belge"
    with opened(input, password) as doc:
        for p in range(doc.page_count):
            proc.raise_if_cancelled()
            for info in doc.get_page_images(p):
                proc.raise_if_cancelled()
                xref, smask = info[0], info[1]
                if xref in seen:
                    continue
                seen.add(xref)
                # Boyut, resim açılmadan denetlenir: `extract_image` Flate akışını PNG'ye çevirmek
                # için belleğe açar. JPEG ve JPX tek süzgeçliyse ham akış olarak, çözülmeden
                # döner; dev olsa da yazılabilir. Boyutu okunamayan ya da sınırı aşan diğer resim
                # atlanır (M-02).
                size = xref_image_size(doc, xref)
                raw = doc.xref_get_key(xref, "Filter")[1] in ("/DCTDecode", "/JPXDecode")
                if size is None or (size[0] * size[1] > MAX_RENDER_PIXELS and not raw):
                    continue
                data = doc.extract_image(xref)
                if not data or min(data["width"], data["height"]) < min_size:
                    continue
                # Saydamlık maskesi ayrı saklanır; birleştirip PNG yap. Birleştirme maskeyi de
                # belleğe açar: maskenin kendi boyutu da sınır içinde ve resimle aynı olmalı;
                # değilse özgün akış yazılır (M-02).
                mask_size = xref_image_size(doc, smask) if smask else None
                if (
                    mask_size is not None
                    and mask_size == (data["width"], data["height"])
                    and data["width"] * data["height"] <= MAX_RENDER_PIXELS
                ):
                    try:
                        pix = pymupdf.Pixmap(pymupdf.Pixmap(doc, xref), pymupdf.Pixmap(doc, smask))
                        image_bytes, ext = pix.tobytes("png"), "png"
                    except (RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase):
                        image_bytes, ext = data["image"], data["ext"]
                else:
                    image_bytes, ext = data["image"], data["ext"]
                target = output_dir / f"{base_stem}_s{p + 1}_{len(outputs) + 1}.{ext}"
                target.write_bytes(image_bytes)
                outputs.append(target)
    return outputs
