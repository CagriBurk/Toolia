"""Şifreleme, şifre kaldırma, meta veri temizliği ve onarım (pikepdf / qpdf).

Şifre kırma yok: şifre kaldırmak için açılış şifresi bilinmeli. Yalnızca sahip şifresiyle
kısıtlanmış (açılış şifresi olmayan) dosyalarda kısıtlar kaldırılabilir — kendi dosyaların için.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf

from toolia.core.pdfio import atomic_output
from toolia.errors import BrokenPdfError, EncryptedPdfError, TooliaError

MIN_PASSWORD = 4


@dataclass
class SecurityResult:
    output: Path
    notes: list[str] = field(default_factory=list)


def _open(src: Path, password: str | None) -> pikepdf.Pdf:
    src = Path(src)
    try:
        return pikepdf.open(src, password=password or "")
    except pikepdf.PasswordError as e:
        raise EncryptedPdfError(src, wrong_password=bool(password)) from e
    except (pikepdf.PdfError, OSError, ValueError) as e:
        raise BrokenPdfError(src, "onarmayı dene") from e


def encrypt(src: Path, output: Path, user_password: str, *, owner_password: str | None = None,
            allow_print: bool = True, allow_copy: bool = True, allow_modify: bool = True,
            password: str | None = None) -> SecurityResult:
    """AES-256 ile şifreler.

    Açılış şifresi sahip şifresiyle aynıysa dosyayı açan herkes tam yetkili sayılır ve izin
    kısıtları uygulanmaz. Bu yüzden kısıt varken ikisi aynı olamaz: sahip şifresi verilmediyse
    rastgele üretilir (kimseye verilmez). Kısıt yoksa açılış şifresiyle aynı olur.
    """
    if len(user_password) < MIN_PASSWORD:
        raise TooliaError(f"Şifre en az {MIN_PASSWORD} karakter olmalı.")
    restricted = not (allow_print and allow_copy and allow_modify)
    if restricted and owner_password == user_password:
        raise TooliaError("Sahip şifresi açılış şifresinden farklı olmalı; aynı olursa izin "
                             "kısıtları uygulanmaz.")
    owner = owner_password or (secrets.token_urlsafe(32) if restricted else user_password)
    perms = pikepdf.Permissions(
        print_lowres=allow_print, print_highres=allow_print,
        extract=allow_copy, accessibility=True,
        modify_annotation=allow_modify, modify_form=allow_modify, modify_other=allow_modify,
        modify_assembly=allow_modify,
    )
    with _open(src, password) as pdf, atomic_output(output) as tmp:
        pdf.save(tmp, encryption=pikepdf.Encryption(user=user_password, owner=owner, R=6,
                                                    aes=True, allow=perms))
    notes = ["AES-256 ile şifrelendi."]
    if restricted:
        notes.append("İzin kısıtları her PDF okuyucusunda uygulanmayabilir; asıl koruma "
                     "açılış şifresidir.")
        if not owner_password:
            notes.append("Sahip şifresi vermediğin için rastgele bir tane üretildi. Kısıtları "
                         "değiştirmek için Şifre kaldır ile şifreyi kaldırıp yeniden şifrele.")
    return SecurityResult(Path(output), notes)


@dataclass
class Protection:
    """Bir PDF'in şifre ve izin durumu; işlenmiş çıktıya aynen geri uygulanmak için."""

    user: str | None  # None: dosya açılamadı, koruma bilinmiyor
    owner: str = ""
    allow: pikepdf.Permissions | None = None
    notes: list[str] = field(default_factory=list)


def read_protection(src: Path, password: str | None = None) -> Protection | None:
    """Dosya şifreli ya da kısıtlıysa korumasını döndürür; değilse None.

    Açılış şifresi girilerek açıldıysa sahip şifresi bilinmez: kısıtlar varsa bozulmasın diye
    rastgele bir sahip şifresi kullanılır. Bozuk dosyada (onarım) yalnızca verilen şifre korunur.
    """
    try:
        pdf = pikepdf.open(src, password=password or "")
    except pikepdf.PasswordError:
        return Protection(user=None)
    except (pikepdf.PdfError, OSError, ValueError):
        return Protection(user=password, owner=password) if password else None
    with pdf:
        if not pdf.is_encrypted:
            return None
        allow = pdf.allow
        restricted = not all((allow.print_lowres, allow.print_highres, allow.extract,
                              allow.modify_annotation, allow.modify_form, allow.modify_other,
                              allow.modify_assembly))
        notes = []
        if pdf.owner_password_matched and not pdf.user_password_matched:
            notes.append("Sahip şifresiyle açıldı: çıktının açılış şifresi de artık bu şifre.")
        if pdf.owner_password_matched:
            owner = password or ""
        elif restricted or not password:
            owner = secrets.token_urlsafe(32)
        else:
            owner = password
        return Protection(user=password or "", owner=owner, allow=allow, notes=notes)


