# Toolia güvenlik kuralları

Bu depoda yazılan her kod bu kurallara uyar; insan ya da ajan fark etmez. Kural bir kodla
çelişirse kod düzeltilir. Kuralı değiştirmek gerekiyorsa bu dosya gerekçesiyle güncellenir ve
aynı commit'te ilgili otomatik engel de güncellenir.

Hedef: başkasından gelen bir dosyayı açmak, kullanıcının bilgisayarına, hesabına ya da verisine
zarar veremez. "Dosyalar internete çıkmaz" sözü her özellikte geçerlidir.

## Tehdit modeli

**Güvenilmeyen kaynaklar** (kod bunlardan gelen her şeyi saldırgan girdisi sayar):

1. **Dosya içeriği ve adı:** başkasından gelen PDF, Office, resim, HTML, Markdown, `.tex`,
   `.zip`. Zip içindeki adlar ve belgedeki yol başvuruları da buna dahil.
2. **Motor çıktısı:** belgenin etkileyebildiği her ara dosya (`.aux`, `.bcf`, `.log`, motorun
   ürettiği HTML/JSON). Belge bunları kendisi yazabilir.
3. **Tarayıcıda açılan herhangi bir web sitesi:** yerel sunucuya (`127.0.0.1:<port>`) istek
   atabilir; yanıtı okuyamasa da isteğin yan etkisi gerçekleşir.
4. **Aynı bilgisayardaki başka bir kullanıcı hesabı:** loopback'e bağlanabilir.
5. **Yerel ağ (telefon modu):** eşleşmiş ya da eşleşmemiş cihaz, ağı dinleyen biri.
6. **Dağıtım zinciri:** bağımlılıklar, gömülü Python, CI eylemleri, indirilen motorlar.

**Güvenilen:** bu bilgisayardaki kullanıcının kendi oturumu (yerel çerez) ve kendi ayarları.

**Motor varsayımı:** LibreOffice, Ghostscript, MuPDF, Tesseract, Chromium/Edge ve TeX
ele geçirilebilir kabul edilir. Onlara giden girdi daraltılır, ağ ve dosya erişimleri kısılır,
çıktıları güvenilmez sayılır.

## Kurallar

Her kuralda: **ne** yapılır, **nasıl** (kullanılacak yardımcı), **neden** (bulgunun kimliği,
ayrıntısı `GUVENLIK_DENETIM_RAPORU.md` ya da `GUVENLIK_PLANI.md`'de), **denetim** (otomatik
engel).

### K1. Yol: önce yazım, sonra dosya sistemi

- Belgeden, istekten ya da ayardan gelen yol, dosya sistemine verilmeden önce
  `toolia.safepath` ile denetlenir. Belgedeki göreli başvuru: `safe_relative(taban, ham)`.
  Ağ yolu denetimi: `is_network_path`. Sıra hep şudur: yazım denetimi → tabana ekleme →
  `resolve()` → `is_relative_to(taban)` → sembolik bağ denetimi.
- İstekteki URL yolu dosya aramak için kullanılmaz; sunulacak dosyalar açılışta bilinen bir
  sözlüğe toplanır (`api/app.py:_static_files`).
- `file:` adresi `browser.file_url_path` ile yola çevrilir; sunucu adlı ya da UNC yollu adres
  `None` döner.
- **Neden:** Windows'ta `\\sunucu\pay` ya da `//sunucu/pay` üzerinde `is_file()`, `resolve()`,
  `stat()` bile SMB bağlantısı açar ve kullanıcının NTLMv2 parola özetini gönderir. `Path(taban)
  / "//sunucu/x"` tabanı atar. (G-03, G-04, G-10, L-02, L-03)
- **Denetim:** `tests/test_safepath.py`, `tests/test_guvenlik_yerel.py`.

### K2. Yorumlayıcıya giden değer koda değil veriye konur

- PowerShell, cmd, sh, TeX, Ghostscript, makeindex, biber: betik ya da komut sabit kalır,
  değişken değer ayrı argüman ya da ortam değişkeni olarak geçer. PowerShell'de betik sabittir,
  değer `$env:TOOLIA_...` ile okunur (örnek: `kurulum._PsValues`, `native.pick_folder`).
- Komut satırı her zaman liste olarak verilir. Dosya adından önce, araç destekliyorsa `--`
  konur. `-`, `&`, `*`, `@`, `%` ya da boşlukla başlayan belge kaynaklı ad reddedilir ya da tam
  yola çevrilir.
