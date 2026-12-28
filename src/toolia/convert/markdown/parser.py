"""Markdown → HTML gövdesi. Formüller burada çizilmez; tarayıcıda KaTeX çizer.

Formüller markdown işlenmeden önce `dollarmath` ile korunur: `$a_1*b_2$` içindeki `_` ve `*`
vurgu sanılmaz. `100$ ile 200$` gibi ifadeler formül sayılmaz (açılıştan sonra / kapanıştan
önce boşluk ya da kapanıştan hemen sonra rakam olamaz).
"""

from __future__ import annotations

import html
import os
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.parse import unquote, urlparse, urlsplit

import yaml
from markdown_it import MarkdownIt
from markdown_it.rules_core import StateCore
from mdit_py_plugins.amsmath import amsmath_plugin
from mdit_py_plugins.dollarmath import dollarmath_plugin
from mdit_py_plugins.footnote import footnote_plugin
from mdit_py_plugins.front_matter import front_matter_plugin
from mdit_py_plugins.tasklists import tasklists_plugin
from pygments import highlight as pygments_highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.util import ClassNotFound

from toolia.convert.markdown.obsidian import (
    IMAGE_EXTS,
    NOTE_EXTS,
    heading_tail,
    obsidian_plugin,
    preprocess,
)
from toolia.core.textio import decode_text
from toolia.safepath import is_network_path, safe_relative

_TR_ASCII = str.maketrans("çğıöşüÇĞİÖŞÜâîûÂÎÛ", "cgiosuCGIOSUaiuAIU")
_IGNORED_DIRS = {".obsidian", ".trash", ".git", "node_modules"}
MAX_EMBED_DEPTH = 3
# Belge başına ortak gömme bütçesi (iç içe gömmeler dahil). Yalnız derinlik sınırı yetmez:
# her seviyede N gömme N³ ayrıştırma demektir. Aynı not iki kez gömülürse iki kez sayılır.
MAX_EMBEDS = 50
MAX_EMBED_CHARS = 5_000_000
# Bölüm ararken bundan uzun satır başlık sayılmaz (gerçek başlık bu kadar uzun olmaz).
MAX_HEADING_LINE = 4096
_DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
# Doğrusal: başlık metni ve kapanış `#`'leri Python'da ayrılır (eski ifade O(n³) idi:
# `# a` + binlerce boşluk + `x`).
_ATX_HEADING = re.compile(r" {0,3}(#{1,6})(?=[ \t]|$)")
# Satır içi formül: `$` dizisinin yalnız başından denenir, iyelikli niceleyici geri dönmez
# (`$$$$…` satırında karesel arama olmasın).
_INLINE_MATH = re.compile(r"(?<!\$)\$++[^$]++\$+")


# --- Ham HTML temizleyici (K5: gerçek html.parser, izin listesi) --------------------------------

_SAFE_TAGS = frozenset({
    "a", "abbr", "address", "article", "aside", "b", "bdi", "bdo", "blockquote", "br",
    "caption", "cite", "code", "col", "colgroup", "dd", "del", "details", "dfn", "div",
    "dl", "dt", "em", "figcaption", "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6",
    "header", "hr", "i", "img", "ins", "kbd", "li", "main", "mark", "nav", "ol", "p", "pre",
    "q", "rp", "rt", "ruby", "s", "samp", "section", "small", "span", "strong", "sub",
    "summary", "sup", "table", "tbody", "td", "tfoot", "th", "thead", "time", "tr", "u",
    "ul", "var", "wbr",
})
_VOID_TAGS = frozenset({"br", "col", "hr", "img", "wbr"})
# İçeriğiyle birlikte tamamen düşürülecek tehlikeli kapsayıcılar.
_DROP_CONTENT_TAGS = frozenset({
    "applet", "button", "embed", "form", "head", "iframe", "math", "noembed", "noframes",
    "noscript", "object", "option", "script", "select", "style", "svg", "template",
    "textarea", "title", "xmp",
})
_GLOBAL_ATTRS = frozenset({
    "aria-hidden", "aria-label", "class", "data-callout", "data-fold", "data-line",
    "data-source", "data-toc-index", "dir", "id", "lang", "role", "title",
})
_TAG_ATTRS: dict[str, frozenset[str]] = {
    "a": frozenset({"href", "rel"}),
    "blockquote": frozenset({"cite"}),
    "col": frozenset({"span"}),
    "colgroup": frozenset({"span"}),
    "del": frozenset({"cite", "datetime"}),
    "details": frozenset({"open"}),
    "img": frozenset({"alt", "height", "src", "style", "width"}),
    "ins": frozenset({"cite", "datetime"}),
    "li": frozenset({"value"}),
    "ol": frozenset({"reversed", "start", "type"}),
    "q": frozenset({"cite"}),
    "td": frozenset({"align", "colspan", "rowspan", "scope", "style"}),
    "th": frozenset({"align", "colspan", "rowspan", "scope", "style"}),
    "time": frozenset({"datetime"}),
}
_DATA_IMAGE_PREFIX = re.compile(
    r"^data:image/(?:png|jpe?g|gif|webp|bmp|avif);base64,[A-Za-z0-9+/=\s]+$",
    re.IGNORECASE,
)
_IMG_STYLE_DECL = re.compile(r"^(?:width:\d+px|height:\d+px|object-fit:contain)$", re.IGNORECASE)
_CELL_STYLE_DECL = re.compile(r"^text-align:(?:left|right|center|justify)$", re.IGNORECASE)
_CTRL_CHARS = re.compile(r"[\x00-\x1f\x7f]+")


