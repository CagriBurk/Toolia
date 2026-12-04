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
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.parse import unquote, urlparse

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
    obsidian_plugin,
    preprocess,
)
from toolia.core.textio import decode_text
from toolia.safepath import is_network_path

_TR_ASCII = str.maketrans("çğıöşüÇĞİÖŞÜâîûÂÎÛ", "cgiosuCGIOSUaiuAIU")
_IGNORED_DIRS = {".obsidian", ".trash", ".git", "node_modules"}
MAX_EMBED_DEPTH = 3
_DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_ATX_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")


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
    """Başlıklara tekil `id` atar; yinelenenlere `-2`, `-3` ekler."""
    seen: set[str] = set()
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


@dataclass
class ParsedMarkdown:
    body_html: str
    front_matter: dict
    headings: list[Heading]
    warnings: list[str] = field(default_factory=list)
    title: str | None = None


class AssetResolver:
    """Resim ve gömülü not yollarını çözer: önce ekler, sonra not klasörü, sonra Obsidian kasası.

    `resolve()` yalnızca resim uzantılarını, `resolve_note()` yalnızca Markdown uzantılarını
    (`.md`, `.markdown`) çözer. `confine=True` iken (arayüzden gelen, güvenilmeyen not)
    not klasörü ve kasa dışına çıkılamaz: `C:/...`, `../..`, UNC (`\\\\`, `//`), sembolik bağlar
    dosya sistemi çağrısından önce sözdizimsel olarak ve sonrasında kök kontrolüyle reddedilir.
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
        if raw.startswith(("\\\\", "//")):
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
        """Gömülecek Markdown notunu güvenli biçimde çözer (yalnızca `.md` / `.markdown`)."""
        name = unquote(name.strip())
        if not name or self._is_unsafe_path(name):
            return None
        suffix = Path(name).suffix.lower()
        if suffix in NOTE_EXTS:
            candidate_names = [name]
        elif suffix == "":
            candidate_names = [f"{name}.md", f"{name}.markdown"]
        else:
            return None

        for cand_name in candidate_names:
            leaf = Path(cand_name).name.lower()
            if (attached := self.attachments.get(leaf)) and attached.is_file():
                return attached
            rel = cand_name.replace("\\", "/")
            candidates = [self.base_dir / rel]
            if self.vault:
                candidates.append(self.vault / rel)
            for c in candidates:
                if c.is_file():
                    resolved = c.resolve()
                    if resolved.suffix.lower() in NOTE_EXTS and self._allowed(resolved):
                        return resolved
            found = self._vault_index().get(leaf)
            if found and found.is_file():
                resolved = found.resolve()
                if resolved.suffix.lower() in NOTE_EXTS and self._allowed(resolved):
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
    cleaned = re.sub(r"\$+[^$]+\$+", "", text)
    cleaned = re.sub(r"[`*_~]", "", cleaned)
    return slugify(cleaned)


def _extract_heading_section(text: str, heading: str) -> str | None:
    """Markdown metninden belirtilen başlık ve alt-başlıklarını (aynı veya daha yüksek
    seviyedeki sonraki başlığa kadar) çıkarır. Bulunamazsa None döner."""
    wanted_raw = heading.rsplit("#", 1)[-1].strip()
    if not wanted_raw:
        return None
    wanted_slug = _heading_key(wanted_raw)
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

        hm = _ATX_HEADING.match(line)
        if not hm:
            continue
        level = len(hm.group(1))
        title = hm.group(2).strip()
        if start_idx is None:
            if title.casefold() == wanted_fold or _heading_key(title) == wanted_slug:
                start_idx = idx
                start_level = level
        elif level <= start_level:
            end_idx = idx
            break

    if start_idx is None:
        return None
    return "".join(lines[start_idx:end_idx])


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

    if ext and ext not in NOTE_EXTS:
        env["warnings"].append(f"Dosya gömme desteklenmiyor: ![[{target}]]")
        return f'<span class="embed-note">Gömülü: {html.escape(alias or target)}</span>'

    if not name:
        env["warnings"].append(f"Gömülü not bulunamadı: ![[{target}]]")
        return f'<span class="embed-note">Not bulunamadı: {html.escape(alias or target)}</span>'

    note_path = resolver.resolve_note(name)
    if note_path is None:
        env["warnings"].append(f"Gömülü not bulunamadı: ![[{target}]]")
        return f'<span class="embed-note">Not bulunamadı: {html.escape(alias or target)}</span>'

    resolved = note_path.resolve()
    seen: frozenset[Path] = env.get("embed_seen", frozenset())
    if resolved in seen:
        env["warnings"].append(f"Döngüsel not gömme atlandı: ![[{target}]]")
        return (
            f'<span class="embed-note">Döngüsel not gömme: '
            f"{html.escape(alias or target)}</span>"
        )

    depth: int = env.get("embed_depth", 0)
    if depth >= MAX_EMBED_DEPTH:
        env["warnings"].append(
            f"Not gömme derinlik sınırı ({MAX_EMBED_DEPTH}) aşıldı: ![[{target}]]"
        )
        return (
            f'<span class="embed-note">Gömme derinlik sınırı aşıldı: '
            f"{html.escape(alias or target)}</span>"
        )

    try:
        raw_bytes = resolved.read_bytes()
    except OSError as exc:
        env["warnings"].append(f"Gömülü not okunamadı ({target}): {exc}")
        return f'<span class="embed-note">Not okunamadı: {html.escape(alias or target)}</span>'

    sub_text, enc_note = decode_text(raw_bytes, resolved.name)
    if enc_note:
        env["warnings"].append(enc_note)
    sub_text = sub_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    sub_text = _strip_front_matter(sub_text)

    if has_hash and heading.strip():
        section = _extract_heading_section(sub_text, heading)
        if section is None:
            env["warnings"].append(f"Gömülü başlık bulunamadı: ![[{target}]]")
            return (
                f'<span class="embed-note">Başlık bulunamadı: '
                f"{html.escape(alias or target)}</span>"
            )
        sub_text = section

    sub_parsed = _parse_markdown_internal(
        sub_text,
        resolver=resolver.for_dir(resolved.parent),
        breaks=env.get("breaks", True),
        url_for=env["url_for"],
        embed_depth=depth + 1,
        embed_seen=seen | {resolved},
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


def _highlight(code: str, lang: str, _attrs) -> str:
    lang = (lang or "").strip().lower()
    if lang == "mermaid":
        return f'<div class="mermaid" data-line="">{html.escape(code)}</div>\n'
    try:
        lexer = get_lexer_by_name(lang) if lang else None
    except ClassNotFound:
        lexer = None
    body = (pygments_highlight(code, lexer, HtmlFormatter(nowrap=True)) if lexer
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
    return md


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
    embed_seen: frozenset[Path] = frozenset(),
) -> ParsedMarkdown:
    md = build_markdown(breaks)
    env: dict = {
        "warnings": [],
        "resolver": resolver,
        "url_for": url_for or (lambda p: p.as_uri()),
        "breaks": breaks,
        "embed_depth": embed_depth,
        "embed_seen": embed_seen,
    }
    # Windows (CRLF) ve eski Mac (CR) satır sonları: satır sonu düzenli ifadeleri \n bekler.
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    tokens = md.parse(preprocess(text), env)

    front: dict = {}
    if tokens and tokens[0].type == "front_matter":
        try:
            loaded = yaml.safe_load(tokens[0].content) or {}
            front = loaded if isinstance(loaded, dict) else {}
        except yaml.YAMLError as e:
            env["warnings"].append(f"Ön bilgi (YAML) okunamadı: {e}")

    headings: list[Heading] = []
    for i, tok in enumerate(tokens):
        if tok.type == "heading_open":
            inline = tokens[i + 1]
            headings.append(Heading(
                level=int(tok.tag[1]),
                id=tok.attrGet("id") or "",
                html=md.renderer.renderInline(inline.children or [], md.options, env),
                text=_plain_text(inline.children),
                line=(tok.map[0] + 1) if tok.map else 0,
            ))

    body = md.renderer.render(tokens, md.options, env)
    title = front.get("title") or front.get("baslik") or front.get("başlık")
    if not title and headings and headings[0].level == 1:
        title = headings[0].text
    # Aynı uyarı birden çok kez çıkmasın, sıra korunsun.
    warnings = list(dict.fromkeys(env["warnings"]))
    return ParsedMarkdown(body, front, headings, warnings, str(title) if title else None)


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
    seen = frozenset([source_path.resolve()]) if source_path is not None else frozenset()
    resolver = AssetResolver(base_dir, vault, attachments, confine=confine)
    return _parse_markdown_internal(
        text,
        resolver=resolver,
        breaks=breaks,
        url_for=url_for,
        embed_depth=0,
        embed_seen=seen,
    )


def pygments_css() -> str:
    return HtmlFormatter(style="friendly").get_style_defs(".highlight")
