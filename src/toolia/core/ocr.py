"""OCR: taranmış PDF'e aranabilir metin katmanı (OCRmyPDF + Tesseract, `tur+eng`).

Varsayılan `skip`: zaten metni olan sayfalar atlanır (bozulmasın), eğiklik düzeltilir, yan
taranmış sayfalar döndürülür. `redo`: eski OCR katmanını yenisiyle değiştirir. `force`: her
sayfayı resme çevirip yeniden tanır (metin seçilemeyen ama "metni var" görünen dosyalar için).

OCRmyPDF ayrı süreçte çalışır: iptal ve zaman aşımında süreç ağacı öldürülür.
"""

from __future__ import annotations

import json
import queue
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from toolia import engines, proc, tempdirs
from toolia.core._ocr_run import PREFIX
from toolia.core.pdfio import atomic_output, opened
from toolia.errors import BrokenPdfError, EncryptedPdfError, TooliaError

Mode = Literal["skip", "redo", "force"]
PAGE_TIMEOUT_S = 30  # Tesseract'ın tek sayfaya ayırabileceği süre
BASE_TIMEOUT_S = 120
# Sayfa sayısından hesaplanan süre bu üst sınırı aşmaz (M-02): yavaş bir dizüstünde 1.000
# sayfalık taranmış kitap sığar; sınırsız olsaydı sayfa sayısı şişirilmiş küçük bir PDF OCR
# sırasını günlerce tutardı.
MAX_TIMEOUT_S = 6 * 3600
WAIT_EXIT_S = 30  # stderr kapandıktan sonra sürecin çıkması için
LOG_LINES = 200  # hata iletisi için yalnız son satırlar tutulur
LINE_BYTES = 64 * 1024  # stderr satırı en çok bu kadar okunur (fazlası sonraki parça)
LOG_LINE_CHARS = 500


# Eski ad: iptal artık bütün alt süreçlerde ortak (`proc.Cancelled`).
OcrCancelled = proc.Cancelled


class OcrError(TooliaError):
    pass


@dataclass
class OcrResult:
    output: Path
    page_count: int
    pages_with_text: int
    warnings: list[str] = field(default_factory=list)


Progress = Callable[[float, str], None]

_ERRORS = {
    1: "OCR seçenekleri geçersiz.",
    3: "OCR için gereken bir program bulunamadı (Tesseract / Ghostscript). Ayarlar sayfasındaki "
       "motor durumuna bak.",
    6: "Bu PDF'te zaten metin var. Yeniden tanımak için 'Eski OCR'ı yenile' ya da 'Zorla' seç.",
    7: "Tesseract bir sayfada hata verdi ya da zaman aşımına uğradı.",
    10: "PDF/A dönüşümü başarısız.",
}


_STEPS = {"Checking output": "Çıktı denetleniyor", "Linearizing": "Dosya düzenleniyor",
          "Grafting hOCR to PDF": "Metin katmanı ekleniyor"}


def _follow(child: subprocess.Popen, page_count: int, report: Progress,
            should_cancel: Callable[[], bool]) -> tuple[int, dict | None, list[str], int]:
    """OCR sürecinin stderr'ini izler, ilerlemeyi bildirir. (çıkış kodu, hata, günlük, atlanan
    sayfa sayısı). İptalde `proc.Cancelled`, zaman aşımında `OcrError` (süreç `spawn` bloğundan
    çıkınca öldürülür)."""
    lines: queue.Queue[str | None] = queue.Queue()

    def pump() -> None:
        stream = child.stderr
        assert stream is not None  # noqa: S101 — yalnız tür daraltma
        try:
            # Sınırlı readline: tek satırlık dev çıktı belleğe bir kerede alınmaz (M-02).
            for raw in iter(lambda: stream.readline(LINE_BYTES), b""):
                lines.put(raw.decode("utf-8", errors="replace").rstrip())
        finally:
            lines.put(None)  # okuma hatasında da izleyici süre sınırını beklemesin

    threading.Thread(target=pump, daemon=True).start()
    deadline = time.monotonic() + min(MAX_TIMEOUT_S,
                                      BASE_TIMEOUT_S + page_count * PAGE_TIMEOUT_S * 2)
    log: deque[str] = deque(maxlen=LOG_LINES)
    error: dict | None = None
    skipped = 0
    report(0.02, "OCR başlıyor")
    while True:
        if should_cancel():
            raise OcrCancelled()
        if time.monotonic() > deadline:
            raise OcrError("OCR zaman aşımına uğradı. Daha az sayfayla dene.")
        try:
            line = lines.get(timeout=0.3)
        except queue.Empty:
            continue
        if line is None:
            break
        if not line.startswith(PREFIX):
            log.append(line[:LOG_LINE_CHARS])
            if "skipping all processing" in line or "already has text" in line:
                skipped += 1
            continue
        try:
            data = json.loads(line[len(PREFIX):])
        except ValueError:  # json.JSONDecodeError: bozuk ilerleme satırı yok sayılır
            continue
        if not isinstance(data, dict):
            continue
        if "error" in data:
            error = data
        elif "step" in data and data.get("total"):
            step = data["step"]
            try:
                done, total = float(data["done"]), float(data["total"])
                frac = min(1.0, max(0.0, done / total))
                pages = f"{int(done)}/{int(total)}"
            except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError):
                continue
            if step == "OCR":
                report(0.05 + 0.85 * frac, f"Metin tanınıyor: {pages} sayfa")
            elif step == "Scanning contents":
                report(0.02 + 0.03 * frac, "Sayfalar inceleniyor")
            else:
                report(0.9 + 0.08 * frac, _STEPS.get(step, "Son işlemler"))
    try:
        # stderr kapandı (süreç bitmek üzere); yine de takılırsa beklenmeyen hata olmasın.
        code = child.wait(timeout=WAIT_EXIT_S)
    except subprocess.TimeoutExpired:
        raise OcrError("OCR süreci bitmesi gerekirken kapanmadı; durduruldu. Yeniden dene."
                       ) from None
    return code, error, list(log), skipped