def _is_safe_url(
    raw: str,
    *,
    allow_mailto: bool = False,
    allow_file: bool = False,
    allow_data_image: bool = False,
) -> bool:
    """Bağlantı / resim adresinin şemasını denetler (belirsizlikte reddet, K4)."""
    cleaned = _CTRL_CHARS.sub("", raw).strip()
    if not cleaned:
        return False
    if cleaned.startswith(("//", "\\\\")):
        return False
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return False
    scheme = parsed.scheme.lower()
    if scheme == "":
        return True
    if scheme in ("http", "https"):
        return True
    if allow_mailto and scheme == "mailto":
        return True
    if allow_file and scheme == "file":
        # K1 savunma derinliği: sunucu adlı (`file://sunucu/...`) ya da UNC (`file:////...`)
        # adresler temizleyicide de kesilir; yalnız yerel `file:///...` bırakılır.
        return not parsed.netloc and not parsed.path.startswith(("//", "\\\\"))
    if allow_data_image and scheme == "data":
        return bool(_DATA_IMAGE_PREFIX.match(cleaned))
    return False


def _safe_style(tag: str, value: str) -> str | None:
    """Yalnızca resim boyutu (Obsidian |300x200) ve tablo hizalaması (text-align)."""
    if tag == "img":
        pattern = _IMG_STYLE_DECL
    elif tag in ("td", "th"):
        pattern = _CELL_STYLE_DECL
    else:
        return None
    kept: list[str] = []
    for part in value.split(";"):
        decl = re.sub(r"\s+", "", part)
        if not decl:
            continue
        if pattern.match(decl):
            kept.append(decl.lower())
    return ";".join(kept) if kept else None


