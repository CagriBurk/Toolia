"""PDF → Markdown dönüşümü (ek dış bağımlılık olmadan, PyMuPDF ile).

- Belge geneli gövde yazı boyutu (karakter ağırlıklı mod) hesaplanır; belirgin büyük satırlar
  başlık seviyelerine (`#`..`####`) eşlenir.
- Tablolar `page.find_tables(use_layout=False)` ile Markdown tablosuna çevrilir; tablo
  alanındaki metin satırları normal paragraf akışından hariç tutulur (çift yazım olmaz).
- Span bayrakları ve yazı tipi adlarıyla **kalın**, *italik*, `satır içi kod` ve ardışık
  eş-aralıklı satırlarda üçlü ters tırnak kod bloğu üretilir; madde ve numaralı listeler
  temiz Markdown listelerine çevrilir.
- 3+ sayfalık belgelerde üst/alt kenarda tekrarlanan üstbilgi/altbilgi satırları ayıklanır.
- `extract_images=True` iken gömülü resimler (<32×32 px küçük ikonlar hariç, xref bazında
  tekilleştirilerek) `gorseller/sayfa-<n>-<m>.png` olarak çıkarılır ve çıktı `.zip` paketi
  olarak kaydedilir; görsel yoksa doğrudan UTF-8 `.md` üretilir.
"""

from __future__ import annotations

import io
import math
import re
import zipfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
from PIL import Image

from toolia import proc
from toolia.core.pdfio import atomic_output, opened, safe_filename
from toolia.core.ranges import parse_ranges
from toolia.errors import PageRangeError

Progress = Callable[[float, str], None]

MIN_IMAGE_PX = 32
_HEADER_BAND = 0.12
_FOOTER_BAND = 0.88
_MAX_HEADING_CHARS = 200
_MAX_HEADING_LINES = 3
_NO_TEXT_WARNING = "Bu PDF'te seçilebilir metin yok; önce OCR yapıp sonra Markdown'a çevir."

# PyMuPDF span bayrakları: bit 1 = italik (2), bit 3 = eş-aralıklı (8), bit 4 = kalın (16).
_FLAG_ITALIC = 1 << 1
_FLAG_MONO = 1 << 3
_FLAG_BOLD = 1 << 4

_MONO_FONT_RE = re.compile(
    r"(?:mono|courier|consolas|menlo|inconsolata|jetbrains|fira\s*code|source\s*code|"
    r"fixed|typewriter|ocr|cour|cobo|coit|cobi)",
    re.IGNORECASE,
)
_BOLD_FONT_RE = re.compile(
    r"(?:bold|black|heavy|semibold|demibold|demi|extrabold|hebo|hebi|tibo|tibi|cobo|cobi)",
    re.IGNORECASE,
)
_ITALIC_FONT_RE = re.compile(
    r"(?:italic|oblique|slanted|heit|hebi|tiit|tibi|coit|cobi)",
    re.IGNORECASE,
)

_BULLET_RE = re.compile(r"^[•·◦▪▫‣⁃●○■□◆◇–—\-*]\s+(.*)$")
_ORDERED_RE = re.compile(r"^(\d+)[.)]\s+(.*)$")
_DIGITS_RE = re.compile(r"\d+")
_SOFT_HYPHEN = "\u00ad"
_ILLEGAL_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_HYPHEN_WRAP_RE = re.compile(r"([a-zçğıöşü])-$")
_LOWER_START_RE = re.compile(r"^[a-zçğıöşü]")


@dataclass
class MarkdownResult:
    output: Path
    page_count: int
    image_count: int
    is_zip: bool
    warnings: list[str] = field(default_factory=list)


@dataclass
class _Span:
    text: str
    size: float
    bold: bool
    italic: bool
    mono: bool


@dataclass
class _Line:
    bbox: tuple[float, float, float, float]
    spans: list[_Span]
    raw_text: str
    dominant_size: float
    all_mono: bool