def apply_protection(output: Path, protection: Protection | None) -> list[str]:
    """Korumayı `output`'a uygular (AES-256). Söylenmesi gereken notları döndürür."""
    if protection is None:
        return []
    if protection.user is None:
        return [f"'{Path(output).name}' şifresiz kaldı: kaynağın şifresi verilmedi."]
    kwargs = {"allow": protection.allow} if protection.allow is not None else {}
    try:
        with pikepdf.open(output, allow_overwriting_input=True) as pdf:
            if not pdf.is_encrypted:  # "orijinal korundu" çıktısı zaten şifreli olabilir
                pdf.save(encryption=pikepdf.Encryption(user=protection.user, owner=protection.owner,
                                                       R=6, aes=True, **kwargs))
    except pikepdf.PasswordError:
        return []  # çıktı zaten şifreli
    return protection.notes


def keep_encryption(src: Path, output: Path, password: str | None = None) -> list[str]:
    """`src`'in şifresini/kısıtlarını, ondan üretilen `output`'a uygular."""
    return apply_protection(output, read_protection(src, password))


def decrypt(src: Path, output: Path, password: str | None = None) -> SecurityResult:
    with _open(src, password) as pdf:
        if not pdf.is_encrypted:
            raise TooliaError(f"'{Path(src).name}' zaten şifresiz.")
        with atomic_output(output) as tmp:
            pdf.save(tmp, encryption=False)
    note = "Şifre kaldırıldı." if password else "Kısıtlar kaldırıldı (açılış şifresi yoktu)."
    return SecurityResult(Path(output), [note])


# Tıklanınca ya da kendiliğinden program/JavaScript çalıştıran, dosya açan, veri gönderen
# eylemler (GUVENLIK_DENETIM_RAPORU.md, M-05). GoTo (sayfa içi), Named, Thread, Hide ve web
# bağlantısı kalır: görünür içeriğin parçasıdır.
_ACTIVE_ACTIONS = frozenset({"/JavaScript", "/Launch", "/SubmitForm", "/ImportData", "/GoToR",
                             "/GoToE", "/GoTo3DView", "/Rendition", "/RichMediaExecute",
                             "/Movie", "/Sound"})
_WEB_LINK = ("http://", "https://", "mailto:")
_ACTIVE_ANNOTS = frozenset({"/FileAttachment", "/RichMedia", "/Movie", "/Sound", "/Screen"})


def _is_active(action: object) -> bool:
    if not isinstance(action, pikepdf.Dictionary):
        return False  # /OpenAction [sayfa /Fit] gibi hedefler
    kind = str(action.get("/S", ""))
    if kind == "/URI":  # file:, UNC, javascript: … web bağlantısı değil
        return not str(action.get("/URI", "")).strip().lower().startswith(_WEB_LINK)
    return kind in _ACTIVE_ACTIONS


def _strip_active(pdf: pikepdf.Pdf) -> dict[str, int]:
    """Bütün nesneleri gezip etkin içeriği siler; ne kadar silindiğini sayar. Her dolaylı nesne
    `pdf.objects`'te bir kez gezilir, içindeki doğrudan nesneler ona bağlı gezilir: döngü olmaz.
    Yetim kalan nesneler kaydedilirken yazılmaz."""
    found = dict.fromkeys(("actions", "triggers", "attachments", "thumbs", "private"), 0)
    containers = (pikepdf.Dictionary, pikepdf.Stream, pikepdf.Array)

    def clean(d: pikepdf.Object) -> None:
        for key in ("/A", "/OpenAction"):
            if key in d and _is_active(d[key]):
                del d[key]
                found["actions"] += 1
        nxt = d.get("/Next") if "/S" in d else None
        if nxt is not None:
            chain = list(nxt) if isinstance(nxt, pikepdf.Array) else [nxt]
            kept = [a for a in chain if not _is_active(a)]
            if len(kept) != len(chain):
                found["actions"] += len(chain) - len(kept)
                if kept:
                    d.Next = pikepdf.Array(kept)
                else:
                    del d.Next
        for key, kind in (("/AA", "triggers"), ("/Thumb", "thumbs"), ("/Metadata", "private"),
                          ("/PieceInfo", "private")):
            if key in d:
                del d[key]
                found[kind] += 1
        if "/XFA" in d and "/Fields" in d:  # XFA formu kendi betiğini taşır
            del d.XFA
            found["actions"] += 1
        annots = d.get("/Annots")
        if isinstance(annots, pikepdf.Array):
            kept = [a for a in annots if not (isinstance(a, pikepdf.Dictionary)
                                              and str(a.get("/Subtype", "")) in _ACTIVE_ANNOTS)]
            if len(kept) != len(annots):
                found["attachments"] += len(annots) - len(kept)
                d.Annots = pikepdf.Array(kept)

    def visit(obj: pikepdf.Object) -> None:
        if isinstance(obj, pikepdf.Array):
            children = list(obj)
        elif isinstance(obj, pikepdf.Dictionary | pikepdf.Stream):
            clean(obj)
            children = [obj[k] for k in list(obj.keys())]  # noqa: SIM118
        else:
            return
        for child in children:
            if isinstance(child, containers) and not child.is_indirect:
                visit(child)

    for obj in pdf.objects:
        visit(obj)
    return found