- Tırnak kaçışı elle yazılmaz (`replace("'", "''")` gibi); değer kodun içine hiç girmez.
- **Neden:** PowerShell `’` (U+2019) karakterini de dize sonu sayar; `’` içeren yol komut
  çalıştırdı. Ghostscript `@dosya`yı seçenek dosyası okur. TeX baştaki boşluğu atlayıp `&`'i
  işler. (G-01, G-08, L-06)
- **Denetim:** `test_guvenlik_kurallari.py` (kabuk satırına değer gömme, elle kaçış), ruff
  `S602`, `S604`, `S605`.

### K3. Alt süreç tek kapıdan açılır

- Motorlar `toolia.proc` (`run`, `run_lines`, `spawn`) ile çalıştırılır: süre sınırı, iptal ve
  süreç ağacının öldürülmesi oradadır. Kabuk (`shell=True`) kullanılmaz.
- Program tam yolla çağrılır: Windows programları `engines.windows_program(engines.CMD)` gibi;
  motorlar `engines.find_on_path` ile (çalışma klasörüne bakmaz; Windows'ta yalnız `.exe` ve
  `.com`).
- Python alt süreci `-P` (ya da `-I`) ile ve geçici klasörde (`cwd=`) başlar.
- Motorun KENDİ çağırdığı yardımcı programlar da (MiKTeX'te `xdvipdfmx`, `mgs`, yazı tipi
  üreticileri) çalışma klasöründen bulunabilir. Belge klasöründe çalışan motor: (1) çalışma
  klasöründe program dosyası varsa çalıştırılmaz (`latex.PROGRAM_SUFFIXES`); (2) motorun adla
  çağırdığı yardımcı program seçenekle tam yola bağlanır ya da devre dışı bırakılır (örnek:
  XeLaTeX `-no-pdf` + `xdvipdfmx -D <tam yol>`, `latex.ps_conversion_command`).
- Belge işleyen motora giden ortam izin listesiyle kurulur; kullanıcının sırları ve motorun
  davranışını değiştiren değişkenler taşınmaz. Örnek: `latex.tex_environment` (TeX araçları) ve
  `engines.engine_environment` (LibreOffice, OCR, Ghostscript, Chromium/Edge). Yeni motor çağrısı
  aynı yolu izler.
- **Neden:** Windows adıyla çağrılan programı önce çalışma klasöründe arar; `.bat`
  sarmalayıcısı argümanları `cmd.exe`'den geçirir; `python -m` çalışma klasöründeki modülü
  yükler; LuaLaTeX `os.getenv` ile kullanıcının sırrını PDF'e yazdı; zip'le gelen projeye
  konan `mgs.exe` XeLaTeX derlemesinde çalıştı. (G-07, G-09, L-05, L-07)
- **Denetim:** `test_guvenlik_kurallari.py::SUBPROCESS_MODULES` (alt süreç açabilen modüllerin
  izin listesi), ruff `S602`, `S607`.

### K4. Belirsizlikte reddet

- Bulunamayan, okunamayan, ayrıştırılamayan ya da sınırı aşan şey reddedilir. "Kayıt yok, o
  zaman izin ver" yazılmaz. Testler üretim davranışını gevşeterek değil, fikstürle taklit
  ederek geçer (örnek: `tests/conftest.py::_loopback_peer`).
- **Neden:** süreç sahibi tabloda bulunamayınca izin veriliyordu, oturum çalındı (G-02).
  `.bcf` regex'le eşleşmeyince biber çalışıyordu (L-01).

### K5. Ayrıştırma gerçek ayrıştırıcıyla ve sınırla

- Güvenlik kararı veren ayrıştırma, biçimin gerçek ayrıştırıcısıyla yapılır (XML:
  `xml.etree`, önce DOCTYPE/ENTITY/XInclude reddi). Regex yalnız ön elemedir. Karar, hedef aracın
  gördüğüyle aynı veriye bakar (ad alanı, CDATA, yorum, kodlama).
- Her okuma bayt, adet, oran ve piksel sınırı taşır. Arşivde ad denetimi (`latex._check_part`),
  ortak kota (`ZipQuota`) ve sıkıştırma oranı; resimde piksel sınırı (`MAX_RENDER_PIXELS`).
- **Neden:** CDATA ya da UTF-16 ile saklanan kaynak regex'i atlattı (L-01); bellek ve disk
  tüketme yolları (M-01, M-02).

### K6. Motor çevrimdışı, dar ve belgeye kapalı çalışır

- Ağ: ölü vekil sunucu (`127.0.0.1:9`), Chromium'da `browser.OFFLINE_ARGS` ve
  `context.route` (açılır pencereler dahil), LibreOffice'te `office.harden_profile`, TeX'te
  `-no-shell-escape`, lualatex'te `--nosocket`.