@dataclass
class _Element:
    kind: str  # "heading" | "paragraph" | "code" | "bullet" | "ordered" | "table" | "image"
    y0: float
    x0: float
    text: str
    level: int = 0
    lines: list[tuple[float, str]] = field(default_factory=list)  # kod bloğu satırları (x0, metin)
    char_width: float = 6.0


def _round_size(size: float) -> float:
    return round(size * 2) / 2


def _clean_text(text: str) -> str:
    return _ILLEGAL_CTRL.sub("", text).replace(_SOFT_HYPHEN, "").replace("\u00a0", " ")


def _is_mono(flags: int, font: str) -> bool:
    return bool(flags & _FLAG_MONO) or bool(_MONO_FONT_RE.search(font))


def _is_bold(flags: int, font: str) -> bool:
    return bool(flags & _FLAG_BOLD) or bool(_BOLD_FONT_RE.search(font))


def _is_italic(flags: int, font: str) -> bool:
    return bool(flags & _FLAG_ITALIC) or bool(_ITALIC_FONT_RE.search(font))


def _parse_line(raw_line: dict) -> _Line | None:
    spans: list[_Span] = []
    size_weights: Counter[float] = Counter()
    has_non_ws = False
    all_mono = True

    for sp in raw_line.get("spans", ()):
        txt = _clean_text(sp.get("text", ""))
        if not txt:
            continue
        size = _round_size(float(sp.get("size", 11.0)))
        flags = int(sp.get("flags", 0))
        font = str(sp.get("font", ""))
        mono = _is_mono(flags, font)
        bold = _is_bold(flags, font)
        italic = _is_italic(flags, font)
        spans.append(_Span(txt, size, bold, italic, mono))
        stripped = txt.strip()
        if stripped:
            has_non_ws = True
            size_weights[size] += len(stripped)
            if not mono:
                all_mono = False

    if not has_non_ws:
        return None
    raw_text = "".join(s.text for s in spans)
    # En çok karakter taşıyan boyut; eşitlikte büyük boyut (başlık için) değil gövde lehine küçük.
    dominant = min(size_weights, key=lambda sz: (-size_weights[sz], sz))
    bbox = tuple(float(v) for v in raw_line.get("bbox", (0.0, 0.0, 0.0, 0.0)))
    return _Line(bbox=bbox, spans=spans, raw_text=raw_text, dominant_size=dominant,
                 all_mono=all_mono)


def _normalize_edge(text: str) -> str:
    return _DIGITS_RE.sub("#", " ".join(text.split()).lower())


def _compute_body_size(counts: Counter[float]) -> float:
    """Belge geneli gövde yazı boyutu: karakter ağırlıklı mod (eşitlikte daha küçük boyut)."""
    if not counts:
        return 11.0
    return min(counts, key=lambda sz: (-counts[sz], sz))


def _heading_map(counts: Counter[float], body_size: float) -> dict[float, int]:
    """Gövdeden belirgin büyük yazı boyutlarını 1..4 başlık seviyelerine eşler."""
    threshold = max(body_size * 1.15, body_size + 1.5)
    larger = sorted((sz for sz in counts if sz >= threshold), reverse=True)
    return {sz: min(idx + 1, 4) for idx, sz in enumerate(larger)}


def _detect_headers_footers(
    pages_lines: list[tuple[float, list[_Line]]],
    body_size: float,
) -> tuple[set[str], set[str]]:
    """3+ sayfalık belgelerde üst/alt kenarlarda tekrarlanan satırları bulur."""
    n_pages = len(pages_lines)
    if n_pages < 3:
        return set(), set()

    max_edge_size = body_size * 1.15
    top_counts: Counter[str] = Counter()
    bottom_counts: Counter[str] = Counter()

    for page_h, lines in pages_lines:
        top_seen: set[str] = set()
        bottom_seen: set[str] = set()
        for ln in lines:
            text = ln.raw_text.strip()
            if not text or len(text) > 120 or ln.dominant_size > max_edge_size:
                continue
            norm = _normalize_edge(text)
            if not norm:
                continue
            if ln.bbox[3] <= page_h * _HEADER_BAND:
                top_seen.add(norm)
            elif ln.bbox[1] >= page_h * _FOOTER_BAND:
                bottom_seen.add(norm)
        top_counts.update(top_seen)
        bottom_counts.update(bottom_seen)

    min_hits = max(2, math.ceil(n_pages * 0.6))
    headers = {k for k, v in top_counts.items() if v >= min_hits}
    footers = {k for k, v in bottom_counts.items() if v >= min_hits}
    return headers, footers


