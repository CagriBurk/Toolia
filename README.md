# Toolia

**An offline PDF and document toolkit for Windows and Linux.** Convert, edit, OCR, compress and encrypt
documents on your own machine: no sign-up, no upload limits, and files never leave the computer.
The interface is available in Turkish and English; Türkçe açıklama aşağıda.

![Toolia home screen](docs/img/home.png)

| Markdown → PDF with live preview | Annotation editor |
|---|---|
| ![Markdown editor](docs/img/markdown.png) | ![Annotation editor](docs/img/editor.png) |

## What it does

- **Convert:** Markdown / Word / Excel / PowerPoint / HTML → PDF, PDF → Word / Excel / images /
  Markdown (`toolia pdf-md`), and format conversion for images (HEIC → JPG, PNG ↔ WEBP…, with optional resizing)
  and Office files (DOCX ↔ ODT, XLSX ↔ CSV…).
- **LaTeX → PDF:** compile an Overleaf project (.zip) or a .tex file locally with MiKTeX or
  TeX Live, free of Overleaf's compile time limit; errors are shown with file and line.
- **Edit:** a drag-and-drop page editor (reorder, rotate, delete, insert, undo/redo, full
  keyboard support), an annotation editor (text, images, signatures, shapes) and true
  redaction that removes the underlying content, not just covers it.
- **Process:** merge, split, watermark, page numbers, N-up and booklet layouts, three-level
  compression, Turkish + English OCR, AES-256 encryption, metadata cleanup and PDF repair.
- **Workflow recipes:** chain several steps (OCR → compress → clean metadata…) and run them in
  one go; save your own recipes.
- **Markdown → PDF:** live preview, LaTeX math (KaTeX), chemistry formulas, Obsidian syntax
  (callouts, wiki links, `![[note]]` embeds), offline Mermaid diagrams, code highlighting, table of
  contents and themes.
- **Phone mode:** use it from a phone on the same Wi-Fi through a one-time QR pairing.
- **CLI:** every tool is also available from the command line.

## Engineering highlights

- **Architecture:** Python + FastAPI backend with a job queue, React 19 + TypeScript (Vite)
  frontend, running as a desktop window in Edge (Windows) or Chrome/Chromium/Edge (Linux) app mode.
  External engines: PyMuPDF, LibreOffice, Tesseract, Ghostscript, headless browser (Edge on Windows;
  Chrome/Chromium/Edge on Linux) and optional MiKTeX / TeX Live.
- **Security-hardened local server:**
  - Document rendering runs with the network fully blocked, and LibreOffice runs with macros
    disabled in a fresh profile.
  - Office zip bombs are rejected before they are unpacked, Origin headers are checked
    (including the port), and phone sessions use one-time QR codes, are bound to the paired network
    address and expire after 8 hours.
  - A dedicated security test suite measures network egress during every conversion.
  - **Transparent offline exceptions:** documents never leave your machine; the only known external
    connections are Microsoft Edge's own Microsoft service traffic (verified to contain no document
    content), MiKTeX's automatic CTAN package downloads on Windows (offline mode available) and the
    optional user-triggered update check to GitHub Releases. See [SECURITY.md](SECURITY.md).
- **Testing and CI:** pytest suite (unit, security and end-to-end with the built UI), Vitest
  frontend suite, ruff, ESLint, `pip-audit`, `npm audit`, Dependabot and CodeQL. GitHub Actions runs
  checks on Windows and Ubuntu on every push.
- **Distribution:** ready-made packages for Windows (`.zip` + `Kur.cmd`) and Linux
  (`-linux-x86_64.tar.gz` + `./kur.sh`) with embedded Python, no admin rights needed for app
  installation, versioned releases with a [CHANGELOG](CHANGELOG.md) and a SHA-256 checksum next
  to every package.

## Tech stack

Python · FastAPI · PyMuPDF · React · TypeScript · Vite · pytest · Vitest · GitHub Actions

## Quick start (from source)

```powershell
winget install astral-sh.uv
winget install OpenJS.NodeJS.LTS
git clone https://github.com/CagriBurk/Toolia.git; cd Toolia
uv sync; npm --prefix web install; npm --prefix web run build
uv run python -m toolia serve        # http://127.0.0.1:8790
```