- `context.route` tek başına yetmez: belgenin açtığı pencerenin ilk isteği arada bir ona gelmeden
  çıkar. Betiği çalışan belge bu yüzden `file://` kökeninde açılmaz; http kökeninden `file:` adresi
  hiç açılamaz. Tek istisna Markdown baskısı: orada yalnız kendi nonce'lu betiklerimiz çalışır.
- Sürüm: güvenlik açığı bilinen sürümler reddedilir (`engines.MIN_GHOSTSCRIPT`,
  `MIN_LIBREOFFICE`, `MIN_LUATEX`). Yeni motor eklenirken en düşük sürümü de eklenir.
  Belgenin kendisinin seçtirebildiği motor (ör. `% !TEX program = lualatex`), açığı bilinen
  sürümde kendiliğinden seçilmez.
- Belgenin getirdiği yapılandırma okunmaz (latexmkrc, biber.conf, makro): araçlar
  `--noconf` gibi seçeneklerle ve sabit çıktı yollarıyla çağrılır.
- Motor çıktısından okunan ad ve yol (K2'deki ilkeyle) güvenilmez girdi sayılır.
- **Neden:** (K1-K3 LaTeX denetimi, G-05, G-12, L-04, L-06)
- **Denetim:** `tests/test_guvenlik_motorlar.py`, `tests/test_guvenlik_office.py`,
  `tests/test_guvenlik_html.py`, `tests/test_guvenlik_html_kardes.py`,
  `test_guvenlik_kurallari.py::test_k6_only_markdown_opens_a_file_address`,
  `tests/guvenlik/ag_cikisi.py`.

### K7. Her API ucu bilinçli sınıflandırılır

- Yeni uç `tests/test_guvenlik_kurallari.py::ROUTES`'a `yerel` ya da `lan` olarak eklenir.
  - `yerel`: gövdenin başında `require_local(request, ...)`.
  - `lan`: eşleşmiş telefon da çağırabilir. Dosya ve iş sahibi yalıtımı depoda yapılır
    (`access.can_see`); cihaza host yolu, kullanıcı adı ve kasa yolu gösterilmez.
- Oturum ve köken denetimi `SessionGuard`'dadır: değiştiren istek kendi kökeninin `Origin`'i
  olmadan, hiçbir istek `Sec-Fetch-Site: same-site/cross-site` ile geçmez. Testler tarayıcı
  gibi `Origin` gönderir (`tests/conftest.py::_browser_origin`; gerçek sunucuya giden
  `httpx`/Playwright isteğinde elle). Kimlik doğrulamadan önce dosya sistemine ya da motora
  dokunulmaz. Gövde sınırı `RequestLimits`'tedir.
- Sahibe göre süzme, veriyi tutan yerde yapılır (`FileStore.get/delete`, `JobManager.get`,
  `PreviewAssets`); uçtaki denetim tek başına yetmez. Uzun süren yanıt (SSE) oturumu her turda
  yeniden denetler.
- **Neden:** oturumsuz uç UNC sızdırdı (G-03); şablon klasörü ortaktı, telefon bilgisayarın
  şablonlarını okuyup silebiliyordu (G-11); `127.0.0.1:3000`'deki başka yerel site Strict
  çerezle GET atabiliyordu, önizleme resim tablosu ortaktı (M-03).
- **Denetim:** `test_guvenlik_kurallari.py::test_k7_every_api_route_is_classified`,
  `tests/test_guvenlik_lan.py`.

### K8. Güvenilmeyen içerik uygulamanın kökeninde çalışmaz

- Kullanıcı dosyası `SANDBOX_CSP`, `nosniff` ve `attachment` ile sunulur.
- Belgeden üretilen HTML her zaman CSP ile (nonce) yazılır; betik izni yalnız kendi
  betiklerimizedir. Yeni bir önizleme, güvenilmeyen içeriği uygulamayla aynı kökende
  çalıştırmaz.
- Önizlemede kaynak izinleri (CSP) dar tutulur: ham HTML izin listesiyle temizlenir
  (`markdown.parser.sanitize_html`), çerçeve `sandbox="allow-scripts"` ile opak kökende
  (`allow-same-origin` olmadan) `postMessage` üzerinden çalışır, betik yalnız nonce'lu.
- **Neden:** notun `<img src="/api/...">` veya `<meta http-equiv="refresh">` etiketi uygulamanın
  kökenine oturumlu istek/yönlendirme yaptırabiliyordu (G-06, kapandı).

### K9. Ağa yalnız kullanıcı isteyince çıkılır

- Ağa çıkabilen modüller `test_guvenlik_kurallari.py::NETWORK_MODULES`'ta gerekçesiyle
  listelidir. Yeni ağ isteği: kullanıcının açık eylemiyle, sabit `https` adresine, belge
  içeriği göndermeden.
- **Denetim:** `NETWORK_MODULES`, `tests/guvenlik/ag_cikisi.py`, ruff `S310`.

### K10. Sırlar ve kişisel bilgi

- Belirteç `secrets` ile üretilir, `secrets.compare_digest` ile karşılaştırılır. PDF parolası
  yalnız bellekte tutulur, günlüğe yazılmaz.
- Hata iletisinde ve telefona giden yanıtta host dosya yolu ve kullanıcı adı gösterilmez.
  Cihaza giden hata ve iş iletileri `access.redact`'tan geçer (`app._app_error`, `_unexpected`,
  `routes_jobs.job_view`); yeni bir yanıt kapısı da aynısını yapar.
