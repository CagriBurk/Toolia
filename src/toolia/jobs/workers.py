"""İş türlerinin gerçek işi. Çekirdek fonksiyonları depo dosyalarıyla çağırır.

Her çalışan: geçici klasöre (kısa yol) yazar, sonuçları depoya ekler, `WorkResult` döndürür.
"""

from __future__ import annotations

import contextlib
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from toolia import access, engines, proc, tempdirs
from toolia.convert.markdown.render import BrowserNotFoundError
from toolia.core import compress as compresslib
from toolia.core import content, images, pages, security
from toolia.core import layout as layoutlib
from toolia.core.pdfio import base_name, safe_filename, split_ext, strip_ext
from toolia.errors import MAX_TEXT_BYTES, EncryptedPdfError, TooliaError, UnsupportedFileError
from toolia.storage import FileMeta

Report = Callable[[float, str], None]


@dataclass
class WorkResult:
    outputs: list[FileMeta]
    warnings: list[str] = field(default_factory=list)


STEM_MAX = 56  # çıktı adındaki kaynak adı: "_duzenlenmis", "_01-05" gibi ekler kesilmesin


def _title(meta: FileMeta) -> str:
    """Yer imi başlığı: kısaltılmamış ad (uzantısız)."""
    return split_ext(meta.name)[0]


def _stem(meta: FileMeta) -> str:
    return safe_filename(split_ext(meta.name)[0], fallback="belge", max_len=STEM_MAX)


def _out_name(requested: str | None, default: str, ext: str = ".pdf") -> str:
    """Çıktı adı. İstenen addan yalnızca kendi uzantısı atılır ("Rapor v1.2" kısalmaz)."""
    stem = strip_ext(Path(requested).name, ext) if requested else default
    return safe_filename(stem, fallback="cikti") + ext


def _require(store, file_id: str, kind: str) -> tuple[FileMeta, Path]:
    meta = store.get(file_id)
    if meta.kind != kind:
        raise UnsupportedFileError(Path(meta.name), {"pdf": "PDF", "image": "resim",
                                                     "markdown": "Markdown"}.get(kind, kind))
    return meta, store.path(file_id)


def _protect(store, req, file_id: str, out: Path) -> list[str]:
    """Şifreli kaynaktan tek çıktı üretilince şifresi çıktıda da korunur; düzenleme bir dosyanın
    şifresini sessizce kaldırmamalı. Şifreyi yalnızca açıkça "Şifre kaldır" kaldırır."""
    password = req.passwords.get(file_id)
    if not store.get(file_id).encrypted and not password:
        return []
    return security.keep_encryption(store.path(file_id), out, password)


def _unprotected_warning(metas: list[FileMeta], protected_id: str | None = None) -> list[str]:
    """Birden çok kaynaklı çıktıda tek bir şifre seçilemez: şifresiz kaldığı açıkça söylenir."""
    names = [m.name for m in metas if m.encrypted and m.id != protected_id]
    if not names:
        return []
    return [f"Şifreli kaynak ({', '.join(names)}) kullanıldı; bu kaynağın şifresi çıktıya "
            "taşınmadı. Gerekirse Güvenlik ve Bakım → Şifrele ile şifrele."]


def run(manager, req, report: Report, job_id: str) -> WorkResult:
    fn = {
        "compose": compose,
        "merge": merge,
        "split": split,
        "images_to_pdf": images_to_pdf,
        "pdf_to_images": pdf_to_images,
        "pdf_to_word": pdf_to_word,
        "pdf_to_excel": pdf_to_excel,
        "pdf_to_md": pdf_to_md,
        "md_to_pdf": md_to_pdf,
        "office_to_pdf": office_to_pdf,
        "apply": apply,
        "compress": compress,
        "ocr": ocr,
        "layout": layout,
        "encrypt": encrypt,
        "decrypt": decrypt,
        "clean_metadata": clean_metadata,
        "repair": repair,
        "convert": convert,
        "install_engine": install_engine,
        "tex_to_pdf": tex_to_pdf,
        "pipeline": pipeline,
    }[req.type]
    with tempdirs.temp_dir(prefix="pa-is-") as tmp:
        try:
            return fn(manager.store, manager.settings, req, report, Path(tmp), job_id)
        except TooliaError as e:
            raise with_display_name(e, manager.store) from e


def with_display_name(e: TooliaError, store) -> TooliaError:
    """Hata mesajındaki depo içi adı ('v2.pdf') kullanıcının gördüğü adla değiştirir."""
    path = getattr(e, "path", None)
    if not isinstance(path, Path) or path.parent.parent != store.root:
        return e
    try:
        name = store.get(path.parent.name).name
    except TooliaError:
        return e
    if isinstance(e, EncryptedPdfError):
        return EncryptedPdfError(Path(name), e.wrong_password)
    return TooliaError(str(e).replace(f"'{path.name}'", f"'{name}'"), code=e.code)