class _HtmlSanitizer(HTMLParser):
    """İzin listeli HTML temizleyici (K5, G-06): tehlikeli etiketleri, olay özniteliklerini
    ve güvensiz URL şemalarını çıkarır; güvenli Markdown/Obsidian/KaTeX/Pygments/Mermaid
    çıktısını korur."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._out: list[str] = []
        self._skip_stack: list[str] = []

    def _clean_attrs(self, tag: str, attrs: list[tuple[str, str | None]]) -> list[tuple[str, str]]:
        allowed = _GLOBAL_ATTRS | _TAG_ATTRS.get(tag, frozenset())
        out: list[tuple[str, str]] = []
        for raw_name, raw_val in attrs:
            name = (raw_name or "").lower()
            if not name or name.startswith("on") or name not in allowed:
                continue
            val = "" if raw_val is None else raw_val
            if name == "href":
                if not _is_safe_url(val, allow_mailto=True):
                    continue
            elif name == "cite":
                if not _is_safe_url(val):
                    continue
            elif name == "src":
                if not _is_safe_url(val, allow_file=True, allow_data_image=True):
                    continue
            elif name == "style":
                cleaned = _safe_style(tag, val)
                if not cleaned:
                    continue
                val = cleaned
            out.append((name, val))
        return out

    def _emit_open(
        self, tag: str, attrs: list[tuple[str, str | None]], *, self_close: bool
    ) -> None:
        cleaned = self._clean_attrs(tag, attrs)
        attr_str = "".join(f' {k}="{html.escape(v, quote=True)}"' for k, v in cleaned)
        if tag == "br":
            self._out.append(f"<br{attr_str} />")
        elif self_close and tag in _VOID_TAGS:
            self._out.append(f"<{tag}{attr_str} />")
        else:
            self._out.append(f"<{tag}{attr_str}>")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if self._skip_stack:
            if t in _DROP_CONTENT_TAGS:
                self._skip_stack.append(t)
            return
        if t in _DROP_CONTENT_TAGS:
            self._skip_stack.append(t)
            return
        if t not in _SAFE_TAGS:
            return
        self._emit_open(t, attrs, self_close=False)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if self._skip_stack or t in _DROP_CONTENT_TAGS or t not in _SAFE_TAGS:
            return
        self._emit_open(t, attrs, self_close=True)
        if t not in _VOID_TAGS:
            self._out.append(f"</{t}>")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._skip_stack:
            if t == self._skip_stack[-1]:
                self._skip_stack.pop()
            elif t in self._skip_stack:
                while self._skip_stack and self._skip_stack[-1] != t:
                    self._skip_stack.pop()
                if self._skip_stack:
                    self._skip_stack.pop()
            return
        if t in _SAFE_TAGS and t not in _VOID_TAGS:
            self._out.append(f"</{t}>")

    def handle_data(self, data: str) -> None:
        if not self._skip_stack:
            self._out.append(html.escape(data, quote=False))

    def handle_comment(self, data: str) -> None:
        pass

    def handle_decl(self, decl: str) -> None:
        pass

    def handle_pi(self, data: str) -> None:
        pass

    def result(self) -> str:
        return "".join(self._out)


def sanitize_html(raw: str) -> str:
    """Markdown'dan üretilen HTML'i izin listesiyle temizler (G-06, K5)."""
    sanitizer = _HtmlSanitizer()
    sanitizer.feed(raw)
    sanitizer.close()
    return sanitizer.result()


def slugify(text: str) -> str:
    """Başlık kimliği: 'Ödev 2: Işık' → 'odev-2-isik'."""
    text = unicodedata.normalize("NFC", text).translate(_TR_ASCII).lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text or "baslik"


def _unique_slug(base: str, seen: set[str]) -> str:
    if base not in seen:
        seen.add(base)
        return base
    n = 2
    while f"{base}-{n}" in seen:
        n += 1
    slug = f"{base}-{n}"
    seen.add(slug)
    return slug


def _heading_anchors_rule(state: StateCore) -> None:
    """Başlıklara tekil `id` atar; yinelenenlere `-2`, `-3` ekler. Kümeyi belgenin bütün
    (gömülü) ayrıştırmaları paylaşır: ana notun başlıkları önce kimlik alır, `[[#X]]` onlara
    gider; gömülü notun aynı adlı başlığı `-2` olur."""
    doc = state.env.get("doc") if isinstance(state.env, dict) else None
    seen: set[str] = doc.slugs if doc is not None else set()
    for idx, token in enumerate(state.tokens):
        if token.type != "heading_open":
            continue
        inline_token = state.tokens[idx + 1]
        title = "".join(
            child.content
            for child in (inline_token.children or [])
            if child.type in ("text", "code_inline")
        )
        token.attrSet("id", _unique_slug(slugify(title), seen))


@dataclass
class Heading:
    level: int
    id: str
    html: str  # satır içi biçimlendirme dahil (formül, kalın...)
    text: str  # düz metin (PDF yer imi / eşleştirme için)
    line: int
    embedded: bool = False  # gömülü nottan (içindekilere girmez)


@dataclass
class ParsedMarkdown:
    body_html: str
    front_matter: dict
    headings: list[Heading]  # yalnız ana notun başlıkları
    warnings: list[str] = field(default_factory=list)
    title: str | None = None
    # Belge sırasıyla bütün başlıklar (gömülüler dahil): tarayıcının PDF yer imleri bunlardır.
    outline: list[Heading] = field(default_factory=list)


@dataclass
class _DocState:
    """Bir belgenin bütün (iç içe) ayrıştırmalarının ortak durumu."""

    embeds: int = 0  # not gömme denemeleri
    embed_chars: int = 0  # gömülen metinlerin toplamı
    texts: dict[Path, str | None] = field(default_factory=dict)  # okunmuş not (None: çok büyük)
    slugs: set[str] = field(default_factory=set)
    outline: list[Heading] = field(default_factory=list)


class AssetResolver:
    """Resim ve gömülü not yollarını çözer: önce ekler, sonra not klasörü, sonra Obsidian kasası.

    `resolve()` yalnızca resim uzantılarını, `resolve_note()` yalnızca Markdown uzantılarını
    (`.md`, `.markdown`) çözer. `confine=True` iken (arayüzden gelen, güvenilmeyen not)
    not klasörü ve kasa dışına çıkılamaz: `C:/...`, `../..`, UNC (`\\\\`, `//`), sembolik bağlar
    dosya sistemi çağrısından önce sözdizimsel olarak ve sonrasında kök kontrolüyle reddedilir.
    Gömülen not ise her modda (komut satırında da) not klasörü ve kasa içinde kalır.
    """

    def __init__(self, base_dir: Path, vault: Path | None = None,
                 attachments: dict[str, Path] | None = None, *, confine: bool = False,
                 _allowed_roots: list[Path] | None = None,
                 _index: dict[str, Path] | None = None) -> None:
        self.base_dir = base_dir
        self.vault = vault
        self.confine = confine
        # Arayüzden notla birlikte yüklenen dosyalar: ad (küçük harf) → yol
        self.attachments = {k.lower(): v for k, v in (attachments or {}).items()}
        self._allowed_roots = _allowed_roots
        self._index: dict[str, Path] | None = _index

    def _roots(self) -> list[Path]:
        if self._allowed_roots is not None:
            return self._allowed_roots
        return [self.base_dir, *([self.vault] if self.vault else [])]

    def for_dir(self, base_dir: Path) -> AssetResolver:
        """Gömülü not için alt çözücü: orijinal hapis köklerini ve kasa dizinini korur."""
        child = AssetResolver(
            base_dir,
            self.vault,
            confine=self.confine,
            _allowed_roots=self._roots(),
            _index=self._index,
        )
        child.attachments = self.attachments
        return child

    def _is_unsafe_path(self, raw: str) -> bool:
        """Dosya sistemine dokunmadan önce sözdizimsel yol güvenliği kontrolü."""
        if not raw or "\x00" in raw:
            return True
        # UNC / ağ yolları her modda (confine=False dahil) reddedilir: SMB/NTLM sızıntısı önlenir.
        # Karışık (`\/sunucu`, `/\sunucu`) ve `\\?\UNC\` biçimleri de (safepath).
        if is_network_path(raw):
            return True
        if self.confine:
            if raw.startswith(("/", "\\")) or _DRIVE_PREFIX.match(raw):
                return True
            parts = [p for p in re.split(r"[/\\]+", raw) if p]
            if ".." in parts:
                return True
            if PureWindowsPath(raw).is_absolute() or PurePosixPath(raw).is_absolute():
                return True
        return False

    def _allowed(self, path: Path) -> bool:
        if not self.confine:
            return True
        return self._within_roots(path)

    def _within_roots(self, path: Path) -> bool:
        return any(path.is_relative_to(root.resolve()) for root in self._roots())

    def _vault_index(self) -> dict[str, Path]:
        if self._index is None:
            self._index = {}
            if self.vault and self.vault.is_dir():
                for root, dirs, files in os.walk(self.vault):
                    dirs[:] = [d for d in dirs if d not in _IGNORED_DIRS]
                    for f in files:
                        self._index.setdefault(f.lower(), Path(root) / f)
        return self._index

    def resolve(self, name: str) -> Path | None:
        name = unquote(name.strip())
        if not name or self._is_unsafe_path(name) or Path(name).suffix.lower() not in IMAGE_EXTS:
            return None
        # `![](//sunucu/pay/a.png)`, `![[\\sunucu\pay\a.png]]`: `base_dir / name` UNC yolu olur ve
        # `is_file()` daha `_allowed` denetiminden önce SMB bağlantısı açıp NTLMv2 özetini
        # gönderirdi (GUVENLIK_DENETIM_RAPORU.md, G-04). Kasa ağ paylaşımındaysa göreli adlar
        # yine çözülür; yalnız belgenin kendisinin yazdığı ağ yolu reddedilir.
        if is_network_path(name):
            return None
        if attached := self.attachments.get(Path(name).name.lower()):
            return attached
        candidates = [self.base_dir / name]
        if self.vault:
            candidates.append(self.vault / name)
        for c in candidates:
            if c.is_file() and self._allowed(c.resolve()):
                return c.resolve()
        found = self._vault_index().get(Path(name).name.lower())
        if found and self._allowed(found.resolve()):
            return found.resolve()
        return None

    def resolve_note(self, name: str) -> Path | None:
        """Gömülecek Markdown notunu güvenli biçimde çözer (yalnızca `.md` / `.markdown`).

        Her modda: ad dosya sistemine verilmeden önce `safe_relative` ile denetlenir (mutlak,
        sürücülü, UNC ya da karışık eğik çizgili yol, `..`, `:` (NTFS akışı), aygıt adı, `~`,
        denetim karakteri reddedilir); bulunan not not klasörü ya da kasa içinde olmalıdır.
        Komut satırında da: belge diskteki başka bir notu PDF'e taşıyamaz. Ekler (arayüzden
        notla birlikte yüklenenler) adıyla eşleşir."""
        name = unquote(name.strip())
        if not name or is_network_path(name):
            return None
        suffix = PurePosixPath(name.replace("\\", "/")).suffix.lower()
        if suffix in NOTE_EXTS:
            candidate_names = [name]
        elif suffix == "":
            candidate_names = [f"{name}.md", f"{name}.markdown"]
        else:
            return None

        for cand_name in candidate_names:
            rel = safe_relative(self.base_dir, cand_name)
            if rel is None:
                return None
            leaf = rel.name.lower()
            if (attached := self.attachments.get(leaf)) and attached.is_file():
                return attached
            candidates = [rel]
            if self.vault and (in_vault := safe_relative(self.vault, cand_name)) is not None:
                candidates.append(in_vault)
            for c in candidates:
                if c.is_file():
                    resolved = c.resolve()
                    if resolved.suffix.lower() in NOTE_EXTS and self._within_roots(resolved):
                        return resolved
            found = self._vault_index().get(leaf)
            if found and found.is_file():
                resolved = found.resolve()
                if resolved.suffix.lower() in NOTE_EXTS and self._within_roots(resolved):
                    return resolved
        return None


def is_remote(src: str) -> bool:
    return urlparse(src).scheme in ("http", "https", "ftp")


def _size_style(alias: str | None) -> tuple[str, str]:
    """Obsidian `|300` veya `|300x200` boyutu; aksi hâlde alias alt metindir."""
    if alias and (m := re.fullmatch(r"\s*(\d+)(?:x(\d+))?\s*", alias)):
        style = f"width:{m.group(1)}px"
        if m.group(2):
            style += f";height:{m.group(2)}px;object-fit:contain"
        return style, ""
    return "", alias or ""


def _strip_front_matter(text: str) -> str:
    """Notun başındaki YAML ön bilgisini (--- ... ---) soyar."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return text
    for idx in range(1, len(lines)):
        if lines[idx].strip() in ("---", "..."):
            return "".join(lines[idx + 1 :])
    return text