LibreOffice, Tesseract, Ghostscript and a TeX distribution (MiKTeX or TeX Live, for
LaTeX → PDF) are optional engines; the Settings page shows which ones are missing and how to
install them. Ready-made packages for Windows (`.zip`) and Linux
(`-linux-x86_64.tar.gz`) are available on [Releases](https://github.com/CagriBurk/Toolia/releases).

More documentation: [security policy](SECURITY.md), and (in Turkish) [user guide](docs/KULLANIM.md),
[security rules](GUVENLIK_KURALLARI.md), [security hardening plan](GUVENLIK_PLANI.md) and
[changelog](CHANGELOG.md).

License: [GNU AGPL v3](LICENSE).

---

## Türkçe

Toolia (eski adı PDF Atölyesi), bilgisayarında çevrimdışı çalışan bir PDF ve belge aracıdır.
Dosyalar internete çıkmaz; kayıt, reklam ya da dosya boyutu sınırı yoktur.

### Neler yapar

- **Dönüştürme:** Markdown, Word, Excel, PowerPoint ve HTML → PDF; PDF → Word, Excel, resim ve
  Markdown (`toolia pdf-md`). Resim (HEIC → JPG, PNG ↔ WEBP; istenirse küçültülerek) ve Office
  biçimleri (DOCX ↔ ODT, XLSX ↔ CSV) arasında dönüştürme.
- **LaTeX → PDF:** Overleaf projesi (.zip) ya da .tex dosyası MiKTeX / TeX Live ile bilgisayarda,
  Overleaf'in süre sınırına takılmadan derlenir; hatalar dosya ve satır numarasıyla gösterilir.
- **Düzenleme:** sürükle-bırak sayfa düzenleyici; yazı, resim ve imza ekleme; altındaki içeriği
  gerçekten silen karartma.
- **İşleme:** birleştirme, bölme, filigran, sayfa numarası, sayfa başına birden çok sayfa ve
  kitapçık dizilimi, sıkıştırma, Türkçe + İngilizce OCR, AES-256 şifreleme.
- **İş akışı reçeteleri:** birkaç adımı (OCR → sıkıştırma → meta veri temizliği…) tek seferde
  uygulama; kendi reçeteni kaydetme.
- **Markdown → PDF:** canlı önizleme, LaTeX formüller, Obsidian sözdizimi ve not gömme
  (`![[Not]]`), çevrimdışı Mermaid diyagramları, içindekiler ve temalar.
- **Telefon modu:** aynı Wi-Fi'deki telefondan, tek kullanımlık QR kodla eşleşerek kullanım.
- **Komut satırı:** bütün araçlar `python -m toolia` ile de çalışır.

### Kurulum

**Windows paketi:** [Releases](https://github.com/CagriBurk/Toolia/releases) sayfasından
`Toolia-<sürüm>.zip` dosyasını indir, ayıkla ve `Kur.cmd` dosyasına çift tıkla. Python ya da
yönetici izni gerekmez.

**Linux paketi:** [Releases](https://github.com/CagriBurk/Toolia/releases) sayfasından
`Toolia-<sürüm>-linux-x86_64.tar.gz` dosyasını indir, ayıkla ve `./kur.sh` çalıştır. Gömülü
Python paketin içindedir; eksik sistem motorları (`apt` / `dnf` / `pacman`) kurulum sonunda
tek komutla önerilir.

**Bütünlük doğrulama (isteğe bağlı):** Her paketin yanında `.zip.sha256` / `.tar.gz.sha256`
özet dosyası vardır — Windows'ta `Get-FileHash Toolia-<sürüm>.zip`, Linux'ta
`sha256sum -c Toolia-<sürüm>-linux-x86_64.tar.gz.sha256` ile doğrulanır.

**Kaynak koddan:**

```
uv sync
npm --prefix web install
npm --prefix web run build
uv run python -m toolia serve      # http://127.0.0.1:8790
```

Office dönüşümleri LibreOffice, OCR Tesseract ve Ghostscript ister. Eksik olanları Ayarlar
sayfası gösterir.

### Geliştirme

```
uv run python -m pytest            # birim, güvenlik ve uçtan uca testler
uv run python -m ruff check .
npm --prefix web test              # arayüz testleri (Vitest)
npm --prefix web run lint
```

GitHub Actions her gönderimde bu denetimleri Windows ve Ubuntu'da çalıştırır
([ci.yml](.github/workflows/ci.yml)).

### Güvenlik ve çevrimdışı istisnalar

Belgeler hiçbir sunucuya yüklenmez; bilinen üç dış ağ istisnası şeffaf biçimde belgelenmiştir:

- **Microsoft Edge (Windows):** HTML/Markdown baskısı ve masaüstü penceresinde kullanılan Edge kendi
  Microsoft hizmetlerine bağlanabilir; ağ çıkışı testlerinde bu trafikte belge içeriğinin olmadığı
  doğrulanmıştır. (Linux'ta Chrome/Chromium/Edge kullanılır.)
- **MiKTeX (Windows, LaTeX → PDF):** eksik paketleri CTAN'dan otomatik indirebilir; belge içeriği
  gönderilmez ve istenirse arayüzdeki "Çevrimdışı derle" seçeneği ya da `toolia latex --cevrimdisi`
  kullanılabilir.
- **İsteğe bağlı güncelleme denetimi:** yalnızca kullanıcı açıkça tetiklediğinde GitHub Releases
  sayfasına bağlanır.

### Belgeler

- [Kullanım kılavuzu](docs/KULLANIM.md): ekranlar, komut satırı, telefon modu, sorun giderme,
  ayrıntılı kurulum
- [Güvenlik politikası](SECURITY.md) ve [güvenlik kuralları](GUVENLIK_KURALLARI.md)
- [Güvenlik sertleştirme planı](GUVENLIK_PLANI.md)
- [Proje planı](PLAN.md) ve [değişiklik günlüğü](CHANGELOG.md)

### Lisans

[GNU AGPL v3](LICENSE). PyMuPDF ve Ghostscript de AGPL lisanslıdır; paketteki bileşenlerin
lisansları `LISANSLAR.txt` dosyasındadır.