def compose(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    order: list[str] = []
    for item in req.items:
        if item.file and item.file not in order:
            order.append(item.file)
    metas, paths = [], []
    for fid in order:
        meta, path = _require(store, fid, "pdf")
        metas.append(meta)
        paths.append(path)
    index = {fid: i for i, fid in enumerate(order)}
    manifest = [
        pages.BlankPage(item.width, item.height) if item.blank
        else pages.PageRef(index[item.file], item.page, item.rotate)
        for item in req.items
    ]
    report(0.2, "Sayfalar diziliyor")
    out = tmp / "cikti.pdf"
    # Her parçadan sonra ilerleme: iptal büyük belgede de beklemeden etkili olur.
    pages.compose(paths, manifest, out, passwords=[req.passwords.get(f) for f in order],
                  keep_bookmarks=req.keep_bookmarks, bookmark_titles=[_title(m) for m in metas],
                  on_progress=lambda f: report(0.2 + 0.65 * f, "Sayfalar diziliyor"))
    report(0.9, "Kaydediliyor")
    if req.target == "version":
        notes = _protect(store, req, req.base_file, out)
        notes += _unprotected_warning(metas, req.base_file)
        return WorkResult([store.new_version(req.base_file, out, "Sayfa düzenleme")], notes)
    if len(metas) == 1:
        notes = _protect(store, req, metas[0].id, out)
    else:
        notes = _unprotected_warning(metas)
    base = _stem(metas[0]) if metas else "belge"
    name = _out_name(req.name, f"{base}_duzenlenmis")
    return WorkResult([store.add_file(out, name, job_id=job_id)], notes)


def merge(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    metas, paths = zip(*(_require(store, f, "pdf") for f in req.files), strict=True)
    report(0.2, "Birleştiriliyor")
    out = tmp / "birlesik.pdf"
    pages.merge(list(paths), out, passwords=[req.passwords.get(f) for f in req.files],
                bookmark_per_file=req.bookmark_per_file,
                bookmark_titles=[_title(m) for m in metas])
    name = _out_name(req.name, f"{_stem(metas[0])}_birlesik")
    return WorkResult([store.add_file(out, name, job_id=job_id)],
                      _unprotected_warning(list(metas)))


def split(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    meta, path = _require(store, req.file, "pdf")
    report(0.1, "Bölünüyor")
    parts = pages.split(path, tmp / "parcalar", mode=req.mode, every=req.every, spec=req.spec,
                        password=req.passwords.get(req.file), name_stem=_stem(meta))
    outputs, notes = [], []
    for i, part in enumerate(parts, start=1):
        notes += _protect(store, req, req.file, part)
        outputs.append(store.add_file(part, part.name, job_id=job_id))
        report(0.1 + 0.9 * i / len(parts), f"{i}/{len(parts)} parça")
    return WorkResult(outputs, list(dict.fromkeys(notes)))


def images_to_pdf(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    metas, paths = zip(*(_require(store, f, "image") for f in req.files), strict=True)
    out = tmp / "resimler.pdf"
    images.images_to_pdf(list(paths), out, page_size=req.page_size,
                         orientation=req.orientation, margin_mm=req.margin_mm,
                         on_progress=report)
    name = _out_name(req.name, _stem(metas[0]) if len(metas) == 1 else "resimler")
    return WorkResult([store.add_file(out, name, job_id=job_id)])


def pdf_to_images(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    meta, path = _require(store, req.file, "pdf")
    report(0.1, "Sayfalar çiziliyor")
    files = images.pdf_to_images(path, tmp / "resimler", dpi=req.dpi, fmt=req.fmt,
                                 spec=req.spec, password=req.passwords.get(req.file),
                                 name_stem=_stem(meta))
    outputs = []
    for i, f in enumerate(files, start=1):
        outputs.append(store.add_file(f, f.name, job_id=job_id))
        report(0.1 + 0.9 * i / len(files), f"{i}/{len(files)} sayfa")
    notes = ["Kaynak PDF şifreli ama resim dosyaları şifre taşımaz."] if meta.encrypted else []
    return WorkResult(outputs, notes)


_NO_PASSWORD_NOTE = "Kaynak PDF şifreli ama {} dosyası şifre taşımaz."  # noqa: S105 — ileti


def pdf_to_word(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    from toolia.convert.to_word import pdf_to_word as convert

    meta, path = _require(store, req.file, "pdf")
    out = tmp / "cikti.docx"
    r = convert(path, out, spec=req.spec, password=req.passwords.get(req.file),
                on_progress=report)
    notes = [_NO_PASSWORD_NOTE.format("Word")] if meta.encrypted else []
    return WorkResult([store.add_file(r.output, _out_name(None, _stem(meta), ".docx"),
                                      job_id=job_id)], r.warnings + notes)


def pdf_to_excel(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    from toolia.convert.to_excel import pdf_to_excel as convert

    meta, path = _require(store, req.file, "pdf")
    out = tmp / "cikti.xlsx"
    r = convert(path, out, spec=req.spec, layout=req.layout, numbers=req.numbers,
                password=req.passwords.get(req.file), on_progress=report)
    summary = f"{r.pages_with_tables} sayfada {r.table_count} tablo bulundu."
    notes = [_NO_PASSWORD_NOTE.format("Excel")] if meta.encrypted else []
    return WorkResult([store.add_file(r.output, _out_name(None, _stem(meta), ".xlsx"),
                                      job_id=job_id)], [summary, *r.warnings, *notes])


def pdf_to_md(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    from toolia.convert.to_markdown import pdf_to_markdown as convert

    meta, path = _require(store, req.file, "pdf")
    stem = _stem(meta)
    # Sonuç .md ya da (görselliyse) .zip olur: istenen addan ikisi de atılır, çift uzantı olmaz.
    out_stem = stem
    if req.name:
        asked = strip_ext(strip_ext(Path(req.name).name, ".zip"), ".md")
        out_stem = safe_filename(asked, fallback=stem, max_len=STEM_MAX)
    out = tmp / f"{out_stem}.md"
    pw = req.password or req.passwords.get(req.file)
    r = convert(
        path,
        out,
        spec=req.pages,
        extract_images=req.extract_images,
        password=pw,
        on_progress=report,
    )
    name = out_stem + (".zip" if r.is_zip else ".md")
    notes = [_NO_PASSWORD_NOTE.format("Markdown")] if meta.encrypted else []
    return WorkResult(
        [store.add_file(r.output, name, job_id=job_id, move=True)],
        r.warnings + notes,
    )


def md_to_pdf(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    from toolia.convert.markdown import MarkdownPrinter, MdOptions
    from toolia.core.textio import decode_text

    work = tmp / "md"
    work.mkdir()
    notes: list[str] = []
    if req.file:
        meta = store.get(req.file)
        if meta.kind not in ("markdown", "text"):  # arayüz .txt notu da kabul ediyor
            raise UnsupportedFileError(Path(meta.name), "Markdown")
        name = meta.name
        if req.text is not None:
            text = req.text
        else:
            src_path = store.path(req.file)
            if src_path.stat().st_size > MAX_TEXT_BYTES:
                raise TooliaError(
                    f"'{meta.name}' çok büyük (en fazla {MAX_TEXT_BYTES // (1024 * 1024)} MB).",
                    code="INPUT_TOO_LARGE",
                )
            text, note = decode_text(src_path.read_bytes(), meta.name)
            notes += [note] if note else []
    else:
        name, text = req.name, req.text or ""
    if len(text) > MAX_TEXT_BYTES or len(text.encode("utf-8")) > MAX_TEXT_BYTES:
        raise TooliaError(
            f"'{name}' çok büyük (en fazla {MAX_TEXT_BYTES // (1024 * 1024)} MB).",
            code="INPUT_TOO_LARGE",
        )
    md_name = safe_filename(split_ext(base_name(name))[0], fallback="belge") + ".md"
    source = work / md_name
    # newline="": Windows'ta \n → \r\n çevrilmesin; metin zaten \r\n içeriyorsa \r\r\n olur ve
    # satır numaraları iki katına çıkar (uyarılardaki "Satır N" yanlış gösterilir).
    source.write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="")
    # Ekler notun yanına özgün adlarıyla konur: ![[resim.png]] ve ![](resim.png) bulunsun.
    for fid in req.attachments:
        att = store.get(fid)
        shutil.copyfile(store.path(fid), work / att.name)

    browser = engines.detect_browser(settings).path
    report(0.15, "Tarayıcı başlatılıyor")
    defaults = MdOptions(theme=settings.default_theme, paper=settings.default_paper)
    vault = None if access.is_device() else settings.vault_path  # kasa yalnızca bu bilgisayarın
    with MarkdownPrinter(browser, vault, confine=True,
                         user_defaults=defaults, close_later=True) as printer:
        report(0.4, "Basılıyor")
        result = printer.convert(source, tmp / "cikti.pdf",
                                 MdOptions(**req.options.model_dump()))
    meta = store.add_file(result.output, Path(md_name).stem + ".pdf", job_id=job_id)
    return WorkResult([meta], notes + result.warnings)


def office_to_pdf(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    """Office dosyaları tek LibreOffice çağrısında, HTML/metin tarayıcıyla çevrilir. Tek dosyanın
    hatası işi durdurmaz; motor eksikse durdurur (devam etmenin anlamı yok)."""
    from toolia.convert.html import print_html, print_text
    from toolia.convert.office import OfficeItem, convert_office_many

    metas = [store.get(fid) for fid in req.files]
    for m in metas:
        if m.kind not in ("office", "html", "text", "markdown"):
            raise UnsupportedFileError(Path(m.name), "Office, HTML ya da metin")
    outs = [tmp / f"{i:04d}.pdf" for i in range(len(metas))]
    results: dict[int, list[str] | TooliaError] = {}
    total = len(metas)

    office_idx = [i for i, m in enumerate(metas) if m.kind == "office"]
    if office_idx:
        report(0.05, f"LibreOffice: {len(office_idx)} belge")
        items = [OfficeItem(store.path(metas[i].id), outs[i], metas[i].name) for i in office_idx]
        soffice = engines.detect_libreoffice(settings).path
        done = convert_office_many(
            items, soffice=soffice, pdfa=req.pdfa,
            on_progress=lambda n, t: report(0.05 + 0.8 * n / total, f"{n}/{total} belge"),
        )
        for i, r in zip(office_idx, done, strict=True):
            results[i] = r if isinstance(r, TooliaError) else r.warnings

    browser = engines.detect_browser(settings).path
    for i, m in enumerate(metas):
        if m.kind == "office":
            continue
        report(len(results) / total, f"{len(results) + 1}/{total}: {m.name}")
        printer = partial(print_html, confine=True) if m.kind == "html" else print_text
        try:
            results[i] = printer(store.path(m.id), outs[i], browser_path=browser,
                                 display_name=m.name).warnings
        except BrowserNotFoundError:
            raise
        except TooliaError as e:
            results[i] = e

    converted = [(metas[i], outs[i]) for i in range(total) if isinstance(results[i], list)]
    errors = [str(with_display_name(r, store)) for r in results.values()
              if isinstance(r, TooliaError)]
    warnings = [w for i in range(total) if isinstance(results[i], list) for w in results[i]]
    if not converted:
        raise TooliaError(errors[0] if len(errors) == 1 else
                             "Hiçbir dosya dönüştürülemedi:\n" + "\n".join(errors))
    if req.merge and len(converted) > 1:
        report(0.95, "Birleştiriliyor")
        merged = tmp / "birlesik.pdf"
        pages.merge([p for _, p in converted], merged, bookmark_per_file=True,
                    bookmark_titles=[_title(m) for m, _ in converted])
        name = _out_name(req.name, f"{_stem(converted[0][0])}_birlesik")
        outputs = [store.add_file(merged, name, job_id=job_id)]
    else:
        outputs = [store.add_file(p, _stem(m) + ".pdf", job_id=job_id) for m, p in converted]
    return WorkResult(outputs, errors + warnings)

def convert(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    """Biçim dönüştürme. Resimler tek tek Pillow ile, Office belgeleri tek LibreOffice
    çağrısında çevrilir. Bir dosyanın hatası işi durdurmaz; LibreOffice eksikse durdurur."""
    from toolia.convert.image_format import fits_max_side
    from toolia.formats import family_targets, same_format

    metas = [store.get(fid) for fid in req.files]
    total = len(metas)
    results: dict[int, list[str] | TooliaError] = {}
    outs: dict[int, Path] = {}
    image_idx: list[int] = []
    office_idx: list[int] = []
    fmt = req.target.lstrip(".").upper()
    for i, m in enumerate(metas):
        ext = split_ext(m.name)[1].lower()
        if req.target not in family_targets(ext):
            results[i] = TooliaError(f"'{m.name}' {fmt} biçimine çevrilemez.")
            continue
        outs[i] = tmp / f"{i:04d}{req.target}"
        if same_format(ext) == req.target and not (
                m.kind == "image" and req.max_side is not None
                and not fits_max_side(store.path(m.id), req.max_side)):
            # Sınırın altındaki resim de yeniden kodlanmaz (JPEG kalite, TIFF sayfa kaybetmez).
            shutil.copyfile(store.path(m.id), outs[i])
            results[i] = [f"Zaten {fmt}; olduğu gibi alındı."]
            continue
        (image_idx if m.kind == "image" else office_idx).append(i)

    if image_idx:
        from toolia.convert.image_format import convert_image

        for i in image_idx:
            report(0.9 * len(results) / total, f"{len(results) + 1}/{total}: {metas[i].name}")
            try:
                results[i] = convert_image(store.path(metas[i].id), outs[i], target=req.target,
                                           quality=req.quality, background=req.background,
                                           max_side=req.max_side)
            except TooliaError as e:
                results[i] = e

    if office_idx:
        from toolia.convert.office import (
            LibreOfficeNotFoundError,
            OfficeItem,
            convert_office_format,
        )

        start = len(results)
        report(0.9 * start / total, f"LibreOffice: {len(office_idx)} belge")
        items = [OfficeItem(store.path(metas[i].id), outs[i], metas[i].name) for i in office_idx]
        try:
            done = convert_office_format(
                items, soffice=engines.detect_libreoffice(settings).path, target=req.target,
                on_progress=lambda n, t: report(0.9 * (start + n) / total, f"{start + n}/{total}"),
            )
        except LibreOfficeNotFoundError as e:
            # Çevrilmiş resimler kaybolmasın; yalnız Office dosyası yoksa iş bu hatayla durur.
            if not any(isinstance(r, list) for r in results.values()):
                raise
            done = [e] * len(items)
        for i, r in zip(office_idx, done, strict=True):
            results[i] = r

    ok = [i for i in range(total) if isinstance(results[i], list)]
    errors = [str(with_display_name(results[i], store)) for i in range(total)
              if isinstance(results[i], TooliaError)]
    # Çok dosyalı işte uyarının hangi dosyaya ait olduğu görünsün.
    warnings = [w if total == 1 else f"{metas[i].name}: {w}" for i in ok for w in results[i]]
    if not ok:
        raise TooliaError(errors[0] if len(errors) == 1 else
                             "Hiçbir dosya dönüştürülemedi:\n" + "\n".join(errors))
    outputs = [store.add_file(outs[i], _stem(metas[i]) + req.target, job_id=job_id) for i in ok]
    return WorkResult(outputs, errors + warnings)


_APPLY_NOTES = {"watermark": "Filigran", "page_numbers": "Sayfa numarası"}


def apply(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    meta, path = _require(store, req.file, "pdf")
    assets = {}
    for key in dict.fromkeys(op.asset for op in req.ops if getattr(op, "asset", None)):
        assets[key] = _require(store, key, "image")[1]
    report(0.2, "Değişiklikler uygulanıyor")
    out = tmp / "cikti.pdf"
    result = content.apply_ops(path, out, req.ops, password=req.passwords.get(req.file),
                               assets=assets)
    report(0.9, "Kaydediliyor")
    warnings = result.warnings + _protect(store, req, req.file, out)
    kinds = {op.type for op in req.ops}
    note = _APPLY_NOTES.get(next(iter(kinds)), "") if len(kinds) == 1 else ""
    if req.target == "version":
        if "redact" in kinds:
            warnings.append("Karartılmamış önceki sürüm, sen silene ya da otomatik temizliğe kadar "
                            "bu bilgisayarda durur. İndirdiğin dosyada karartılan içerik yoktur.")
        return WorkResult([store.new_version(req.file, out, note or "İçerik düzenleme")], warnings)
    name = _out_name(req.name, f"{_stem(meta)}_duzenlenmis")
    return WorkResult([store.add_file(out, name, job_id=job_id)], warnings)


def _size(n: int) -> str:
    return f"{n / 1024 / 1024:.1f} MB" if n >= 1024 * 1024 else f"{n / 1024:.0f} KB"


def compress(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    gs = engines.detect_ghostscript(settings).path if req.level == "guclu" else None
    outputs, warnings = [], []
    total = len(req.files)
    for i, fid in enumerate(req.files):
        meta, path = _require(store, fid, "pdf")
        prefix = f"{i + 1}/{total} {meta.name}: " if total > 1 else ""
        report(i / total, f"{prefix}başlıyor")
        out = tmp / f"{i:04d}.pdf"
        r = compresslib.compress(
            path, out, req.level, password=req.passwords.get(fid), ghostscript=gs,
            report=lambda f, m, i=i, prefix=prefix: report((i + f) / total, prefix + m))
        kept, after = r.kept_original, r.after
        if not kept:
            warnings += _protect(store, req, fid, out)  # şifre biraz yer tutar: boyut yeniden
            after = out.stat().st_size
            if after >= r.before:
                shutil.copyfile(path, out)
                kept = True
        if kept:
            warnings.append(f"{meta.name}: daha fazla küçülmedi, orijinal korundu "
                            f"({_size(r.before)}).")
        else:
            warnings.append(f"{meta.name}: {_size(r.before)} → {_size(after)} "
                            f"(%{round((1 - after / r.before) * 100)} küçüldü)")
        if after > r.before * 0.8 and (why := _little_gain_reason(path, req, fid)):
            warnings.append(f"{meta.name}: {why}")
        outputs.append(store.add_file(out, _out_name(None, f"{_stem(meta)}_kucuk"),
                                      job_id=job_id))
    return WorkResult(outputs, warnings)


def _little_gain_reason(path: Path, req, fid: str) -> str | None:
    """Az küçüldüyse nedenini söyler (kullanıcı "neden yalnızca %10?" diye sormasın)."""
    share = compresslib.image_share(path, req.passwords.get(fid))
    if share is None:
        return None
    if share < 0.3:
        return (f"dosyanın yalnızca %{round(share * 100)}'i resim; gerisi yazı, yazı tipi ve "
                "çizim. Bu tür PDF'ler zaten sıkıştırılmış olur, büyük kazanç beklenmez.")
    if req.level == "kayipsiz":
        return ("dosyanın çoğu resim; kayıpsız seviye resimlere dokunmaz. Daha küçük dosya için "
                "Dengeli ya da Güçlü seç.")
    return "resimler zaten bu seviyenin çözünürlüğünde ya da altında sıkıştırılmış."


def _single_output(store, req, meta, out: Path, note: str, suffix: str, job_id) -> FileMeta:
    if req.target == "version":
        return store.new_version(req.file, out, note)
    return store.add_file(out, _out_name(None, f"{_stem(meta)}_{suffix}"), job_id=job_id)


def ocr(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    from toolia.core import ocr as ocrlib

    meta, path = _require(store, req.file, "pdf")
    tess = engines.detect_tesseract(settings)
    if not tess.available:
        raise TooliaError("OCR için Tesseract bulunamadı. Ayarlar sayfasındaki kurulum "
                             "komutunu çalıştır.")
    out = tmp / "ocr.pdf"
    # İptal: `report` JobCancelled yükseltir ya da süreç izlenirken bayrak görülür; ikisinde de
    # OCR süreç ağacı öldürülür (`proc.spawn`).
    r = ocrlib.ocr(path, out, mode=req.mode, langs=req.langs,
                   password=req.passwords.get(req.file), tesseract=tess.path,
                   ghostscript=engines.detect_ghostscript(settings).path, on_progress=report)
    summary = f"{r.page_count} sayfanın {r.pages_with_text} tanesinde metin var."
    notes = _protect(store, req, req.file, out)
    return WorkResult([_single_output(store, req, meta, out, "OCR", "ocr", job_id)],
                      [summary, *r.warnings, *notes])


_LAYOUT_LABELS = {
    "nup": ("Sayfalar yerleştiriliyor", "nup"),
    "crop": ("Kenar boşlukları kırpılıyor", "kirpilmis"),
    "poster": ("Poster parçalarına bölünüyor", "poster"),
    "resize": ("Sayfa boyutu değiştiriliyor", "boyut"),
    "booklet": ("Kitapçık diziliyor", "kitapcik"),
}


def layout(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    meta, path = _require(store, req.file, "pdf")
    label, suffix = _LAYOUT_LABELS[req.mode]
    report(0.1, label)
    out = tmp / f"{suffix}.pdf"
    pw = req.passwords.get(req.file)
    def progress(f: float) -> None:
        report(0.1 + 0.8 * f, label)
    if req.mode == "nup":
        layoutlib.nup_pdf(
            path, out, spec=req.spec, paper=req.paper, orientation=req.orientation,
            per_sheet=req.per_sheet, notes_side=req.notes_side, margin_mm=req.margin_mm,
            gap_mm=req.gap_mm, border=req.border, password=pw, on_progress=progress,
        )
    elif req.mode == "crop":
        layoutlib.crop_margins_pdf(
            path, out, spec=req.spec, crop_mode=req.crop_mode, margin_mm=req.margin_mm,
            crop_top_mm=req.crop_top_mm, crop_right_mm=req.crop_right_mm,
            crop_bottom_mm=req.crop_bottom_mm, crop_left_mm=req.crop_left_mm,
            password=pw, on_progress=progress,
        )
    elif req.mode == "poster":
        layoutlib.poster_split_pdf(
            path, out, spec=req.spec, paper=req.paper, orientation=req.orientation,
            poster_cols=req.poster_cols, poster_rows=req.poster_rows,
            overlap_mm=req.overlap_mm, margin_mm=req.margin_mm, password=pw, on_progress=progress,
        )
    elif req.mode == "booklet":
        layoutlib.booklet_pdf(
            path, out, spec=req.spec, paper=req.paper, binding=req.binding,
            margin_mm=req.margin_mm, gap_mm=req.gap_mm, border=req.border,
            password=pw, on_progress=progress,
        )
    else:
        layoutlib.resize_pages_pdf(
            path, out, spec=req.spec, paper=req.paper, orientation=req.orientation,
            margin_mm=req.margin_mm, password=pw, on_progress=progress,
        )
    report(0.92, "Kaydediliyor")
    notes = _protect(store, req, req.file, out)
    return WorkResult([store.add_file(out, _out_name(None, f"{_stem(meta)}_{suffix}"),
                                      job_id=job_id)], notes)


def encrypt(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    meta, path = _require(store, req.file, "pdf")
    out = tmp / "sifreli.pdf"
    r = security.encrypt(path, out, req.user_password, owner_password=req.owner_password,
                         allow_print=req.allow_print, allow_copy=req.allow_copy,
                         allow_modify=req.allow_modify, password=req.passwords.get(req.file))
    name = _out_name(None, f"{_stem(meta)}_sifreli")
    return WorkResult([store.add_file(out, name, job_id=job_id)], r.notes)


def decrypt(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    meta, path = _require(store, req.file, "pdf")
    out = tmp / "sifresiz.pdf"
    r = security.decrypt(path, out, req.passwords.get(req.file))
    return WorkResult([_single_output(store, req, meta, out, "Şifre kaldırıldı", "sifresiz",
                                      job_id)], r.notes)


def clean_metadata(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    meta, path = _require(store, req.file, "pdf")
    out = tmp / "temiz.pdf"
    r = security.clean_metadata(path, out, req.passwords.get(req.file))
    notes = r.notes + _protect(store, req, req.file, out)
    return WorkResult([_single_output(store, req, meta, out, "Meta veri temizlendi", "temiz",
                                      job_id)], notes)


def repair(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    meta = store.get(req.file)
    if meta.kind != "pdf":
        raise UnsupportedFileError(Path(meta.name), "PDF")
    out = tmp / "onarilmis.pdf"
    r = security.repair(store.path(req.file), out, req.passwords.get(req.file))
    notes = r.notes + _protect(store, req, req.file, out)
    return WorkResult([_single_output(store, req, meta, out, "Onarıldı", "onarilmis", job_id)],
                      notes)

def tex_to_pdf(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    """LaTeX projesi (Overleaf .zip'i ya da ana .tex + yanındaki dosyalar) → tek PDF."""
    from toolia.convert.latex import ZipQuota, compile_project, extract_project, find_main

    if access.is_device():
        # TeX bilgisayardaki herhangi bir dosyayı okuyup PDF'e koyabilir (convert/latex.py).
        raise TooliaError("LaTeX derlemesi yalnızca bu bilgisayardan yapılabilir; telefon "
                          "modunda kapalı.")
    status = engines.detect_latex(settings)
    if not status.ok:
        raise TooliaError(status.problems[0] if status.problems else
                          "LaTeX bulunamadı. Ayarlar → Motorlar'dan MiKTeX'i kur ya da: "
                          + (status.install_hint or ""))
    # Aynı dosya iki kez verilse de bir kez işlenir (aynı zip 500 kez = 500 GB olmasın).
    metas = [store.get(fid) for fid in dict.fromkeys(req.files)]
    root = tmp / "proje"
    root.mkdir()
    zips = [m for m in metas if m.kind == "zip"]
    report(0.02, "Proje hazırlanıyor")
    quota = ZipQuota()  # bütün zip'ler için ortak dosya sayısı ve bayt sınırı
    for m in zips:
        extract_project(store.path(m.id), root, display_name=m.name, quota=quota)
    notes: list[str] = []
    for m in metas:
        if m.kind == "zip":
            continue
        dest = root / m.name
        if dest.is_dir():
            raise TooliaError(f"{m.name}: zip'te aynı adla bir klasör var; dosyayı yeniden "
                              "adlandır.")
        if dest.exists():
            notes.append(f"{m.name} projede zaten vardı; yüklenen dosya kullanıldı.")
        shutil.copyfile(store.path(m.id), dest)
    main, found = find_main(root, req.main)
    notes += found
    result = compile_project(root, main, tmp / "cikti.pdf", tex=status.path,
                             engine=req.engine, on_progress=report,
                             ghostscript=engines.detect_ghostscript(settings).path,
                             offline=req.offline)
    default = (_stem(zips[0]) if len(zips) == 1 and not req.main
               else safe_filename(main.stem, fallback="belge", max_len=STEM_MAX))
    meta = store.add_file(result.output, _out_name(req.name, default), job_id=job_id)
    return WorkResult([meta], notes + result.warnings)


WINGET_IDS = {"libreoffice": "TheDocumentFoundation.LibreOffice", "miktex": "MiKTeX.MiKTeX"}
ENGINE_LABELS = {"libreoffice": "LibreOffice", "miktex": "MiKTeX"}
INSTALLED_NOTES = {
    "libreoffice": "LibreOffice kuruldu. Word / Excel / PowerPoint → PDF artık kullanılabilir.",
    "miktex": "MiKTeX kuruldu. LaTeX → PDF artık kullanılabilir; ilk derlemede eksik paketler "
              "indirileceği için biraz uzun sürebilir.",
}
INSTALL_TIMEOUT_S = 45 * 60


def install_engine(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    """LibreOffice'i ya da MiKTeX'i winget ile kurar (uygulamaya gömülmezler: yüzlerce MB).
    Windows kurulum için izin (UAC) isteyebilir. Kurulum bitince motorlar yeniden taranır."""
    from toolia import proc

    if access.is_device():
        # İkinci katman: rota da reddeder (routes_jobs.py), ama çalışan kendi başına da güvenli.
        raise TooliaError("Program kurulumu yalnızca bu bilgisayardan başlatılabilir.")
    label = ENGINE_LABELS[req.engine]
    winget = engines.find_on_path("winget")  # çalışma klasörüne bakmaz
    if not winget:
        site = "libreoffice.org" if req.engine == "libreoffice" else "miktex.org"
        raise TooliaError("winget bulunamadı. Microsoft Store'dan \"Uygulama Yükleyicisi\"ni "
                          f"güncelle ya da {label}'i {site} adresinden indirip kur.")
    report(0.05, f"{label} indiriliyor ve kuruluyor (birkaç dakika; Windows izin "
                 "isteyebilir)")
    try:
        done = proc.run([winget, "install", "--id", WINGET_IDS[req.engine], "--exact",
                         "--silent", "--accept-package-agreements",
                         "--accept-source-agreements", "--disable-interactivity"],
                        timeout=INSTALL_TIMEOUT_S)
    except proc.TimedOut:
        raise TooliaError(f"{label} kurulumu 45 dakikada bitmedi; yeniden dene.") from None
    text = (done.stdout or b"").decode("utf-8", "replace") + \
        (done.stderr or b"").decode("utf-8", "replace")
    lines = [ln.strip() for ln in re.split(r"[\r\n]+", text) if ln.strip()]
    if done.returncode != 0 and not any("already installed" in ln.lower() or
                                        "zaten yüklü" in ln.lower() for ln in lines):
        detail = lines[-1] if lines else ""
        raise TooliaError(f"{label} kurulamadı (winget çıkış kodu {done.returncode})."
                          + (f" {detail}" if detail else ""))
    notes = [INSTALLED_NOTES[req.engine]]
    if req.engine == "miktex":
        from toolia.convert.latex import configure_miktex

        report(0.9, "MiKTeX hazırlanıyor (eksik paket ayarı, cm-super yazı tipleri)")
        if tex := engines.find_tex(settings.engines.latex):
            notes += configure_miktex(tex)
        else:
            notes.append("MiKTeX kuruldu ama pdflatex bulunamadı; Toolia'yı yeniden başlat.")
    report(0.98, "Motorlar yeniden taranıyor")
    return WorkResult([], notes)


_PIPELINE_STEP_LABELS = {
    "ocr": "Metin tanınıyor (OCR)...",
    "compress": "Sıkıştırılıyor...",
    "clean_metadata": "Meta veri temizleniyor...",
    "repair": "Onarılıyor...",
    "watermark": "Filigran ekleniyor...",
    "page_numbers": "Sayfa numarası ekleniyor...",
    "nup": "Sayfa düzeni uygulanıyor...",
    "booklet": "Kitapçık diziliyor...",
}


_STEP_FILE_RE = re.compile(r"step_\d{2}\.pdf")


def pipeline(store, settings, req, report, tmp: Path, job_id) -> WorkResult:
    """PDF → PDF adım zincirini geçici klasörde sırayla çalıştırır; yalnızca son çıktı depoya
    eklenir. Ara adımın hatası geçici dosyanın adını (`step_01.pdf`) değil kullanıcının
    dosyasını ve adımı anar; ara dosyayı anmayan hata olduğu gibi kalır."""
    state = {"prefix": ""}
    try:
        return _pipeline(store, settings, req, report, tmp, job_id, state)
    except TooliaError as e:
        msg = str(e)
        if not _STEP_FILE_RE.search(msg):
            raise
        name = store.get(req.file).name
        raise TooliaError(
            f"{state['prefix']}: {_STEP_FILE_RE.sub(lambda _m: name, msg)}", code=e.code
        ) from e


def _pipeline(store, settings, req, report, tmp: Path, job_id, state: dict) -> WorkResult:
    meta, src_path = _require(store, req.file, "pdf")
    pw = req.password if req.password is not None else req.passwords.get(req.file)
    total = len(req.steps)
    current = src_path
    current_pw = pw
    warnings: list[str] = []

    for idx, step in enumerate(req.steps):
        proc.raise_if_cancelled()
        step_no = idx + 1
        label = _PIPELINE_STEP_LABELS.get(step.type, step.type)
        prefix = f"Adım {step_no}/{total}: {label}"
        state["prefix"] = prefix
        report(idx / total, prefix)
        nxt = tmp / f"step_{step_no:02d}.pdf"

        def step_report(
            frac: float,
            detail: str = "",
            *,
            _idx: int = idx,
            _prefix: str = prefix,
        ) -> None:
            proc.raise_if_cancelled()
            clamped = max(0.0, min(frac, 1.0))
            overall = (_idx + clamped) / total
            msg = f"{_prefix} ({detail})" if detail else _prefix
            report(overall, msg)

        if step.type == "ocr":
            from toolia.core import ocr as ocrlib

            tess = engines.detect_tesseract(settings)
            if not tess.available:
                raise TooliaError(
                    "OCR için Tesseract bulunamadı. Ayarlar sayfasındaki kurulum komutunu çalıştır."
                )
            langs = [lang for lang in step.lang.split("+") if lang]
            r = ocrlib.ocr(
                current,
                nxt,
                mode="skip",
                langs=langs,
                password=current_pw,
                tesseract=tess.path,
                ghostscript=engines.detect_ghostscript(settings).path,
                on_progress=step_report,
            )
            warnings.append(
                f"Adım {step_no} (OCR): {r.page_count} sayfanın {r.pages_with_text} tanesinde "
                "metin var."
            )
            warnings.extend(f"Adım {step_no} (OCR): {w}" for w in r.warnings)
            current_pw = None
        elif step.type == "compress":
            gs = engines.detect_ghostscript(settings).path if step.level == "guclu" else None
            r = compresslib.compress(
                current,
                nxt,
                step.level,
                password=current_pw,
                ghostscript=gs,
                report=step_report,
            )
            if r.kept_original:
                warnings.append(
                    f"Adım {step_no} (Sıkıştırma): daha fazla küçülmedi, önceki çıktı korundu "
                    f"({_size(r.before)})."
                )
            else:
                pct = round((1 - r.after / r.before) * 100) if r.before else 0
                warnings.append(
                    f"Adım {step_no} (Sıkıştırma): {_size(r.before)} → {_size(r.after)} "
                    f"(%{pct} küçüldü)"
                )
                current_pw = None
            for w in r.warnings:
                if "orijinal korundu" not in w:
                    warnings.append(f"Adım {step_no} (Sıkıştırma): {w}")
        elif step.type == "clean_metadata":
            r = security.clean_metadata(current, nxt, current_pw)
            warnings.extend(f"Adım {step_no} (Meta veri): {n}" for n in r.notes)
            current_pw = None
        elif step.type == "repair":
            r = security.repair(current, nxt, current_pw)
            warnings.extend(f"Adım {step_no} (Onarım): {n}" for n in r.notes)
            current_pw = None
        elif step.type == "watermark":
            op = content.WatermarkOp(
                type="watermark",
                text=step.text,
                opacity=step.opacity,
                angle=step.angle,
            )
            r = content.apply_ops(current, nxt, [op], password=current_pw)
            warnings.extend(f"Adım {step_no} (Filigran): {w}" for w in r.warnings)
            current_pw = None
        elif step.type == "page_numbers":
            op = content.PageNumbersOp(
                type="page_numbers",
                position=step.position,
                start=step.start,
                skip_first=step.skip_first,
            )
            r = content.apply_ops(current, nxt, [op], password=current_pw)
            warnings.extend(f"Adım {step_no} (Sayfa numarası): {w}" for w in r.warnings)
            current_pw = None
        elif step.type == "nup":
            layoutlib.nup_pdf(
                current,
                nxt,
                paper=step.paper,
                per_sheet=step.per_sheet,
                notes_side=step.notes_side,
                password=current_pw,
                on_progress=lambda f: step_report(f),
            )
            current_pw = None
        elif step.type == "booklet":
            layoutlib.booklet_pdf(
                current,
                nxt,
                paper=step.paper,
                binding=step.binding,
                password=current_pw,
                on_progress=lambda f: step_report(f),
            )
            current_pw = None
        else:
            raise TooliaError(f"Desteklenmeyen reçete adımı: {step.type}")

        proc.raise_if_cancelled()
        if idx > 0 and current != src_path:
            with contextlib.suppress(OSError):
                current.unlink(missing_ok=True)
        current = nxt
        report(step_no / total, prefix)

    proc.raise_if_cancelled()
    if meta.encrypted or pw:
        warnings.extend(security.keep_encryption(src_path, current, pw))

    if req.recipe_name:
        suffix = safe_filename(req.recipe_name, fallback="recete", max_len=30)
        default_name = f"{_stem(meta)}_{suffix}"
    else:
        default_name = f"{_stem(meta)}_islenmis"
    out_name = _out_name(req.name, default_name)
    out_meta = store.add_file(
        current,
        out_name,
        job_id=job_id,
        note=req.recipe_name or "İş akışı reçetesi",
        move=True,
    )
    return WorkResult([out_meta], warnings)