def _wrap_inline_code(text: str) -> str:
    if "`" not in text:
        return f"`{text}`"
    # İçerideki en uzun ardışık ters tırnaktan bir fazla ters tırnakla sar.
    longest = max(len(m.group(0)) for m in re.finditer(r"`+", text))
    fence = "`" * (longest + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _format_spans(spans: list[_Span], *, strip_style: bool = False) -> str:
    """Satır içi span'ları birleştirip kalın/italik/kod işaretler."""
    if strip_style:
        return " ".join("".join(s.text for s in spans).split())

    # Aynı biçimdeki ardışık span'ları birleştir: **foo****bar** olmasın.
    merged: list[tuple[tuple[bool, bool, bool], str]] = []
    for sp in spans:
        style = (sp.mono, sp.bold and not sp.mono, sp.italic and not sp.mono)
        if merged and merged[-1][0] == style:
            merged[-1] = (style, merged[-1][1] + sp.text)
        else:
            merged.append((style, sp.text))

    parts: list[str] = []
    for (mono, bold, italic), text in merged:
        if not text:
            continue
        if not text.strip():
            parts.append(" ")
            continue
        lead = text[: len(text) - len(text.lstrip())]
        trail = text[len(text.rstrip()) :]
        core = text.strip()
        if mono:
            core = _wrap_inline_code(core)
        elif bold and italic:
            core = f"***{core}***"
        elif bold:
            core = f"**{core}**"
        elif italic:
            core = f"*{core}*"
        parts.append(f"{lead}{core}{trail}")

    return re.sub(r"[ \t]+", " ", "".join(parts)).strip()


def _strip_prefix_from_spans(spans: list[_Span], prefix_len: int) -> list[_Span]:
    """Satır başındaki madde / numara önekini span biçimlerini koruyarak keser."""
    remaining = prefix_len
    out: list[_Span] = []
    for sp in spans:
        if remaining <= 0:
            out.append(sp)
        elif len(sp.text) <= remaining:
            remaining -= len(sp.text)
        else:
            out.append(_Span(sp.text[remaining:], sp.size, sp.bold, sp.italic, sp.mono))
            remaining = 0
    return out


def _cell_text(rect: tuple[float, float, float, float], words: list) -> str:
    """Tablo hücresi metni: `to_excel.py` ile aynı kelime-merkezli okuma (glyph bölünmesi olmaz)."""
    x0, y0, x1, y1 = rect
    inside = [
        w for w in words
        if x0 <= (w[0] + w[2]) / 2 <= x1 and y0 <= (w[1] + w[3]) / 2 <= y1
    ]
    lines: list[tuple[float, list]] = []
    for w in sorted(inside, key=lambda w: (w[1] + w[3]) / 2):
        cy, half = (w[1] + w[3]) / 2, (w[3] - w[1]) / 2
        if lines and abs(cy - lines[-1][0]) <= half:
            lines[-1][1].append(w)
        else:
            lines.append((cy, [w]))
    cleaned_lines = [
        _clean_text(" ".join(w[4] for w in sorted(ws, key=lambda w: w[0]))).strip()
        for _, ws in lines
    ]
    return "<br>".join(ln for ln in cleaned_lines if ln)


def _format_table_md(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    ncols = max(len(r) for r in rows)
    if ncols < 2:
        return ""

    def esc(cell: str) -> str:
        return cell.replace("|", "\\|").strip()

    norm = [[esc(r[i]) if i < len(r) else "" for i in range(ncols)] for r in rows]
    # Tamamen boş satırları ve sütunları ayıkla.
    norm = [r for r in norm if any(r)]
    if len(norm) < 2:
        return ""
    keep = [i for i in range(ncols) if any(r[i] for r in norm)]
    if len(keep) < 2:
        return ""
    norm = [[r[i] for i in keep] for r in norm]

    header = "| " + " | ".join(norm[0]) + " |"
    sep = "| " + " | ".join("---" for _ in norm[0]) + " |"
    body = ["| " + " | ".join(r) + " |" for r in norm[1:]]
    return "\n".join([header, sep, *body])


def _extract_tables(
    page: pymupdf.Page, has_text: bool
) -> tuple[list[_Element], list[pymupdf.Rect]]:
    if not has_text:
        return [], []
    found = page.find_tables(use_layout=False)
    real = [t for t in found.tables if t.col_count >= 2 and t.row_count >= 2]
    if not real:
        return [], []
    words = page.get_text("words")
    elements: list[_Element] = []
    rects: list[pymupdf.Rect] = []
    for t in real:
        rows = [[_cell_text(c, words) if c else "" for c in row.cells] for row in t.rows]
        md = _format_table_md(rows)
        if not md:
            continue
        rect = pymupdf.Rect(t.bbox)
        rects.append(rect + (-2, -2, 2, 2))
        elements.append(_Element(kind="table", y0=rect.y0, x0=rect.x0, text=md))
    return elements, rects


def _pixmap_to_png(doc: pymupdf.Document, xref: int, smask: int) -> bytes | None:
    """Gömülü görüntüyü geçerli PNG baytlarına çevirir (saydamlık maskesi ve CMYK dahil)."""
    try:
        pix = pymupdf.Pixmap(doc, xref)
        if pix.n - pix.alpha >= 4:  # CMYK → RGB
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        if smask:
            mask = pymupdf.Pixmap(doc, smask)
            if pix.alpha:
                pix = pymupdf.Pixmap(pix, 0)
            if mask.n > 1:
                mask = pymupdf.Pixmap(pymupdf.csGRAY, mask)
            pix = pymupdf.Pixmap(pix, mask)
        elif pix.colorspace is not None and pix.colorspace.n not in (1, 3):
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        return pix.tobytes("png")
    except (RuntimeError, ValueError):
        data = doc.extract_image(xref)
        if not data or not data.get("image"):
            return None
        if data.get("ext") == "png":
            return bytes(data["image"])
        try:
            with Image.open(io.BytesIO(data["image"])) as im:
                buf = io.BytesIO()
                mode = "RGBA" if im.mode in ("RGBA", "LA", "PA") else "RGB"
                im.convert(mode).save(buf, "PNG")
                return buf.getvalue()
        except Exception:
            return None


def _extract_page_images(
    doc: pymupdf.Document,
    page: pymupdf.Page,
    page_no: int,
    seen_xrefs: set[int],
    extracted: list[tuple[str, bytes]],
) -> list[_Element]:
    smask_map = {info[0]: info[1] for info in doc.get_page_images(page.number)}
    elements: list[_Element] = []
    img_idx = 0

    for info in page.get_image_info(xrefs=True):
        proc.raise_if_cancelled()
        xref = int(info.get("xref", 0))
        if xref <= 0 or xref in seen_xrefs:
            continue
        width = int(info.get("width", 0))
        height = int(info.get("height", 0))
        if min(width, height) < MIN_IMAGE_PX:
            continue
        seen_xrefs.add(xref)
        png_bytes = _pixmap_to_png(doc, xref, smask_map.get(xref, 0))
        if not png_bytes:
            continue
        img_idx += 1
        rel_path = f"gorseller/sayfa-{page_no}-{img_idx}.png"
        extracted.append((rel_path, png_bytes))
        bbox = info.get("bbox", (0.0, 0.0, 0.0, 0.0))
        elements.append(
            _Element(
                kind="image",
                y0=float(bbox[1]),
                x0=float(bbox[0]),
                text=f"![Sayfa {page_no} görsel {img_idx}]({rel_path})",
            )
        )
    return elements


def _inside_any(bbox: tuple[float, float, float, float], rects: list[pymupdf.Rect]) -> bool:
    if not rects:
        return False
    cx = (bbox[0] + bbox[2]) / 2
    cy = (bbox[1] + bbox[3]) / 2
    pt = pymupdf.Point(cx, cy)
    return any(r.contains(pt) for r in rects)


def _join_prose(lines: list[str]) -> str:
    out = ""
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        if not out:
            out = ln
        elif _HYPHEN_WRAP_RE.search(out) and _LOWER_START_RE.match(ln):
            out = out[:-1] + ln
        else:
            out = f"{out} {ln}"
    return out


def _block_to_elements(
    block_lines: list[_Line],
    headings: dict[float, int],
) -> list[_Element]:
    """Bir metin bloğundaki satırları başlık / kod / liste / paragraf öğelerine ayırır."""
    elements: list[_Element] = []

    def flush_paragraph(buf: list[_Line]) -> None:
        if not buf:
            return
        text = _join_prose([_format_spans(ln.spans) for ln in buf])
        if text:
            elements.append(_Element(kind="paragraph", y0=buf[0].bbox[1], x0=buf[0].bbox[0],
                                     text=text))
        buf.clear()

    def flush_heading(buf: list[_Line], level: int) -> None:
        if not buf:
            return
        text = _join_prose([_format_spans(ln.spans, strip_style=True) for ln in buf])
        if not text:
            buf.clear()
            return
        if len(buf) <= _MAX_HEADING_LINES and len(text) <= _MAX_HEADING_CHARS:
            elements.append(
                _Element(kind="heading", y0=buf[0].bbox[1], x0=buf[0].bbox[0],
                         text=f"{'#' * level} {text}", level=level)
            )
        else:
            flush_paragraph(buf)
        buf.clear()

    def flush_code(buf: list[_Line]) -> None:
        if not buf:
            return
        code_lines: list[tuple[float, str]] = []
        widths: list[float] = []
        for ln in buf:
            raw = ln.raw_text.rstrip()
            code_lines.append((ln.bbox[0], raw))
            if raw.strip():
                widths.append(ln.dominant_size * 0.6)
        cw = sum(widths) / len(widths) if widths else 6.0
        elements.append(
            _Element(kind="code", y0=buf[0].bbox[1], x0=buf[0].bbox[0], text="",
                     lines=code_lines, char_width=max(cw, 3.0))
        )
        buf.clear()

    para_buf: list[_Line] = []
    head_buf: list[_Line] = []
    head_level = 0
    code_buf: list[_Line] = []

    def flush_all() -> None:
        nonlocal head_level
        flush_paragraph(para_buf)
        flush_heading(head_buf, head_level)
        head_level = 0
        flush_code(code_buf)

    for ln in block_lines:
        stripped = ln.raw_text.strip()
        if not stripped:
            continue

        # 1. Tamamı eş-aralıklı satır → kod
        if ln.all_mono:
            flush_paragraph(para_buf)
            flush_heading(head_buf, head_level)
            head_level = 0
            code_buf.append(ln)
            continue

        # 2. Madde veya numaralı liste satırı
        bm = _BULLET_RE.match(ln.raw_text.lstrip())
        om = _ORDERED_RE.match(ln.raw_text.lstrip()) if not bm else None
        if bm:
            flush_all()
            lead_ws = len(ln.raw_text) - len(ln.raw_text.lstrip())
            prefix_len = lead_ws + (len(ln.raw_text.lstrip()) - len(bm.group(1)))
            content = _format_spans(_strip_prefix_from_spans(ln.spans, prefix_len))
            elements.append(_Element(kind="bullet", y0=ln.bbox[1], x0=ln.bbox[0],
                                     text=f"- {content}"))
            continue
        if om:
            flush_all()
            lead_ws = len(ln.raw_text) - len(ln.raw_text.lstrip())
            prefix_len = lead_ws + (len(ln.raw_text.lstrip()) - len(om.group(2)))
            content = _format_spans(_strip_prefix_from_spans(ln.spans, prefix_len))
            elements.append(_Element(kind="ordered", y0=ln.bbox[1], x0=ln.bbox[0],
                                     text=f"{om.group(1)}. {content}"))
            continue

        # 3. Başlık satırı
        lvl = headings.get(ln.dominant_size, 0)
        if lvl > 0 and len(stripped) <= _MAX_HEADING_CHARS:
            flush_paragraph(para_buf)
            flush_code(code_buf)
            if head_buf and head_level != lvl:
                flush_heading(head_buf, head_level)
            head_level = lvl
            head_buf.append(ln)
            continue

        # 4. Liste devam satırı (aynı blokta madde hemen üstündeyse ve girintili/normal devam ise)
        if (
            elements
            and not para_buf
            and not head_buf
            and not code_buf
            and elements[-1].kind in ("bullet", "ordered")
            and ln.bbox[0] >= elements[-1].x0 - 2
        ):
            cont = _format_spans(ln.spans)
            if cont:
                elements[-1].text = _join_prose([elements[-1].text, cont])
            continue

        # 5. Normal paragraf satırı
        flush_heading(head_buf, head_level)
        head_level = 0
        flush_code(code_buf)
        para_buf.append(ln)

    flush_all()
    return elements


def _render_code_group(lines: list[tuple[float, str]], char_width: float) -> str:
    """Tek eş-aralıklı satırı `` `kod` ``, ardışık 2+ satırı üçlü ters tırnak bloğu yapar."""
    if len(lines) == 1:
        return _wrap_inline_code(lines[0][1].strip())
    min_x = min(x for x, txt in lines if txt.strip())
    rendered: list[str] = []
    for x, raw in lines:
        if raw != raw.lstrip():  # satır zaten baştan boşluk taşıyor
            rendered.append(raw)
        else:
            spaces = round(max(0.0, x - min_x) / char_width)
            rendered.append((" " * spaces) + raw)
    body = "\n".join(rendered)
    fence = "````" if "```" in body else "```"
    return f"{fence}\n{body}\n{fence}"


def _render_page_elements(elements: list[_Element]) -> str:
    """Sıralanmış sayfa öğelerini birleştirir (ardışık kod ve liste öğelerini gruplar)."""
    ordered = sorted(elements, key=lambda e: (round(e.y0, 1), round(e.x0, 1)))
    chunks: list[str] = []
    i = 0
    n = len(ordered)
    while i < n:
        el = ordered[i]
        if el.kind == "code":
            code_lines = list(el.lines)
            cw = el.char_width
            while i + 1 < n and ordered[i + 1].kind == "code":
                i += 1
                code_lines.extend(ordered[i].lines)
            chunks.append(_render_code_group(code_lines, cw))
        elif el.kind in ("bullet", "ordered"):
            items = [el.text]
            while i + 1 < n and ordered[i + 1].kind == el.kind:
                i += 1
                items.append(ordered[i].text)
            chunks.append("\n".join(items))
        else:
            if el.text:
                chunks.append(el.text)
        i += 1
    return "\n\n".join(chunks)


def pdf_to_markdown(
    input: Path,
    output: Path,
    *,
    spec: str = "",
    extract_images: bool = True,
    password: str | None = None,
    on_progress: Progress | None = None,
) -> MarkdownResult:
    """PDF'i yapılandırılmış Markdown'a (görseller çıkarıldıysa `.zip` paketine) çevirir."""
    report = on_progress or (lambda _f, _m: None)
    input, output = Path(input), Path(output)

    size_counts: Counter[float] = Counter()
    pages_blocks: list[tuple[float, list[list[_Line]]]] = []
    pages_flat: list[tuple[float, list[_Line]]] = []
    has_text = False
    extracted_images: list[tuple[str, bytes]] = []
    seen_xrefs: set[int] = set()
    page_markdowns: list[str] = []

    with opened(input, password) as doc:
        indexes = list(dict.fromkeys(parse_ranges(spec, doc.page_count)))
        if not indexes:
            raise PageRangeError("Seçilen aralıkta sayfa bulunamadı.")
        total = len(indexes)

        # 1. geçiş: belge geneli yazı boyutu dağılımı ve tekrarlanan üstbilgi/altbilgi tespiti.
        for idx, p in enumerate(indexes):
            proc.raise_if_cancelled()
            report(0.02 + 0.23 * idx / total, f"Belge çözümleniyor: {idx + 1}/{total}")
            page = doc[p]
            raw = page.get_text("dict")
            blocks_parsed: list[list[_Line]] = []
            flat: list[_Line] = []
            for blk in raw.get("blocks", ()):
                if blk.get("type") != 0:
                    continue
                parsed_lines: list[_Line] = []
                for raw_line in blk.get("lines", ()):
                    ln = _parse_line(raw_line)
                    if ln is None:
                        continue
                    has_text = True
                    parsed_lines.append(ln)
                    flat.append(ln)
                    for sp in ln.spans:
                        stripped = sp.text.strip()
                        if stripped:
                            size_counts[sp.size] += len(stripped)
                if parsed_lines:
                    blocks_parsed.append(parsed_lines)
            pages_blocks.append((float(page.rect.height), blocks_parsed))
            pages_flat.append((float(page.rect.height), flat))

        body_size = _compute_body_size(size_counts)
        headings = _heading_map(size_counts, body_size)
        headers, footers = _detect_headers_footers(pages_flat, body_size)

        # 2. geçiş: tablolar, görseller, metin blokları ve okuma sırası.
        for idx, p in enumerate(indexes):
            proc.raise_if_cancelled()
            report(0.25 + 0.65 * idx / total, f"Sayfa dönüştürülüyor: {idx + 1}/{total}")
            page = doc[p]
            page_h, blocks_parsed = pages_blocks[idx]
            page_has_text = bool(blocks_parsed)

            elements: list[_Element] = []
            table_elements, table_rects = _extract_tables(page, page_has_text)
            elements.extend(table_elements)

            if extract_images:
                elements.extend(
                    _extract_page_images(doc, page, p + 1, seen_xrefs, extracted_images)
                )

            max_edge_size = body_size * 1.15
            for block_lines in blocks_parsed:
                kept: list[_Line] = []
                for ln in block_lines:
                    if _inside_any(ln.bbox, table_rects):
                        continue
                    if (headers or footers) and ln.dominant_size <= max_edge_size:
                        norm = _normalize_edge(ln.raw_text.strip())
                        if ln.bbox[3] <= page_h * _HEADER_BAND and norm in headers:
                            continue
                        if ln.bbox[1] >= page_h * _FOOTER_BAND and norm in footers:
                            continue
                    kept.append(ln)
                if kept:
                    elements.extend(_block_to_elements(kept, headings))

            rendered = _render_page_elements(elements)
            if rendered:
                page_markdowns.append(rendered)

    proc.raise_if_cancelled()
    report(0.93, "Kaydediliyor")

    md_text = "\n\n".join(page_markdowns).strip()
    if md_text:
        md_text += "\n"

    warnings: list[str] = []
    if not has_text:
        warnings.append(_NO_TEXT_WARNING)

    if extract_images and extracted_images:
        final_output = output if output.suffix.lower() == ".zip" else output.with_suffix(".zip")
        md_stem = safe_filename(final_output.stem, fallback="belge")
        with atomic_output(final_output) as tmp, zipfile.ZipFile(
            tmp, "w", compression=zipfile.ZIP_DEFLATED
        ) as zf:
            zf.writestr(f"{md_stem}.md", md_text.encode("utf-8"))
            for rel_path, png_bytes in extracted_images:
                zf.writestr(rel_path, png_bytes)
        report(1.0, "Tamamlandı")
        return MarkdownResult(
            output=final_output,
            page_count=len(indexes),
            image_count=len(extracted_images),
            is_zip=True,
            warnings=warnings,
        )

    final_output = output
    with atomic_output(final_output) as tmp:
        tmp.write_text(md_text, encoding="utf-8", newline="\n")
    report(1.0, "Tamamlandı")
    return MarkdownResult(
        output=final_output,
        page_count=len(indexes),
        image_count=0,
        is_zip=False,
        warnings=warnings,
    )