def _heading_key(text: str) -> str:
    """Başlık eşleştirmesi için satır içi formül ve biçim işaretlerini temizleyip slug üretir."""
    cleaned = _INLINE_MATH.sub("", text)
    cleaned = re.sub(r"[`*_~]", "", cleaned)
    return slugify(cleaned)


def _atx_heading(line: str) -> tuple[int, str] | None:
    """ATX başlığı ise (seviye, metin); kapanış `#`'leri CommonMark'taki gibi atılır
    (`## C#` → `C#`, `## Başlık ##` → `Başlık`)."""
    line = line.rstrip("\r\n")
    if len(line) > MAX_HEADING_LINE:
        return None
    m = _ATX_HEADING.match(line)
    if not m:
        return None
    title = line[m.end():].strip(" \t")
    closed = title.rstrip("#")
    if closed != title and (not closed or closed[-1] in " \t"):
        title = closed.rstrip(" \t")
    return len(m.group(1)), title


def _extract_heading_section(text: str, heading: str) -> str | None:
    """Markdown metninden belirtilen başlık ve alt-başlıklarını (aynı veya daha yüksek
    seviyedeki sonraki başlığa kadar) çıkarır. Bulunamazsa None döner."""
    wanted_raw = heading_tail(heading)
    if not wanted_raw.rstrip("#"):
        return None
    # Latin olmayan başlıklar ortak "baslik" kimliğine düşer: onlar yalnız metinle eşleşir.
    wanted_slug = _heading_key(wanted_raw) if _heading_key(wanted_raw + "x") != "x" else None
    wanted_fold = wanted_raw.casefold()

    lines = text.splitlines(keepends=True)
    fence: str | None = None
    start_idx: int | None = None
    start_level = 0
    end_idx = len(lines)

    for idx, line in enumerate(lines):
        fm = _FENCE_RE.match(line)
        if fence is None and fm:
            fence = fm.group(1)
            continue
        if (
            fence is not None
            and fm
            and fm.group(1)[0] == fence[0]
            and len(fm.group(1)) >= len(fence)
            and not line.strip()[len(fm.group(1)) :].strip()
        ):
            fence = None
            continue
        if fence is not None:
            continue

        hm = _atx_heading(line)
        if hm is None:
            continue
        level, title = hm
        if start_idx is None:
            if title.casefold() == wanted_fold or (
                wanted_slug is not None and _heading_key(title) == wanted_slug
            ):
                start_idx = idx
                start_level = level
        elif level <= start_level:
            end_idx = idx
            break

    if start_idx is None:
        return None
    return "".join(lines[start_idx:end_idx])