def _env(tools: Sequence[str | None]) -> dict[str, str]:
    """Tesseract ve Ghostscript'in klasörleri PATH'in başına; izin listeli ortam (K3, L-05)."""
    dirs = [Path(t).parent for t in tools if t]
    return engines.engine_environment(
        include_profile=True,
        extra_keep=("TESSDATA_PREFIX", "OMP_THREAD_LIMIT"),
        prepend_path=dirs,
        overrides={
            "PYTHONIOENCODING": "utf-8",
            "PYTHONSAFEPATH": "1",  # OCRmyPDF'in açtığı Python alt süreçleri için de (G-07)
        },
    )


def ocr(src: Path, output: Path, *, mode: Mode = "skip", langs: Sequence[str] = ("tur", "eng"),
        password: str | None = None, tesseract: str | None = None,
        ghostscript: str | None = None, on_progress: Progress | None = None,
        should_cancel: Callable[[], bool] | None = None) -> OcrResult:
    src = Path(src)
    report = on_progress or (lambda f, m: None)
    should_cancel = should_cancel or proc.cancel_check()
    with opened(src, password) as doc:  # şifre/bozukluk burada Türkçe hatayla yakalanır
        page_count = doc.page_count
        encrypted = doc.is_encrypted or bool(password)

    with tempdirs.temp_dir(prefix="pa-ocr-") as tmp:
        work = src
        if encrypted:  # OCRmyPDF şifreli dosyayı açmaz: önce şifresiz kopya
            import pikepdf

            work = Path(tmp) / "girdi.pdf"
            with pikepdf.open(src, password=password or "") as pdf:
                pdf.save(work, encryption=False)
        result_pdf = Path(tmp) / "cikti.pdf"
        # Tam yol: alt süreç geçici klasörde çalışır, komut satırından gelen göreli yol bozulmasın.
        args = {"input": str(work.absolute()), "output": str(result_pdf), "mode": mode,
                "langs": list(langs), "page_timeout": PAGE_TIMEOUT_S}
        # spawn: süreç kayıtlı (sunucu kapanırken öldürülür) ve bloktan nasıl çıkılırsa
        # çıkılsın ağacıyla (tesseract alt süreçleri dahil) öldürülür.
        # -P ve cwd=tmp: `python -m` çalışma klasörünü modül yolunun başına koyar; komut satırı
        # İndirilenler'de çalışırken oraya bırakılmış `ocrmypdf.py` / `PIL.py` yüklenirdi
        # (GUVENLIK_DENETIM_RAPORU.md, G-07). -I değil: PYTHONIOENCODING'i de yok sayardı.
        with proc.spawn([sys.executable, "-P", "-m", "toolia.core._ocr_run", json.dumps(args)],
                        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, cwd=tmp,
                        env=_env([tesseract, ghostscript])) as child:
            code, error, log, skipped = _follow(child, page_count, report, should_cancel)
        if code != 0 or not result_pdf.is_file():
            code = (error or {}).get("error", code)
            if code == 8:
                raise EncryptedPdfError(src)
            if code == 2:
                raise BrokenPdfError(src, "OCR girdiyi okuyamadı; önce Onar aracını dene")
            detail = (error or {}).get("message") or (log[-1] if log else "")
            msg = _ERRORS.get(code, "OCR başarısız oldu.")
            raise OcrError(f"{msg} ({detail})" if detail and code not in _ERRORS else msg)

        with opened(result_pdf) as doc:
            with_text = sum(1 for p in doc if p.get_text("text").strip())
        with atomic_output(output) as out:
            shutil.copyfile(result_pdf, out)

    warnings = []
    if skipped:
        warnings.append(f"{skipped} sayfada zaten metin vardı, atlandı.")
    if with_text < page_count:
        warnings.append(f"{page_count - with_text} sayfada metin bulunamadı (boş ya da çok "
                        "silik olabilir).")
    return OcrResult(Path(output), page_count, with_text, warnings)