- Betiği çalışan belgeyi (HTML) tarayıcıda açan kod onu, komut satırından gelse bile, `file://`
  adresinden değil sanal kökenden sunar (`browser.VIRTUAL_ORIGIN`): belgenin betiği
  `location.href` ile yolu okuyabilir, açtığı pencere de K6'daki gibi ağ paylaşımına ulaşabilir.
- Sayfa betiğinin sonucu `window` üzerinde aranırken yalnız kendi özelliğe bakılır
  (`hasOwnProperty`); belgedeki `id`'li öğe aynı adla görünür (DOM clobbering).

### K11. Dağıtım zinciri

- Bağımlılık `uv.lock` ve `web/package-lock.json` ile sabittir; yeni bağımlılık gerekçeyle ve
  bakımı süren bir paketle eklenir. CI `pip-audit` ve `npm audit` çalıştırır.
- GitHub Actions eylemleri 40 karakterlik commit SHA'sına sabitlenir, etiket yorumda durur
  (`uses: actions/checkout@<sha>  # v4`).
- Gömülü Python güvenlik desteği süren bir sürümdür (bilinen borç G-13); indirilen her şey
  sabit SHA-256 ile doğrulanır: Python zip'i `derle.PY_SHA256` (+ PSF imzası), Python
  paketleri kilit dosyasındaki özetlerle (`uv pip install --require-hashes`). Pakete giren
  motorların sürümü `toolia-kurulum.json`'a yazılır; açığı bilinen Ghostscript pakete girmez.
- Dependabot (uv, npm, eylemler) haftalık PR açar; CodeQL ve haftalık CI koşusu yeni açıkları
  yakalar.
- `pip-audit` istisnası yalnız düzeltilmiş sürümü olmayan ve Toolia'nın ulaşmadığı kod için,
  `IGNORED_VULNS`'e gerekçesiyle eklenir; paket sürümü değişince test istisnayı kaldırmayı ister.
- **Denetim:** `test_guvenlik_kurallari.py` içindeki `test_k11_*`.

### K12. Kanıtla düzelt, testle kilitle

- Güvenlik düzeltmesinin sırası: zararsız kanıt → eski kodda kırmızıya dönen test →
  düzeltme → test yeşil → tam takım yeşil → belge.
- Tehlikeli testler zararsızdır. Ağ için yalnız `127.0.0.1` üzerindeki dinleyici ya da
  yönlendirilmeyen `192.0.2.1` kullanılır. Dosya sistemi casusu, ağ yoluna dokunulunca kaydedip
  durur (`tests/test_safepath.py::no_network_fs`). Gerçek veri klasörü kullanılmaz.
- Bir hata ailesi ikinci kez görülürse bu dosyaya kural ve `test_guvenlik_kurallari.py`'ye engel
  eklenir.

## Yeni özellik ya da değişiklik: kod yazmadan önce

Planda (ya da commit mesajında) şu altı sorunun cevabı yazılır. Tamamlanma ölçütü: her soru
cevaplı ve "dokunur" diyen her cevabın yanında uyduğu kuralın numarası var.

1. Girdiyi kim verir? (Tehdit modelindeki hangi kaynak?)
2. Girdi hangi yorumlayıcıya, motora ya da dosya sistemi çağrısına ulaşır? (K1, K2, K5, K6)
3. O motor ağa ve diske ne kadar erişebilir? (K6, K9)
4. Telefon modunda açık mı; açıksa sahip yalıtımı nerede? (K7)
5. Belirsiz durumda (bulunamadı, okunamadı, sınır aşıldı) ne olur? (K4)
6. Hangi kanıt testi yazılacak? (K12)