def _embed_notice(env: dict, warning: str, shown: str, label: str) -> str:
    """Gömmenin yerine kısa bir not koyar ve uyarıyı ekler."""
    env["warnings"].append(warning)
    return f'<span class="embed-note">{shown}: {html.escape(label)}</span>'


def _read_note(path: Path, doc: _DocState, env: dict, label: str) -> str | None:
    """Notun metni (belge içinde önbellekli). Okuma, kalan bütçeyle sınırlıdır: büyük dosya
    tümüyle belleğe alınmaz. Okunamaz ya da çok büyükse None (uyarı eklenir)."""
    if path in doc.texts:
        cached = doc.texts[path]
        if cached is None:
            env["warnings"].append(f"Gömülü not çok büyük, atlandı: ![[{label}]]")
        return cached
    limit = MAX_EMBED_CHARS - doc.embed_chars
    try:
        with path.open("rb") as f:
            raw = f.read(limit + 1)
    except OSError as exc:
        # Cihaza giden uyarı: notun yazdığı ad ve hata nedeni; bilgisayarın yolu değil (K10).
        env["warnings"].append(
            f"Gömülü not okunamadı: ![[{label}]] ({exc.strerror or type(exc).__name__})")
        return None
    if len(raw) > limit:
        doc.texts[path] = None
        env["warnings"].append(f"Gömülü not çok büyük, atlandı: ![[{label}]]")
        return None
    text, enc_note = decode_text(raw, path.name)
    if enc_note:
        env["warnings"].append(enc_note)
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    doc.texts[path] = text = _strip_front_matter(text)
    return text