def clean_metadata(src: Path, output: Path, password: str | None = None) -> SecurityResult:
    """Yazar, oluşturan program, XMP, gömülü dosyalar, belge JavaScript'i, etkin içerik
    (program açan, form gönderen, başka dosyaya giden eylemler, tetikleyiciler, dosya eki
    notları), küçük resimler ve nesne düzeyi özel veri/meta veri silinir. Görünen içerik ve web
    bağlantıları değişmez."""
    removed: list[str] = []
    with _open(src, password) as pdf:
        info_keys = [str(k).lstrip("/") for k in pdf.docinfo.keys()]  # noqa: SIM118
        if info_keys:
            removed.append("belge bilgileri (" + ", ".join(info_keys) + ")")
            del pdf.trailer.Info
        root = pdf.Root
        if "/Metadata" in root:
            del root.Metadata
            removed.append("XMP meta verisi")
        names = root.get("/Names")
        if names is not None:
            for key, label in (("/EmbeddedFiles", "gömülü dosyalar"),
                               ("/JavaScript", "belge JavaScript'i")):
                if key in names:
                    del names[key]
                    removed.append(label)
        found = _strip_active(pdf)
        for key, label in (("actions", "etkin içerik: program/JavaScript çalıştıran, form "
                                       "gönderen ya da başka dosya açan eylemler"),
                           ("triggers", "otomatik tetikleyiciler"),
                           ("attachments", "dosya eki notları"),
                           ("thumbs", "küçük resimler"),
                           ("private", "nesne düzeyi özel veri ve meta veri")):
            if found[key]:
                removed.append(f"{label} ({found[key]})")
        with atomic_output(output) as tmp:
            pdf.save(tmp, fix_metadata_version=False, deterministic_id=True)
    notes = ["Silinenler: " + "; ".join(removed)] if removed else ["Temizlenecek meta veri yoktu."]
    return SecurityResult(Path(output), notes)


def repair(src: Path, output: Path, password: str | None = None) -> SecurityResult:
    """qpdf'in onarımıyla açıp yeniden yazar; olmazsa MuPDF'in onarımını dener."""
    src = Path(src)
    notes: list[str] = []
    try:
        with (
            atomic_output(output) as tmp,
            pikepdf.open(src, password=password or "", attempt_recovery=True) as pdf,
        ):
            pdf.save(tmp, object_stream_mode=pikepdf.ObjectStreamMode.generate)
            if pdf.get_warnings():
                notes.append(f"{len(pdf.get_warnings())} sorun düzeltildi.")
        notes.insert(0, "qpdf ile yeniden yazıldı.")
        return SecurityResult(Path(output), notes)
    except pikepdf.PasswordError as e:
        raise EncryptedPdfError(src, wrong_password=bool(password)) from e
    except (pikepdf.PdfError, OSError) as first:
        import pymupdf

        try:
            with atomic_output(output) as tmp, pymupdf.open(src, filetype="pdf") as doc:
                if doc.needs_pass and not doc.authenticate(password or ""):
                    raise EncryptedPdfError(src, wrong_password=bool(password)) from first
                if doc.page_count == 0:
                    raise BrokenPdfError(src, "hiç sayfa kurtarılamadı") from first
                doc.save(tmp, garbage=4, clean=True, deflate=True)
                notes = [f"MuPDF ile kurtarıldı ({doc.page_count} sayfa)."]
        except (EncryptedPdfError, BrokenPdfError):
            raise
        except Exception as e:
            raise BrokenPdfError(src, "onarılamadı") from e
    return SecurityResult(Path(output), notes)