## Açık bulununca

1. Zararsız bir kanıtla doğrula (K12).
2. Eski kodda kırmızıya dönen testi yaz.
3. Kök nedeni düzelt ve aynı ailenin diğer yerlerini de tara (aynı çağrı, aynı kalıp).
4. Testi ve tam takımı yeşile çek.
5. `GUVENLIK_PLANI.md` günlüğüne ve `CHANGELOG.md`'ye yaz.
6. Aile tekrar ediyorsa K12'nin son maddesini uygula.

## Otomatik engeller

| Engel | Ne yakalar |
|---|---|
| ruff `S` kuralları (`pyproject.toml`) | `shell=True`, tam yolsuz program, güvensiz XML/YAML/pickle, `eval`, sabit parola, `0.0.0.0`, `urlopen` |
| `tests/test_guvenlik_kurallari.py` | alt süreç ve ağ izin listeleri, kabuk satırına değer gömme, elle tırnak kaçışı, API ucu sınıflandırması |
| `tests/test_guvenlik_*.py`, `tests/test_safepath.py` | bulunmuş her açığın geri gelmesi |
| CI (`.github/workflows/ci.yml`) | yukarıdakilerin hepsi, `pip-audit`, `npm audit` |

İstisna gerektiğinde: satırda `# noqa: Sxxx` ve aynı satırda ya da bir üstünde gerekçe; izin
listesine ekleme yine gerekçeyle. Engel kırmızıya döndüğünde önce kod kurala uydurulur.

## Bilinen borç

Bu alanlara dokunan değişiklik borcu büyütmez; fırsat varsa kapatır. Ayrıntı ve öneri:
`GUVENLIK_DENETIM_RAPORU.md`.

- **Windows TeX:** MiKTeX `\input{//sunucu/...}` ile UNC açabiliyor (Toolia'nın kodunda değil,
  motorun içinde). Çözüm: yalıtılmış süreç ya da açık uyarı. Kullanıcı kararı.
- **LuaLaTeX dosya okuması:** Linux'ta (TeX Live) LuaLaTeX ve makeindex `openin_any=r` ile
  çalışıyor (`p` ile luaotfload ve `-s nomencl.ist` mutlak yoldan okuyamayıp düşüyor); LuaLaTeX
  belgesi proje dışındaki dosyayı mutlak yoldan okuyabilir (MiKTeX'te zaten öyle). pdfLaTeX ve
  XeLaTeX `p`'de. Çözüm yalıtım katmanı.
- **Pillow CVE-2026-137940:** 13.0.0'da düzeltilmiş sürüm yok (27 Aralık 2026). Açık yalnız
  `PIL.ImageMath` bölme ve mod işleminde; Toolia kullanmıyor (testle denetlenir), CI'da istisna.
- **G-13 (kalan):** gömülü Python 3.11.9 (3.11 için python.org son Windows ikilisi; güvenlik
  desteği Ekim 2027'de biter). Tüm tekerleklerin `cp313` desteği doğrulandı; Python 3.13 geçişi
  1.0.1 adayı.
- **M-02 (kalan):** `pdf2docx`'te tek sayfanın içi kesilemiyor (aynı süreçte çalışıyor).
- **M-04 (kalan):** CLI'de yerinde LaTeX derlemesi (program dosyası olmayan klasörlere yazabilir).
- **L-07 (kalan):** TeX Live'da (Linux) xdvipdfmx şablonu kabuktan geçer; dosya adı tek
  tırnakla korunuyor (TeX Live'ın kendi şablonu gibi), adında `'` olan EPS'de kaçış mümkün.
  MiKTeX'in kendi `mgs.exe`'si (9.25) artık çağrılmıyor ama diskte duruyor.
- **Yalıtım katmanı yok:** motorlar kullanıcı hesabının tüm yetkisiyle çalışıyor. Uzun vadeli
  hedef: ağsız ve dosya erişimi kısıtlı süreç (Windows AppContainer, Linux bubblewrap).

Kapatılan borç bu listeden silinir ve `GUVENLIK_PLANI.md` günlüğüne yazılır.

## Belgelerin rolü

- **Bu dosya:** kalıcı kurallar. Tek kaynak budur.
- **`GUVENLIK_PLANI.md`:** geçmiş, gerekçe ve kabul edilen riskler (günlük).
- **`*_RAPORU.md`:** denetimlerin o günkü anlık görüntüsü.