def _render_embed(target: str, alias: str | None, env: dict) -> str:
    resolver: AssetResolver = env["resolver"]
    name, has_hash, heading = target.partition("#")
    name = name.strip()
    ext = Path(name).suffix.lower() if name else ""
    if ext in IMAGE_EXTS:
        path = resolver.resolve(name)
        if path is None:
            env["warnings"].append(f"Resim bulunamadı: {name}")
            return f'<span class="missing">Resim bulunamadı: {html.escape(name)}</span>'
        style, alt = _size_style(alias)
        style_attr = f' style="{style}"' if style else ""
        src = html.escape(env["url_for"](path))
        return (f'<img src="{src}" alt="{html.escape(alt or Path(name).stem)}"'
                f"{style_attr}>")

    label = alias or target
    if ext and ext not in NOTE_EXTS:
        return _embed_notice(env, f"Dosya gömme desteklenmiyor: ![[{target}]]", "Gömülü", label)

    section_name = heading.strip() if has_hash else ""
    if not name and not section_name:
        return _embed_notice(env, f"Gömülü not bulunamadı: ![[{target}]]", "Not bulunamadı",
                             label)
    if env.get("heading_pass"):
        # Başlığın düz metni çıkarılırken gömme yapılmaz (gövdede yine çizilir).
        return f'<span class="embed-note">{html.escape(label)}</span>'

    doc: _DocState = env["doc"]
    # Her deneme sayılır: bulunamayan not da dosya sistemine dokunur.
    if doc.embeds >= MAX_EMBEDS:
        return _embed_notice(
            env, f"Bir belgede en çok {MAX_EMBEDS} not gömülebilir; fazlası atlandı.",
            "Gömme sınırı aşıldı", label)
    doc.embeds += 1

    seen: frozenset = env.get("embed_seen", frozenset())
    depth: int = env.get("embed_depth", 0)
    if name:
        note_path = resolver.resolve_note(name)
        if note_path is None:
            return _embed_notice(env, f"Gömülü not bulunamadı: ![[{target}]]",
                                 "Not bulunamadı", label)
        resolved = note_path.resolve()
        key: object = resolved
        sub_resolver = resolver.for_dir(resolved.parent)
    else:
        # `![[#Başlık]]`: aynı notun bölümü. Döngü anahtarı (not, başlık).
        resolved = env.get("note_path")
        key = (resolved, _heading_key(heading_tail(section_name)))
        sub_resolver = resolver

    if key in seen:
        return _embed_notice(env, f"Döngüsel not gömme atlandı: ![[{target}]]",
                             "Döngüsel not gömme", label)
    if depth >= MAX_EMBED_DEPTH:
        return _embed_notice(
            env, f"Not gömme derinlik sınırı ({MAX_EMBED_DEPTH}) aşıldı: ![[{target}]]",
            "Gömme derinlik sınırı aşıldı", label)

    if name:
        full_text = _read_note(resolved, doc, env, target)
        if full_text is None:
            return f'<span class="embed-note">Not okunamadı: {html.escape(label)}</span>'
    else:
        full_text = env.get("source_text") or ""

    sub_text = full_text
    if section_name:
        section = _extract_heading_section(full_text, heading)
        if section is None:
            return _embed_notice(env, f"Gömülü başlık bulunamadı: ![[{target}]]",
                                 "Başlık bulunamadı", label)
        sub_text = section

    if doc.embed_chars + len(sub_text) > MAX_EMBED_CHARS:
        return _embed_notice(env, f"Gömülü not çok büyük, atlandı: ![[{target}]]",
                             "Not çok büyük", label)
    doc.embed_chars += len(sub_text)

    sub_parsed = _parse_markdown_internal(
        sub_text,
        resolver=sub_resolver,
        breaks=env.get("breaks", True),
        url_for=env["url_for"],
        embed_depth=depth + 1,
        embed_seen=seen | {key},
        doc=doc,
        note_path=resolved,
        source_text=full_text,
    )
    env["warnings"].extend(sub_parsed.warnings)
    title_html = (
        f'<div class="embedded-note-title">{html.escape(alias)}</div>' if alias else ""
    )
    return (
        f'<section class="embedded-note" data-source="{html.escape(target)}">'
        f"{title_html}{sub_parsed.body_html}</section>"
    )


def _render_image(self, tokens, idx, options, env) -> str:
    tok = tokens[idx]
    src = tok.attrGet("src") or ""
    if src and not is_remote(src) and not src.startswith("data:"):
        path = env["resolver"].resolve(src)
        if path is None:
            env["warnings"].append(f"Resim bulunamadı: {src}")
            return f'<span class="missing">Resim bulunamadı: {html.escape(src)}</span>'
        tok.attrSet("src", env["url_for"](path))
    tok.attrs["alt"] = self.renderInlineAsText(tok.children or [], options, env)
    return self.renderToken(tokens, idx, options, env)


# Bir kez kurulur: her kod bloğunda yeniden kurmak renklendirmenin ~%20'siydi.
_CODE_FORMATTER = HtmlFormatter(nowrap=True)


def _highlight(code: str, lang: str, _attrs) -> str:
    lang = (lang or "").strip().lower()
    if lang == "mermaid":
        return f'<div class="mermaid" data-line="">{html.escape(code)}</div>\n'
    try:
        lexer = get_lexer_by_name(lang) if lang else None
    except ClassNotFound:
        lexer = None
    body = (pygments_highlight(code, lexer, _CODE_FORMATTER) if lexer
            else html.escape(code))
    cls = f' class="language-{html.escape(lang)}"' if lang else ""
    return f'<pre class="code highlight"><code{cls}>{body}</code></pre>\n'


def _render_fence(self, tokens, idx, options, env) -> str:
    tok = tokens[idx]
    info = tok.info.strip() if tok.info else ""
    lang = info.split(None, 1)[0].lower() if info else ""
    if lang == "mermaid":
        line = tok.map[0] + 1 if tok.map else ""
        return f'<div class="mermaid" data-line="{line}">{html.escape(tok.content)}</div>\n'
    return self.fence(tokens, idx, options, env)


def _math_line_rule(state: StateCore) -> None:
    """Satır içi formüllere bulundukları paragrafın satır numarasını yaz (hata raporu için)."""
    for tok in state.tokens:
        if tok.type == "inline" and tok.map and tok.children:
            for child in tok.children:
                if child.type.startswith("math_inline"):
                    child.meta["line"] = tok.map[0] + 1


# Render kuralları renderer'a bağlanır (add_render_rule); ilk parametre `self`.


def _math_inline(self, tokens, idx, options, env) -> str:
    tok = tokens[idx]
    display = tok.type == "math_inline_double"
    cls = "math-display" if display else "math-inline"
    line = tok.meta.get("line", "")
    return f'<span class="{cls}" data-line="{line}">{html.escape(tok.content)}</span>'


def _math_block(self, tokens, idx, options, env) -> str:
    tok = tokens[idx]
    line = tok.map[0] + 1 if tok.map else ""
    eqno = ""
    if tok.type == "math_block_label" and tok.info:
        eqno = f'<span class="eqno">({html.escape(tok.info)})</span>'
    return (f'<div class="math-display" data-line="{line}">{html.escape(tok.content)}</div>'
            f"{eqno}\n")


def _wrap_labeled(self, tokens, idx, options, env) -> str:
    return f'<div class="equation">{_math_block(self, tokens, idx, options, env)}</div>\n'


def build_markdown(breaks: bool = True) -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": True, "breaks": breaks, "highlight": _highlight})
    md.enable(["table", "strikethrough"])
    md.use(front_matter_plugin)
    md.use(dollarmath_plugin, allow_space=False, allow_digits=False, double_inline=True,
           allow_labels=True)
    md.use(amsmath_plugin)
    md.use(footnote_plugin)
    md.use(tasklists_plugin)
    md.core.ruler.push("anchor", _heading_anchors_rule)
    md.use(obsidian_plugin, embed_renderer=_render_embed, slug_func=slugify)
    md.core.ruler.after("inline", "math_line", _math_line_rule)

    md.add_render_rule("math_inline", _math_inline)
    md.add_render_rule("math_inline_double", _math_inline)
    md.add_render_rule("math_block", _math_block)
    md.add_render_rule("math_block_label", _wrap_labeled)
    md.add_render_rule("amsmath", _math_block)
    md.add_render_rule("image", _render_image)
    md.add_render_rule("fence", _render_fence)
    md.add_render_rule("heading_open", _render_heading_open)
    return md


def _render_heading_open(self, tokens, idx, options, env) -> str:
    """Başlıkları çizildikleri (belge) sırasıyla toplar; gömülü notlarınkiler araya girer."""
    heading = tokens[idx].meta.get("toolia_heading")
    doc = env.get("doc") if isinstance(env, dict) else None
    if heading is not None and doc is not None:
        doc.outline.append(heading)
    return self.renderToken(tokens, idx, options, env)


def _plain_text(children) -> str:
    out = []
    for c in children or []:
        if c.type in ("text", "code_inline", "math_inline", "math_inline_double"):
            out.append(c.content)
        elif c.type == "obsidian_link":
            out.append(c.meta.get("alias") or c.meta["target"])
        elif c.children:
            out.append(_plain_text(c.children))
    return "".join(out).strip()


def _parse_markdown_internal(
    text: str,
    *,
    resolver: AssetResolver,
    breaks: bool = True,
    url_for: Callable[[Path], str] | None = None,
    embed_depth: int = 0,
    embed_seen: frozenset = frozenset(),
    doc: _DocState | None = None,
    note_path: Path | None = None,
    source_text: str | None = None,
) -> ParsedMarkdown:
    """`doc` bütün gömülü ayrıştırmalarda ortaktır (bütçe, önbellek, başlık kimlikleri).
    `source_text`: `![[#Başlık]]` için bu notun tam metni (gömülen bölüm değil)."""
    md = build_markdown(breaks)
    doc = doc if doc is not None else _DocState()
    # Windows (CRLF) ve eski Mac (CR) satır sonları: satır sonu düzenli ifadeleri \n bekler.
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    env: dict = {
        "warnings": [],
        "resolver": resolver,
        "url_for": url_for or (lambda p: p.as_uri()),
        "breaks": breaks,
        "embed_depth": embed_depth,
        "embed_seen": embed_seen,
        "doc": doc,
        "note_path": note_path,
        "source_text": source_text if source_text is not None else _strip_front_matter(text),
    }
    tokens = md.parse(preprocess(text), env)

    front: dict = {}
    if tokens and tokens[0].type == "front_matter":
        try:
            loaded = yaml.safe_load(tokens[0].content) or {}
            front = loaded if isinstance(loaded, dict) else {}
        except yaml.YAMLError as e:
            env["warnings"].append(f"Ön bilgi (YAML) okunamadı: {e}")

    headings: list[Heading] = []
    env["heading_pass"] = True
    for i, tok in enumerate(tokens):
        if tok.type == "heading_open":
            inline = tokens[i + 1]
            heading = Heading(
                level=int(tok.tag[1]),
                id=tok.attrGet("id") or "",
                html=sanitize_html(
                    md.renderer.renderInline(inline.children or [], md.options, env)
                ),
                text=_plain_text(inline.children),
                line=(tok.map[0] + 1) if tok.map else 0,
                embedded=embed_depth > 0,
            )
            tok.meta["toolia_heading"] = heading
            headings.append(heading)
    env["heading_pass"] = False

    body = sanitize_html(md.renderer.render(tokens, md.options, env))
    title = front.get("title") or front.get("baslik") or front.get("başlık")
    if not title and headings and headings[0].level == 1:
        title = headings[0].text
    # Aynı uyarı birden çok kez çıkmasın, sıra korunsun.
    warnings = list(dict.fromkeys(env["warnings"]))
    return ParsedMarkdown(body, front, headings, warnings, str(title) if title else None,
                          outline=doc.outline)


def parse_markdown(
    text: str,
    *,
    base_dir: Path,
    vault: Path | None = None,
    breaks: bool = True,
    url_for: Callable[[Path], str] | None = None,
    attachments: dict[str, Path] | None = None,
    confine: bool = False,
    source_path: Path | None = None,
) -> ParsedMarkdown:
    """`breaks=True` Obsidian varsayılanıdır: tek satır sonu da satır kırar.

    `url_for` yerel resim yolunu HTML'de kullanılacak adrese çevirir. Baskıda file:// adresi,
    tarayıcı önizlemesinde sunucunun verdiği geçici adres kullanılır. `confine` için bkz.
    `AssetResolver`.
    """
    note_path = source_path.resolve() if source_path is not None else None
    seen = frozenset([note_path]) if note_path is not None else frozenset()
    resolver = AssetResolver(base_dir, vault, attachments, confine=confine)
    return _parse_markdown_internal(
        text,
        resolver=resolver,
        breaks=breaks,
        url_for=url_for,
        embed_depth=0,
        embed_seen=seen,
        note_path=note_path,
    )


def pygments_css() -> str:
    return HtmlFormatter(style="friendly").get_style_defs(".highlight")
