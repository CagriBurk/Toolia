# Güvenlik sertleştirme planı (2026-11-21)

> Bu dosya geçmiş ve gerekçe günlüğüdür. Yeni kodun uyacağı kalıcı kurallar
> `GUVENLIK_KURALLARI.md`'de (2026-11-30'dan beri).

Dal: `guvenlik-sertlestirme`. Arayüz yenilemesi aynı anda `arayuz-revizyon` dalında sürdü.

## Çalışma kuralları

1. **Önce kanıt, sonra düzeltme.** Her adım zararsız bir kavram kanıtıyla (PoC) başlar. Açık
   doğrulanmazsa düzeltme yazılmaz, adım "doğrulanmadı" diye kapanır.
2. Her düzeltmenin PoC'yi otomatikleştiren bir **regresyon testi** olur (`tests/test_guvenlik_*.py`).
3. Denemeler yalnızca geçici klasörde yapılır (`LOCALAPPDATA` geçici bir klasöre yönlendirilir). Gerçek
   `%LOCALAPPDATA%\Toolia` klasörüne dokunulmaz. Ağ denemeleri yalnızca 127.0.0.1 üzerindeki
   dinleyiciyle yapılır.
4. Her adım ayrı commit olur. Commit'ten önce şunlar çalışır: ruff, tam pytest, vitest (arayüz
   değiştiyse) ve build.
5. **Arayüz (`web/`) dosyalarına en az dokunulur.** Dokunmak gerekirse adımda ayrıca yazılır;
   birleştirmeden önce `arayuz-revizyon` dalıyla çakışma kontrol edilir.
6. Dal bitince `main`'e `--no-ff` ile birleştirilir ve yeni sürüm (0.13.0) çıkar.

## Adımlar (önem sırasıyla)

### Adım 1 — Gönder menüsü: dosya adıyla komut çalıştırma 🔴
- **Sorun:** `pdfe-cevir.cmd` ve `jpge-cevir.cmd` dosya yollarını `%*` ile cmd.exe'ye veriyor.
  Gezgin, boşluk içermeyen yolları tırnak içine almıyor. Bu yüzden `x&calc&.pdf` adlı dosya
  komut çalıştırabilir.
- **Kanıt:** `deneme&calc&.pdf` dosyası hazırlanır. Kullanıcı Gezgin'de bu dosyayı seçip
  Gönder → PDF'e çevir der. Hesap makinesi açılırsa açık doğrulanmış olur.
- **Düzeltme:** Gönder kısayolları `.cmd` yerine doğrudan `python.exe -I -m toolia gonder --bekle`
  komutunu çalıştırır. Gezgin argümanları CreateProcess ile verir, arada cmd olmaz. Hata olunca
  pencerenin açık kalmasını (`pause`) Python sağlar (`--bekle`). Paketten iki `.cmd` dosyası
  kaldırılır; kurulum eski kısayolların üzerine yazar. Geliştirme ortamındaki `.bat` dosyaları ve
  `kurulum/kisayollar.ps1` aynı biçime getirilir.
- **Test:** `&`, `^`, `%`, `!` ve `,` içeren dosya adlarıyla `gonder`; kısayol hedefinin `.cmd`
  olmadığının denetimi.
- **Dosyalar:** `paket/derle.py`, `src/toolia/kurulum.py`, `src/toolia/cli.py`, `*.bat`,
  `kurulum/kisayollar.ps1`.

### Adım 2 — LibreOffice: dış bağlantılar, makrolar, yerel dosya okuma 🔴
- **Sorun:** Her çağrıda açılan taze profil LibreOffice'in varsayılanlarıyla geliyor:
  `BlockUntrustedRefererLinks=false`, `MacroSecurityLevel=2`, `DisableMacrosExecution=false`.
  Ağ tarafında da hiçbir kısıt yok.
- **Kanıt:** 127.0.0.1'de bir HTTP dinleyicisi açılır. Aşağıdaki belgeler Toolia'nın kendi
  dönüştürme işleviyle çevrilir:
  - (a) uzak resim içeren docx;
  - (b) uzak resim içeren odt;
  - (c) yerel dosyaya bağlı bölüm (`section-source`) içeren odt;
  - (d) `WEBSERVICE()` içeren xlsx;
  - (e) DDE bağlantısı içeren belge;
  - (f) dış şablon bağlantısı (`attachedTemplate`) içeren docx;
  - (g) Basic makrolu docm/odt.

  Dinleyiciye istek gelmesi ya da yerel dosyanın metninin PDF'te görünmesi açığı doğrular.
- **Düzeltme (iki katman):**
  1. Taze profile çalışmadan önce bir `registrymodifications.xcu` yazılır. İçeriği:
     - makrolar tümüyle kapalı (`DisableMacrosExecution=true`, `MacroSecurityLevel=3`);
     - `BlockUntrustedRefererLinks=true`;
     - Writer ve Calc'ta "bağlantıları güncelle" seçeneği `asla`.
  2. Kanıt hâlâ sızıntı gösterirse: çeviriden önce kopya üzerinde dış hedefler temizlenir.
     OOXML'de `TargetMode="External"` ilişkileri, ODF'de pakete ait olmayan `xlink:href`
     değerleri kaldırılır. Kullanıcıya "dış bağlantılar çevrimdışı olduğu için yüklenmedi"
     uyarısı gösterilir.
- **Test:** (a)–(g) belgelerinin hepsi dinleyiciye sıfır istekle ve yerel dosya metni olmadan
  çevrilir. LibreOffice kurulu değilse test atlanır (CI'da yok).
- **Dosyalar:** `src/toolia/convert/office.py` (ve gerekirse yeni `convert/office_temizle.py`).

### Adım 3 — HTML → PDF: `file://SUNUCU/` ile izin denetiminden kaçma 🟠
- **Sorun:** `browser.file_url_path` URL'nin sunucu adını (`netloc`) atıyor. Belgedeki betik
  `location.href` ile kendi yolunu öğrenip `file://saldirgan/C:/.../kendisi.html` adresini
  kurabilir. Denetim bunu "kendi dosyası" sanır. Tarayıcı bu adresi UNC/SMB olarak açarsa
  bağlantı proxy'yi atlar: NTLM özeti sızar ve "dosyalar internete çıkmaz" vaadi bozulur.
- **Kanıt:** `route` kararları kaydedilir; bu adrese izin verildiği gösterilir. Edge'in dışarı
  bağlanmaya çalışıp çalışmadığı süreç bağlantıları izlenerek ölçülür. Bunun için yönlendirilemeyen
  belgeleme adresi (192.0.2.1) kullanılır; dışarıya gerçekten bir şey gitmez.
- **Düzeltme:** `netloc` boş ya da `localhost` değilse ve yol UNC biçimindeyse (`\\`) adres
  reddedilir. Aynı denetim Markdown baskısında da geçerli olur. Ek olarak tarayıcıya
  `--disable-file-system`-benzeri ek bayraklar uygulanabilir mi araştırılır.
- **Test:** `file://host/...`, `file:////host/...`, `file://localhost/...`, `%5C%5Chost` gibi
  kodlanmış biçimler için birim testleri, ayrıca gerçek tarayıcıyla bir uçtan uca test.
- **Dosyalar:** `src/toolia/convert/browser.py`.

### Adım 4 — Ağ çıkışı denetimi: "dosyalar internete çıkmaz" vaadinin ölçülmesi 🟠
- Bütün dönüşüm türleri (PDF araçları, OCR, sıkıştırma, Office, HTML, MD, resim) sırayla
  çalıştırılır. Bu sırada `python`, `soffice.bin`, `gswin64c`, `tesseract` ve `msedge` süreçlerinin
  TCP/UDP bağlantıları izlenir.
- 127.0.0.1 dışında bir bağlantı görülürse ayrı bir adım olarak düzeltilir.
- Çıktı: tekrar çalıştırılabilir bir betik (`tests/guvenlik/ag_cikisi.py`, elle çalıştırılır).

### Adım 5 — Telefon modu (LAN) 🟠 — **kullanıcı kararı gerekiyor**
- **Sorun:** Bağlantı düz HTTP. Eşleştirme belirteci URL'de, oturum çerezi ve dosyalar Wi-Fi'de
  şifresiz gidiyor. Cihaz oturumu IP'ye bağlı değil ve süresi dolmuyor. Eşleşmiş cihaz bütün
  dosyaları görüyor.
- **Kanıt:** Bir cihaz eşleştirilir, çerezi başka bir istemciden (başka IP taklidiyle) kullanılır
  ve bütün dosyaların listelenip indirilebildiği gösterilir.
- **Önerilen düzeltme (arayüze az dokunur):**
  1. Cihaz oturumu eşleştiği IP'ye bağlanır.
  2. Oturumların süresi dolar (ör. 8 saat).
  3. Telefon modu belirli bir süre sonra kendiliğinden kapanır.
  4. Eşleşmiş cihaz yalnızca kendi yüklediği dosyaları ve onlardan üretilenleri görür.
  5. Ayarlar'da "yalnızca güvendiğin ağda aç" uyarısı gösterilir.
- **Seçenek:** HTTPS (kendinden imzalı sertifika). Telefonlar sertifika uyarısı gösterir;
  kullanıcı deneyimini bozar. Kararı kullanıcı verir.
- **Dosyalar:** `api/security.py`, `api/app.py`, `storage.py` (dosyanın sahibi alanı), Ayarlar
  sayfasında küçük bir metin.

### Adım 6 — Bağımlılık ve motor açıkları 🟡
- `pip-audit` (uv.lock) ve `npm audit` (web) çalıştırılır; bulunan açıklar için sürümler
  yükseltilir.
- Paketteki Ghostscript 10.08, Tesseract 5.4 ve kullanıcının kurduğu LibreOffice sürümü CVE
  listeleriyle karşılaştırılır. Motor taramasına **en düşük güvenli sürüm** denetimi eklenir:
  eski LibreOffice ya da Ghostscript varsa Ayarlar'da uyarı gösterilir.
- Paketteki Python 3.11.9, artık ikili güvenlik sürümü almayan bir dal. Daha yeni bir gömülü
  Python'a geçiş araştırılır (ayrı karar).
- CI'a `pip-audit` ve `npm audit --omit=dev` işleri eklenir.

### Adım 7 — Kaynak tüketme (DoS) 🟡
- **Kanıt:** zip bombası docx/xlsx, 100 000 sayfalık PDF, dev boyutlu ve bozuk HEIC, iç içe
  KaTeX formülü, çok sayıda eşzamanlı iş. Uygulama ayakta kalıyor mu, bellek ve disk ne oluyor?
- **Düzeltme (gerekirse):** Office kapsayıcılarında açılmış toplam boyut ve sıkıştırma oranı
  sınırı; PDF sayfa sınırı; eşzamanlı ağır iş sınırı.

### Adım 8 — Yerel sunucu sertleştirmesi 🟢
- Origin denetimi yalnızca host'a değil, tam kökene (şema + host + port) bakar. Arayüzün yeniden
  başlatmadan sonraki yoklaması (`restart.ts`) GET olduğu için etkilenmez; yine de denenir.
- Paylaşılan makineler (RDP, çok kullanıcılı): yerel bağlantıya otomatik oturum veriliyor. Windows'ta
  bağlanan sürecin sahibi denetlenebilir mi araştırılır; olmazsa README'de açıkça belgelenir.
- Uygulamanın kendi API'sine karşı genel testler: çerezsiz, sahte Host'lu ve sahte Origin'li
  istekler, dosya kimliği oynama, sürüm (`v=`) oynama, ZIP adı.

### Adım 9 — Dağıtım bütünlüğü 🟢
- Release'e `SHA256SUMS.txt` eklenir; README'ye ve OKUBENI'ye "indirdiğin zip'i nasıl doğrularsın"
  bölümü yazılır.
- Kod imzalama sertifikası: maliyet ve fayda notu (karar kullanıcının).

## Durum

| Adım | Kanıt | Düzeltme | Test | Commit |
|---|---|---|---|---|
| 1 Gönder menüsü | ✅ doğrulandı (calc açıldı) | ✅ | ✅ `test_guvenlik_gonder.py` | f21010b; Gezgin'de yeniden denendi ✅ |
| 2 LibreOffice | ❌ doğrulanmadı (26.8 sızdırmadı) | derinlemesine savunma | ✅ `test_guvenlik_office.py` | bu commit |
| 3 HTML file://host | ✅ doğrulandı (SMB SYN → 192.0.2.1:445) | ✅ | ✅ `test_guvenlik_html.py` | bu commit |
| 4 Ağ çıkışı | ⚠️ belge içeriği çıkmıyor; Edge'in kendi Microsoft trafiği var | kabul + belgelendi (README, OKUBENI) | `tests/guvenlik/ag_cikisi.py` | bu commit |
| 5 Telefon modu | ✅ (testler eski kodda kalıyor) | ✅ A | ✅ `test_guvenlik_lan.py` | bu commit |
| 6 Bağımlılıklar | ✅ çalışma klasöründen motor (yeni bulgu) | ✅ | ✅ `test_guvenlik_motorlar.py` | bu commit |
| 7 DoS | ✅ Office zip bombası (+401 MB / 398 KB) | ✅ | ✅ `test_guvenlik_dos.py` | bu commit |
| 8 Yerel sunucu | ✅ Origin portu, başka Windows kullanıcısı | ✅ | ✅ `test_guvenlik_yerel.py` | bu commit |
| 9 Dağıtım | – (önlem) | ✅ SHA-256 | ✅ `test_guvenlik_dagitim.py` | bu commit |

## Notlar

- **Adım 1, kalan küçük risk (2026-12-05 kapandı, M-06):** geliştirici kurulumundaki `baslat.bat`
  `%*` aktarıyordu (masaüstündeki "Toolia" simgesine dosya sürüklenirse etkili). Artık argüman
  almıyor; port ve telefon modu `uv run python -m toolia serve --port …` ile.
  `test_guvenlik_kurallari.py::test_k2_batch_files_never_expand_arguments` depodaki her toplu iş
  dosyasını denetler (eski kodda kırmızı).
- **Adım 1, güncellemeye etkisi:** Kurulum her güncellemede klasörü silip yeniden kopyalar ve
  kısayolları baştan yazar. Bu yüzden eski `pdfe-cevir.cmd` / `jpge-cevir.cmd` dosyaları ve onlara
  giden kısayollar 0.13.0'a güncellenince kendiliğinden gider. **0.12.x kullanan herkes
  güncellemeli;** o zamana kadar Gönder menüsü yalnızca güvenilen dosyalarda kullanılmalı.
- **Adım 2, kanıt sonucu (LibreOffice 26.8.2.2):** Uzak resimli ODT, yerel dosyaya bağlı
  bölümlü ODT, WEBSERVICE'li ODS ve XLSX, LibreOffice'in kendi ürettiği dış ilişkili
  (`TargetMode="External"`) resimli DOCX, `INCLUDEPICTURE`'lı DOCX ve RTF: 127.0.0.1'deki
  dinleyiciye **sıfır istek**, kanarya metni PDF'e **girmedi**. Bağlantılar `.fodt` çıktısında
  duruyordu, yani belgeler geçerliydi; LibreOffice başsız dönüşümde onları yüklemiyor (yerel
  resmi bile). `INCLUDEPICTURE` alanını hiç içe almıyor. Açılışta çalışan Basic makrosu
  çalışmadı; ancak makro güvenliği düşük profilde de çalışmadığı için bu kontrol **belirsiz**
  kaldı (`--convert-to` açılış olaylarını tetiklemiyor olabilir).
- **Adım 2, yapılan:** Bulgu doğrulanmadığı hâlde, ucuz olduğu ve kullanıcının kurduğu LibreOffice
  sürümünün varsayılanlarına güvenilemeyeceği için taze profile ayarlar açıkça yazılıyor:
  makrolar kapalı, `BlockUntrustedRefererLinks`, Writer/Calc bağlantı güncelleme "asla", Calc
  açılışta yeniden hesaplama "asla". Kalan önlem adım 6'da: en düşük güvenli LibreOffice sürümü
  denetimi. Belgedeki dış hedefleri çeviriden önce temizleme (planlanan 2. katman) gerekmedi.
- **Adım 3, kanıt (Edge, `print_html(confine=True)` — arayüzün kullandığı yol):** Betik
  `file://192.0.2.1` + `location.pathname` istedi; denetim izin verdi; Windows (System, PID 4)
  192.0.2.1:445'e SMB bağlantısı açmaya çalıştı (`SYN_SENT`). Markdown baskısı da aynı açığı
  taşıyordu (ham `<img src="file://SUNUCU/<notun resminin yolu>">`; testle gösterildi).
  Düzeltme: sunucu adı boş ya da `localhost` olmayan `file:` adresleri reddedilir. Testler eski
  kodda kalıyor, yeni kodda geçiyor; 192.0.2.1'e bağlantı yok.
- **Adım 4, ölçüm (`tests/guvenlik/ag_cikisi.py`, 12 dönüşüm türü):** PyMuPDF, Ghostscript,
  OCR (ocrmypdf + Tesseract), pdf2docx, openpyxl, Pillow ve LibreOffice **hiç dışarı
  bağlanmadı**. Belgenin kendi dış istekleri (HTML'de http/https resim, CSS, fetch, WebSocket,
  sendBeacon, `file://SUNUCU`; Markdown'da uzak resimler) **engellendi**.
  **Ama Edge, her baskıda ana süreçten `outlook.office365.com` / `substrate.office.com`
  (40.101.x, 40.104.x, 52.97.x) adreslerine HTTPS bağlantısı açıyor**; düz metin baskısında da.
  Bu trafik Chromium'un ağ katmanında görünmüyor (ayrıntılı günlükte yok), Windows'un sistem
  ağ katmanından gidiyor; bu yüzden ölü proxy onu durdurmuyor. `--inprivate`, `--guest` ve
  `--disable-features=msImplicitSignin` işe yaramadı. Belge içeriği bu bağlantıda değil
  (belgenin bütün istekleri engelli), ama "uygulama internete bağlanmaz" vaadi Edge kullanıldığında
  tam değil. Edge'in ağ katmanından geçen kendi arka plan istekleri (Bing, `edge.microsoft.com`)
  proxy'de düşüyor. Karar kullanıcıda (seçenekler sohbette).
- **Adım 4, not:** İkinci bir `--disable-features` bayrağı Playwright'ın kendi listesini ezer
  (Chromium son değeri alır); Edge bayrağı eklenecekse iki liste birleştirilmeli.
- **Adım 5, karar:** A (IP'ye bağlı ve süreli oturum, kendiliğinden kapanma, cihaz yalnızca kendi
  dosyalarını görür, güvenilen ağ uyarısı); HTTPS şimdilik yok. Kullanım: şimdilik arkadaşlar,
  büyütme planlanıyor — müşterilere yayılmadan önce HTTPS yeniden değerlendirilmeli.
- **Adım 5, yapılan (A):** Cihaz oturumu eşleştiği IP'ye bağlı, 8 saat sonra düşer; QR 10 dakika
  geçerli (arayüz zaten 3 sn'de bir yeniliyor); bu bilgisayarın oturumu telefon modunda yalnızca
  loopback'ten geçerli. Yeni `toolia.access`: isteğin sahibi `SessionGuard`'da bağlama yazılır;
  depo (`get`/`list`) ve işler (`get`/`list`/`submit`) süzer, iş başlatanın kimliğiyle çalışır,
  çıktılar ona yazılır. Cihaz başkasının dosyasını, imzasını, işini göremez (404 / "İş
  bulunamadı"); Obsidian kasası cihaza kapalı. Temizlik her zaman tam erişimle çalışır (görünmeyen
  dosya "kayıtsız klasör" sanılıp silinmesin). Arayüze dokunulmadı: "şifresiz HTTP, yalnızca
  güvendiğin Wi-Fi" uyarısı Ayarlar'da zaten vardı.
- **Adım 5, plandan sapma:** "Telefon modu kendiliğinden kapanır" sunucuyu kapatmak yerine
  oturum ve QR süreleriyle sağlandı: 8 saat sonra hiçbir cihaz erişemez, sunucu yalnızca kilit
  sayfasını gösterir. Ayar dosyasındaki `lan = true` kullanıcının seçimi olduğu için değiştirilmedi.
- **Adım 5, kalan:** Trafik hâlâ şifresiz (ağı dinleyen, aktarılan dosyaların içeriğini görebilir;
  aynı IP'yi taklit edebilen biri 8 saat içinde oturumu kullanabilir). Şablonlar (Markdown
  "Şablon ekle") cihazlarla ortak kaldı: düşük hassasiyet. Kullanıcı büyütmeyi planlıyor:
  müşterilere açılmadan önce HTTPS yeniden değerlendirilmeli.
- **Adım 4, karar (2026-11-21):** Edge trafiği kabul edildi ve belgelendi (README "Bilinen
  istisna", paket OKUBENI). Pakete kendi Chromium'unu eklemek sonra konuşulacak.
- **Adım 6, tarama (2026-11-21):** `pip-audit` (kilit dosyası, 220 paket): bilinen açık yok.
  `npm audit --omit=dev`: yok. Geliştirme araçlarında (eslint zinciri, `minimatch`) 9 orta düzey;
  pakete girmez. `package-lock.json` arayüz dalıyla birleştirmeden sonra güncellenecek (çakışma
  olmasın). CI'a `guvenlik` işi eklendi (pip-audit 2.10.1 sabit sürüm + npm audit).
- **Adım 6, yeni bulgu ve düzeltme:** Python 3.11'de Windows'ta `shutil.which` önce çalışma
  klasörüne bakıyor: oraya bırakılmış sahte `soffice.com` / `gswin64c.exe` gerçek motorun önüne
  geçti (doğrulandı). Etkisi: komut satırı İndirilenler gibi bir klasörde çalıştırılırsa sahte
  program çalışır; kurulu uygulamada çalışma klasörü kurulum klasörü olduğu için düşük. Motorlar
  ve LibreOffice kurulumundaki `winget` artık `engines.find_on_path` ile yalnızca PATH'teki mutlak
  klasörlerde aranıyor.
- **Adım 6, sürüm uyarısı:** LibreOffice < 26.2 (desteklenmeyen dal) ve Ghostscript < 10.06.0
  (CVE-2025-59798…59801) için Ayarlar'da uyarı. Motoru "eksik" yapmaz (yeni `warnings` alanı,
  API'de `problems` ile birlikte gösterilir; arayüz değişmedi). Eşikler `engines.py` başında.
- **Adım 6, açık karar — paketteki Python 3.11.9:** İkili güvenlik sürümü almayan dal. 3.11.9'dan
  sonra kapatılan açıklar ağırlıkla `tarfile`, `email`, `http.cookies`, `zipfile.Path`, `urllib`
  içinde; Toolia güvenilmeyen girdide yalnızca `urlparse` kullanıyor ve adım 3'teki denetim
  sunucu adlı her `file:` adresini reddettiği için etkilenmiyor. Öneri: bir sonraki büyük paket
  değişikliğinde gömülü Python'u desteklenen bir dala (3.13/3.14) taşı; bütün bağımlılıkların
  tekerlekleri ve Akıllı Uygulama Denetimi yeniden denenmeli.
- **Adım 7, kanıt:** 398 KB'lık docx'in belgeye bağlı olmayan `word/header9.xml` parçası (400 MB
  boşluk) font denetiminde Toolia sürecinde belleğe açıldı (+401 MB; LibreOffice dönüşümü bittikten
  SONRA). xlsx sayfa sayımında aynısı. Düzeltme: zip parçaları en fazla 64 MB okunur (büyük parça
  atlanır); açılınca 1 GB'ı ve 100:1 oranı aşan Office dosyası LibreOffice'e verilmeden reddedilir.
  Ölçüm sonrası: 0 MB.
- **Adım 7, korunan:** Resim bombası (20000×20000 PNG) Pillow sınırıyla anında reddediliyor (0 MB).
- **Adım 7, kalan (düşük):** 400 MB'a açılan PDF içerik akışı bellek kullanmıyor (MuPDF akışla
  işler) ama küçük resim / inceleme başına ~15 sn işlemci harcatıyor (399 KB dosya). Yalnızca o
  dosyanın önizlemesi yavaşlar; MuPDF çağrısı Python'dan kesilemez. Tam çözüm PDF'leri ayrı
  süreçte açmak (büyük mimari değişiklik); şimdilik kabul.
- **Adım 8, yapılan:** (1) Değiştiren isteklerde Origin artık Host başlığıyla birebir (şema +
  sunucu + port) aynı olmalı; önce yalnızca sunucu adı karşılaştırılıyordu (`127.0.0.1:3000`
  geçiyordu). Origin göndermeyen istemciler çerezle çalışmaya devam eder. (2) Paylaşılan Windows
  bilgisayarı: oturum çerezi (`/api/session`, ana sayfa) verilmeden önce loopback bağlantısının
  istemci ucundaki sürecin sahibi denetlenir (`native.loopback_peer_is_same_user`, ~2,5 ms);
  başka kullanıcının süreci (sahibi okunamaz) reddedilir. Gerçek soketle ve e2e'de (Edge) denendi.
  (3) Dosya kimliği, sürüm (`v=`) ve ZIP adı oynama denemeleri testlendi; açık bulunmadı.
  **Sonradan kapatılan atlatma (2026-11-29, GUVENLIK_DENETIM_RAPORU.md G-02):** uvicorn
  varsayılanı `proxy_headers=True` idi; loopback'ten gelen `X-Forwarded-For: 127.0.0.1`
  istemciyi `("127.0.0.1", 0)` yapıyor, bağlantı tabloda bulunamayınca denetim izin veriyordu
  (`1.2.3.4` ile hiç yapılmıyordu). Artık `proxy_headers=False`, denetim kapalı başarısız
  (port 0 ya da tabloda olmayan bağlantı reddedilir) ve Linux'ta da çalışır (başka kullanıcının
  soketinin pid'i görünmez). Testler gerçek soket açmadığı için conftest'te taklit edilir;
  gerçek uvicorn sunucusuna sahte başlık gönderen test `test_guvenlik_yerel.py`'de.
- **Adım 9, yapılan:** `paket/derle.py` zip'in yanına `<zip>.sha256` (sha256sum biçimi) yazar;
  CI artifact'ına da eklenir. README kurulum adımında doğrulama (`Get-FileHash`) anlatılıyor.
  Sürüm yayımlarken `.sha256` dosyası da Release'e yüklenmeli.
- **Adım 9, karar (kullanıcının):** Kod imzalama sertifikası. Faydası: Windows'un "yayımcı
  doğrulanamadı" uyarısı ve Akıllı Uygulama Denetimi engeli (bkz. .exe kararı) kalkar, paketin
  kimden geldiği kanıtlanır. Maliyeti: yıllık sertifika ücreti ve kimlik doğrulama süreci
  (bireysel/şirket). Müşterilere yaygın dağıtımdan önce değerlendirilmeli.
- **LaTeX → PDF (2026-11-28, 0.14.0 sonrası):** `.tex` bir programdır. Önlemler: kabuk komutu
  (`\write18`) her zaman kapalı (`-no-shell-escape`; denendi, `runsystem(...)...disabled`);
  latexmk hiç kullanılmaz, bu yüzden projedeki `latexmkrc` (Perl kodu) okunmaz; zip'te mutlak
  yol, `..`, sürücü harfi ve bağlantı reddedilir, en çok 5000 dosya / 1 GB; 15 dakika süre
  sınırı ve süreç ağacını öldürme. **Kalan risk:** TeX diskteki herhangi bir dosyayı okuyup
  PDF'e koyabiliyor (MiKTeX 25.12'de `\openin` ile `C:/Windows/win.ini` okundu; MiKTeX'te
  TeX Live'ın `openin_any` kısıtı yok). Bu yüzden derleme telefon modunda kapalı (rota + çalışan
  iki katmanda, `test_guvenlik_lan.py`); bu bilgisayardan derlenen başkasının `.tex`'i de dosya
  okuyabilir, KULLANIM.md'de belirtildi. Ek adımlar: EPS şekiller Ghostscript'le `-dSAFER`
  çevrilir (PDF'lerde olduğu gibi); imakeidx'in günlüğe yazdığı makeindex komutu belgeden
  geldiği için yalnız klasörsüz `-s stil.ist` ve zararsız bayraklar geçer (`-o`/`-t` ve yol
  içeren adlar atılır, `test_index_jobs_take_only_safe_makeindex_options`).
- **LaTeX, bağımsız denetim (2026-11-28, `LATEX_DENETIM_RAPORU.md`):** Yukarıdaki notta üç
  iddia yanlıştı; üçü de eski kodla yeniden üretildi, düzeltildi ve yeni kodla tekrarlandığında
  olmadığı doğrulandı (`tests/test_latex.py` `test_k1_*`, `test_k2_*`, `test_k3_*`):
  - **K1, kabuk komutu:** motorlarda `-no-shell-escape` doğruydu ama makeglossaries-lite,
    belgenin `.aux`'a yazabildiği program adını ve seçenekleri (`\@glsmakeindexappname`,
    `\@gls@extramakeindexopts`, `\@istfilename`) kaçışsız `os.execute`'a veriyordu: tek bir
    .tex komut çalıştırabiliyordu. makeglossaries(-lite) artık hiç çalıştırılmıyor; sözlükler
    `.aux`'tan sıkı ad denetimiyle okunup makeindex kabuksuz çağrılıyor.
  - **K2, proje dışına yazma:** biber projedeki `biber.conf`'u okuyup `output_file` ile proje
    dışına yazıyordu ("belge proje dışına yazamaz" ölçümü yalnız TeX motorlarını kapsamıştı).
    biber `--noconf` ve komut satırında sabit `--output-file` ile çalışıyor; biber.conf için
    uyarı veriliyor.
  - **K3, ağ:** biber `\addbibresource[location=remote]{http://...}` kaynağını indiriyordu;
    TeX/LuaLaTeX'in diskten okuduğu veri adrese konup dışarı gönderilebiliyordu. `.bcf`'teki
    kaynak uzak, UNC, mutlak ya da `..` içeriyorsa biber hiç çalışmıyor; ayrıca biber'e ölü
    vekil sunucu veriliyor.
  - Diğer düzeltmeler: zip'te NTFS akışı (`a.tex:x`), Windows aygıt adları ve yasak karakterler,
    ortak kota (aynı zip 500 kez verilerek 500 GB yazılabiliyordu), gerçek bayt sayımı ve
    sıkıştırma oranı; `-`/`&`/`*` ile başlayan ve `%` içeren adlar (TeX, makeindex,
    Ghostscript seçenek sanıyordu); eski `main.pdf`'in başarı sayılması; EPS ve cm-super
    kurulumunun 15 dakikalık bütçeyi aşabilmesi; `install_engine` çalışanında telefon denetimi;
    eşzamanlı derleme sınırı.
  - **Kalan ve kabul edilen:** (1) TeX ve LuaLaTeX (`io.open`, `lfs`, `os.getenv`) diskteki
    dosyaları okuyup PDF'e koyabilir; sonuç yalnız yerel PDF'e gider (telefon modunda kapalı).
    (2) MiKTeX, belgenin istediği eksik paketleri CTAN aynalarından indirir
    (`--enable-installer`); belgenin içeriği gönderilmez ama başkasından gelen bir .tex
    kullanıcının MiKTeX'ine paket kurdurabilir. Edge'in Microsoft trafiği gibi belgelendi.
- **Kapsamlı denetim (2026-11-29, `GUVENLIK_DENETIM_RAPORU.md`), `guvenlik-denetimi` dalı:**
  - **G-02:** süreç sahibi denetiminin `X-Forwarded-For` ile atlatılması kapatıldı (bkz. adım 8).
  - **G-03, oturumsuz UNC sızıntısı:** SPA ucu (`GET /{path}`, oturum istemez) `dist / path`
    ile dosya arıyordu; Windows'ta `/%5c%5csunucu%5cpay%5ca` ya da `///sunucu/pay/a` UNC yolu
    oluyor, `resolve()`/`is_file()` daha klasör denetiminden önce SMB bağlantısı açıp NTLMv2
    özetini sızdırıyordu. Herhangi bir web sitesi `<img>` ile tetikleyebiliyordu. Arayüz
    dosyaları artık açılışta bir sözlüğe toplanıyor, istekteki yol yalnız orada aranıyor
    (`%00` de artık 500 vermiyor). `/assets`'i Starlette sunuyor; mutlak yolları kendisi
    reddediyor, testte doğrulandı. Not: geliştirmede `web/public`'e yeni dosya eklenirse
    sunucu yeniden başlatılmalı.
  - **G-01, PowerShell enjeksiyonu:** `native.pick_folder`, `kurulum.create_shortcuts` ve
    `paket/derle.py:check_signature` değerleri `'` ikilenerek betiğe gömüyordu; Windows
    PowerShell 5.1 `‘ ’ ‚ ‛` (U+2018–U+201B) karakterlerini de dize sonu sayar. `’` içeren yol
    dizeden çıkıp `-ExecutionPolicy Bypass` altında komut çalıştırıyordu (kısayol testinde
    eski kodla `ni pwned` gerçekten çalıştı). Betikler artık sabit, değerler ortam
    değişkeniyle (`$env:TOOLIA_...`) geçiyor. `/api/pick-folder` zaten `require_local` ve
    oturum istiyordu: tek başına değil, oturum çalma ya da XSS ile zincirde tehlikeliydi.
    Linux'ta kdialog'a başlangıç klasörü tam yol olarak veriliyor (`-` ile başlayan ad seçenek
    sanılmasın).
  - **Ortak UNC bekçisi (`src/toolia/safepath.py`):** belgeden, istekten ya da ayardan gelen
    yol, dosya sistemine verilmeden ÖNCE yalnız yazımıyla denetlenir (`is_network_path`,
    `safe_relative`). Uygulanan yerler:
    - **G-04:** Markdown `AssetResolver.resolve` (ağ yolu adı hiç çözülmez; kasa ağ
      paylaşımındaysa göreli adlar yine çalışır) ve `browser.file_url_path` /
      `is_remote_file_url` (`file:////sunucu/...`, `file://localhost//sunucu/...` ve yüzde
      kodlu biçimler artık uzak sayılır).
    - **L-02:** LaTeX `find_main` (`_ref_targets`) ve `_engine_sources`: `\input`, `\include`,
      `\usepackage`, `\documentclass` adları; paket adlarında proje sınırı denetimi de yoktu.
    - **L-01:** `.bcf` regex yerine `xml.etree` ile ayrıştırılıyor, kapalı başarısız: büyük,
      UTF-8 olmayan, DOCTYPE/ENTITY/XInclude içeren ya da okunamayan `.bcf` reddedilir. Ad alanı
      ön ekinden bağımsız her `datasource` denetlenir; `location`≠local, `glob=true`,
      `type`≠file da reddedilir. CDATA, yorum, `</bcf:datasource >`, öznitelikte `>`, UTF-16/32
      ve varsayılan ad alanı atlatmaları testte.
    - **L-03 (bibtex kısmı):** bibtex öncesinde `.aux`'taki `\bibdata`, `\bibstyle` ve iç içe
      `\@input` adları (en çok 200 dosya) denetleniyor; güvensizse bibtex çalışmıyor.
    - **G-10 (kısmen):** klasör seçme penceresine ağ yolu başlangıç klasörü olarak verilmiyor.
      **Bilerek yapılmayan:** `PUT /api/settings`'te `vault_path` UNC yolu reddedilmedi:
      `require_local` ve oturum istiyor (dışarıdan tetiklenemez) ve kasasını ağ paylaşımında
      tutan kullanıcının kurulumunu bozardı. İstenirse "ağ yolu yerine sürücü harfi kullan"
      iletisiyle reddedilebilir; karar kullanıcıda.
  - **Hâlâ açık (L-03'ün kök nedeni):** TeX motorunun kendisi Windows'ta `\input{//sunucu/...}`
    ya da `\includegraphics` ile UNC yolu açabilir; bu Toolia'nın Python kodundan değil
    MiKTeX/TeX Live'ın içinden olur. TeX Live'da `openin_any=p` ile kısılabilir (L-05); MiKTeX
    için ağ erişimi kapalı bir AppContainer ya da açık bir belge uyarısı gerekiyor. Karar
    kullanıcıda.
  - **Ucuz sertleştirmeler:**
    - **G-05:** başsız tarayıcıda denetim `page.route` yerine `context.route`: eski kodla
      `window.open('file://192.0.2.1/...')` Edge'den gerçekten SMB bağlantısı açtı (testte
      görüldü); artık açmıyor.
    - **G-07:** OCR alt süreci `python -P -m ...`, `cwd=` geçici klasör, `PYTHONSAFEPATH=1`.
      Windows paketinde `._pth` zaten çalışma klasörünü eklemiyordu; geliştirme kurulumu ve
      Linux paketi açıktı.
    - **L-04 (kısmen):** lualatex `--nosocket` ile (MiKTeX LuaTeX 1.25.7'de denendi).
      **Yapılmayan:** LuaTeX sürüm denetimi (< 1.17 CVE-2023-32700 ile `-no-shell-escape`
      atlatılır; < 1.18 `lfs`/`os.rename` `openout_any` denetimsiz). `engines.detect_latex`'e
      eklenip eski sürümde lualatex engellenebilir.
    - **L-06:** biber `--output-directory=.` ve `--logfile=<ad>.blg`; `_check_part` baştaki
      boşluğu ve `NUL .tex` biçimini reddediyor; ana dosya boşluk/nokta ile başlayamaz, kökü
      `..` olamaz.
  - **Kalıcı kurallar ve engeller (2026-11-30):** `GUVENLIK_KURALLARI.md` (K1–K12, tehdit
    modeli, yeni özellik soruları, bilinen borç) yazıldı; depodaki `CLAUDE.md` ve `GEMINI.md`
    onu içe aktarıyor, yerel `AGENTS.md` ona yönlendiriyor. Otomatik engeller: ruff `S`
    kuralları açıldı (S603 yerine izin listesi; bilinçli istisnalar `noqa` ve gerekçeyle) ve
    `tests/test_guvenlik_kurallari.py` (alt süreç ve ağ izin listeleri, kabuk satırına değer
    gömme, elle tırnak kaçışı, API ucu sınıflandırması). Bu test G-01'in eski kodunu yakalıyor
    (denendi).
    - **G-09:** Windows programları (`powershell`, `cmd`, `explorer`, `ie4uinit`) tam yolla
      (`engines.windows_program`); `find_on_path` Windows'ta yalnız `.exe`/`.com` döndürüyor.
    - **D-01 (kısmen):** Linux `.desktop` `Exec=` satırında `%` → `%%`, satır sonu reddi.
  - **L-05 (2026-11-30):** TeX araçlarının ortamı izin listesiyle kuruluyor (`latex.tex_environment`):
    sırlar, `TEXMFCNF`/`TEXINPUTS`/`DVIPDFMXINPUTS`/`PERL5*`/`GS_OPTIONS` taşınmıyor; TeX Live için
    `openin_any=p`, `openout_any=p`, `shell_escape=f`. Kanıt: eski kodla LuaLaTeX
    `os.getenv` ile ortamdaki sırrı PDF'e yazdı (testte). WSL TeX Live'da `openin_any=p` ile
    `\input{/etc/hostname}` engellendi, proje içi `\input` çalıştı; alt klasördeki ana dosyanın
    `../` başvurusu da engelleniyor, kullanıcıya ipucu gösteriliyor (`outside_project_hint`).
    MiKTeX `openin_any`'yi yok sayar (Windows'ta TeX'in dosya okuması açık kalan risk). Projeye
    konan `dvipdfmx.cfg` ile komut çalıştırma MiKTeX'te denendi, çalışmadı.
  - **G-08 (2026-11-30):** `compress._ghostscript` girdiyi `-f <tam yol>`, çıktıyı geçici
    klasörde `-sOutputFile=gs.pdf` (cwd) ile veriyor. Eski kodla `@belge.pdf`, `-dNOSAFER.pdf` ve
    `%` içeren klasörde derleme başarısızdı (testte); yenisinde üçü de sıkıştırılıyor.
  - **G-11 (2026-11-30):** şablon uçları cihaz için `sablonlar/_cihazlar/<sha256(kimlik)[:16]>`
    klasöründe çalışıyor, host yolu cihaza `""` dönüyor; `DELETE /api/lan/devices` cihaz
    şablonlarını siliyor. Eski kodla telefon bilgisayarın şablonunu ve klasör yolunu gördü
    (testte).
  - **G-12 (2026-11-30):** LibreOffice profiline ölü HTTP/HTTPS vekili (`ooInetProxyType=2`,
    `127.0.0.1:9`) ve sürece ölü vekil ortam değişkenleri. Gerçek LibreOffice 26.2 ayarları kabul
    edip sakladı; FTP vekili ve raporun önerdiği Writer/Web `Content/Update/Link` bu sürümde yok
    (LibreOffice yok sayıyor), eklenmedi. Kanıt testi yok: bağlantı ayarları zaten istek
    çıkarmadığından derinlemesine savunma.
  - **G-06 (kısmen, 2026-11-30):** önizleme CSP'sinde `img-src` artık `<köken>/api/md/asset/`
    (önceden `'self'`); `toolia md --html` çıktısı `print_csp` ve nonce ile. Gerçek sunucu + Edge
    testinde eski CSP ile notun `<img src="/api/files?kanit=1">`'i sunucuya ulaştı, yenisinde
    CSP'de durdu; notun kendi resmi yükleniyor. Kalan: ham HTML temizliği (`nh3`, yeni bağımlılık)
    ve `allow-same-origin`'in kaldırılması (arayüz); karar Çağrı'da.
  - **M-01 (kısmen, 2026-11-30):** küçük resimde yükseklik sınırı (2.400 px); ZIP'te kimlik
    tekilleştirme, 1.000 dosya / 4 GB sınırı ve `space_problem`; imzada uzantı izin listesi ve
    okurken 20 MB sınırı; gerdirilen resimde 25 milyon piksel / 12.000 px kenar sınırı. Testler
    büyük ayırmayı yapmadan durduran casuslarla yazıldı; eski kodla dördü de kırmızı (makine
    kilitlenmeden). Kalan: parçalı yükleme ve telefon cihazı kotası.
  - **M-03 (kısmen, 2026-11-30):** `RequestLimits` artık `SessionGuard`'ın içinde (oturumsuz
    istemci 507'den sürücü/boş alan öğrenemiyor); cihaz için `/api/engines` ve `/api/settings`
    host yolu döndürmüyor, `?refresh=true` yok sayılıyor, `/api/update` hata veriyor
    (`access.is_device`); `/api/client-error` dakikada 30 kayıt, ileti tek satır, yığın
    girintili. Eski kodla üç test de kırmızı. Kalan: PreviewAssets sahip/kilit/anahtar, Origin'siz
    değiştiren istek ve Sec-Fetch-Site, SSE'de oturumun yeniden denetimi, FileStore.delete.
  - **M-02 (kısmen, 2026-11-30):** sayfa aralığı en çok 20.000 sayfa / 2.000 parça ("tümü" hariç);
    çok kareli resimde 1.000 kare, iptal denetimi ve her karede piksel denetimi (Pillow yalnız
    ilk kareye bakıyor); PDF'den resim çıkarırken saydamlık birleştirmesi piksel sınırında;
    Office zip bombası: yalan söyleyen üye (açık boyutu 0) ya da 100 MB üstü ve 100 kat ya da
    1 GB üstü ve 10 kat (sıkışmamış büyük dosya hâlâ geçiyor). Eski kodla üç test de kırmızı.
  - **D-01 (kısmen, 2026-11-30):** `update.check` yalnız `RELEASES_PAGE/…` bağlantısını kullanıyor;
    TOML yazıcısı U+007F'yi kaçırıyor (önceden ayar dosyası okunamaz oluyordu); kilitteki port
    `type(p) is int` ve 1–65535; KaTeX `maxSize: 20, maxExpand: 1000`. Eski kodla üç test kırmızı.
  - **M-06 (kısmen, 2026-11-30):** kaldırma `%TEMP%\toolia-kaldir.cmd` yerine sabit PowerShell
    komutu + `$env:TOOLIA_KALDIR` (`Remove-Item -LiteralPath`); gerçek PowerShell testinde
    `%USERNAME%` ve `’` içeren klasör siliniyor, komşusu kalıyor. GitHub Actions dört eylemi
    `git ls-remote` ile çözülen commit SHA'larına sabitlendi; kural testi sabitlenmemiş `uses:`
    satırını yakalıyor (eski ci.yml ile kırmızı).
  - **L-04 (kapandı, 2026-12-02):** `engines.MIN_LUATEX = (1, 17, 0)`, `SAFE_LUATEX =
    (1, 18, 0)`; sürüm `lualatex --version`'dan okunuyor (`engines.luatex_version`). < 1.17 ya da
    okunamayan sürümde lualatex hiç çalışmıyor (CVE-2023-32700); 1.17.x'te belge `% !TEX
    program`/`\directlua` ile lualatex'i kendiliğinden seçtiremiyor, kullanıcı elle seçerse
    uyarı notuyla çalışıyor (TeX Live 2023'ü, ör. Debian 12, tamamen kapatmamak için). Ayarlar'da
    uyarı. Eski kodla sekiz red testinin hepsi kırmızı; gerçek MiKTeX (LuaHBTeX 1.25.7) ile
    `\directlua` belgesi derlendi. Bu bilgisayarda eski LuaTeX yok (WSL'de 1.22), eski sürüm
    yalnız sahte `--version` çıktısıyla denendi.
  - **M-03 (kapandı, 2026-12-02):** `SessionGuard` Origin'siz değiştiren isteği ve
    `Sec-Fetch-Site: same-site/cross-site` taşıyan her isteği (GET dahil) reddediyor; önceden
    `127.0.0.1:3000`'deki bir sayfa Strict çerezle GET atabiliyordu (`?refresh=true`, `/api/zip`).
    Chromium bu başlığı yalnız güvenli kökenlere gönderir; telefon modundaki düz HTTP'de Origin
    denetimi kalıyor. Eski `test_no_origin_header_still_works` ("komut satırı, eski tarayıcı")
    tersine çevrildi: uygulamayı çağıran tarayıcı dışı istemci yok (yalnız `/api/health` GET).
    Testler `conftest._browser_origin` ile tarayıcı gibi Origin gönderiyor. `PreviewAssets`:
    kendi rastgele anahtarı, kilit, sahip başına tablo (en çok 16 cihaz); bulunamayan resim
    404. `FileStore.delete` sahip denetimini ve "kullanımda mı" denetimini silmeyle aynı kilitte
    yapıyor (`FileInUseError` → 409). SSE akışı her turda oturumu yeniden denetliyor. Eski kodla
    kanıtlar: cihaz bilgisayarın dosyasını `delete` ile sildi, bilgisayarın önizleme belirtecini
    çözdü, cihaz bağlantısı kesildikten sonra 8 olay daha aldı; Origin'siz POST ve same-site/
    cross-site GET/POST geçti.
  - **M-05 (PDF kısmı kapandı, 2026-12-02):** `clean_metadata` bütün nesneleri gezip
    (`security._strip_active`) `/JavaScript`, `/Launch`, `/SubmitForm`, `/ImportData`, `/GoToR`,
    `/GoToE`, `/Rendition` vb. eylemleri (`/A`, `/OpenAction`, `/Next` zinciri, yer imleri),
    web dışı `/URI` (file:, UNC), bütün `/AA` tetikleyicileri, `/Thumb`, nesne düzeyi
    `/Metadata` ve `/PieceInfo`, XFA ve dosya eki/çoklu ortam notlarını siliyor. Web
    bağlantıları (http, https, mailto) ve sayfa içi bağlantılar kalıyor: rapor `/URI`'nin
    tamamını öneriyordu, ama bu görünür içeriği değiştirirdi. Eski kodla etkin içerikli
    PDF'te altı eylem türü kaldı (testte); 3.000 sayfalık PDF 1,7 sn. Kalan: CSV formül
    koruması (karar Çağrı'da).
  - **M-01 (büyük ölçüde kapandı, 2026-12-02):** uzunluk bildirmeyen (chunked) yüklemede
    `RequestLimits` her 16 MB'ta diski yokluyor (`received_space_problem`), yer bitince 507.
    Cihaz dosyaları: oturum en çok 8 saat ve her eşleşmede yeni kimlik olduğundan cihazın
    sabitledikleri (imzalar dahil) son erişimden `storage.DEVICE_FILE_TTL_S` (9 sa) sonra
    temizlikte siliniyor; "Bağlantıları kes" cihaz dosyalarını hemen siliyor; bilgisayar bir
    cihaz dosyasını sabitlerse dosya bilgisayarın oluyor. Eski kodla: 40 MB boş payla 80 MB
    chunked yükleme kabul edildi, sabitli cihaz dosyası temizlikten ve bağlantı kesmeden
    sonra kaldı (testte). Kalan: oturum süresince sayısal cihaz kotası (ürün kararı).
  - **M-02 (LaTeX ve run_lines, 2026-12-02):** `proc.run_lines` satırı en çok 64 KB okuyor
    (`MAX_LINE_BYTES`), kuyruk 1.024 satır; okuyan taraf çıkınca pompa dolu kuyrukta
    takılmıyor. LaTeX `.log` ve `.blg`'nin yalnız son 16 MB'ı okunuyor (`_read_tail`, evrensel
    satır sonu korunuyor); sözlük `.aux`'u `MAX_SCAN_BYTES`'ı aşarsa sözlük atlanıyor ve not
    düşülüyor; aynı sözlük kaydı tekilleşiyor; makeindex en çok 20 dizin + 20 sözlük
    (`MAX_AUX_JOBS`, ana dizin önde). Büyük `.aux`'ta kaynakça notu korunuyor. Eski kodla dört
    test kırmızı (3 MB'lık satırsız çıktı tek satır, 60 sözlük 61 iş). Kalan: TeX derleme
    klasörü disk kotası; OCR, `pdf2docx`, iş kuyruğu sınırları.
  - **D-01 (büyük ölçüde kapandı, 2026-12-02):** (1) Cihaza giden `TooliaError`, beklenmeyen
    hata ve iş iletileri (`error`, `message`, `warnings`; SSE dahil) `access.redact`'tan geçiyor:
    ev, geçici, veri ve kasa klasörü, `X:\Users\<ad>`/`/home/<ad>` biçimleri, kullanıcı adı ve
    profil klasörü adı gizleniyor (bu makinede kullanıcı adı ile profil klasörü farklı:
    ikisi de). LaTeX zaten cihaza kapalı. (2) Yüklenen HTML (`confine=True`) `file://` yerine
    `browser.VIRTUAL_ORIGIN`'den sunuluyor; eski kodla betik `location.href` ile tam yolu PDF'e
    yazdı. Komut satırı (`confine=False`) kardeş dosyalar için `file://`'de kaldı; SMB testleri
    iki kipte de çalışıyor (sanal kökende Chromium `file:` isteğini route'a gelmeden durduruyor).
    (3) `__sonuc` DOM clobbering: "sonuç hazır" koşulu `hasOwnProperty` (render.py ve
    PreviewFrame). Uçtan uca yarışı genelde betik kazandığı için kanıt koşulun kendisiyle:
    eski koşul `<a id="__sonuc">` ile kandırıldı. Kalan: taslakların `localStorage`'ı.
  - **M-02 (LaTeX dışı kapandı, 2026-12-02, alt ajan):** OCR süre sınırı sayfa sayısıyla büyüse
    de en çok 6 saat; stderr 64 KB'lık parçalarla okunuyor, günlükte son 200 satır (500
    karakter); bozuk ilerleme satırı (JSONDecodeError, eksik/NaN alan) yok sayılıyor. PDF →
    Word: 10 dk + sayfa başına 1 dk, en çok 6 saat (sayfa aralarında; tek sayfanın içi
    kesilemez). Sahip başına en çok 100 bitmemiş iş. İş isteklerinde `name` ≤ 1.000 karakter,
    OCR `langs` ≤ 2; içerik işlemlerinde NaN/sonsuz red. Tek yüklemede dosya sayısı zaten
    Starlette `max_files=1000` (kilit testi). Eski kodla yedi test kırmızı. Açık: arayüz
    1.000'den fazla dosyayı tek istekte yüklüyor (şema 2.000'e izin veriyor); parti hâlinde
    yükleme kararı Çağrı'da.
  - **L-07 (YENİ, kritik, kapandı, 2026-12-02):** zip'le gelen LaTeX projesine konan
    `mgs.exe`, XeLaTeX derlemesinde çalıştı (zararsız kanıt: yalnız `calisti.txt` yazan
    program; argümanları xdvipdfmx'in EPS çevirme komutu). Neden: MiKTeX xdvipdfmx EPS/PS'yi
    `mgs.exe …` ile çevirir ve programı önce çalışma klasöründe (projede) arar; XeLaTeX de
    sürücüsünü adıyla çağırır. `NoDefaultCurrentDirectoryInExePath=1` işe yaramadı (MiKTeX
    kendi arıyor). Ayrıca MiKTeX'in kendi mgs'si 9.25 (2018, -dSAFER atlatma açıkları bilinen
    sürüm). Belge XeLaTeX'i kendisi seçtirebildiği ve `%!PS` dosyasını derlerken kendisi
    yazabildiği için proje taraması tek başına yetmezdi. Düzeltme: (1) XeLaTeX `-no-pdf`;
    xdvipdfmx tam yolla ve `-D` ile Toolia'nın sürüm denetimli Ghostscript'i tam (Windows'ta
    kısa 8.3) yolla, `-dSAFER`; Ghostscript yoksa var olmayan tam yol (EPS dahil edilmez). MiKTeX
    şablonda tırnaklı program yolunu çözmüyor, `"%o"`/`"%i"` tırnağı çalışıyor (boşluklu EPS adı
    denendi). (2) Derleme klasöründe `.exe/.com/.dll/.bat/.cmd/...` varsa derleme reddi. Eski
    kodla sekiz test kırmızı; gerçek XeLaTeX + EPS (boşluklu ad) bizim Ghostscript'le derlendi.
  - **M-04 (küçükler, 2026-12-02):** `safe_filename` aygıt adını ilk noktadan önceki kökten ve
    sondaki boşluğu atarak denetliyor (`CON.foo.tex`, `nul .txt`, `COM¹`, `CONOUT$` artık
    reddediliyor); üç ayrı kopya `safepath.is_reserved_name`'de birleşti. `_convert_eps` çıktıyı
    göreli sabit adla veriyor (klasör yolunda `%` olunca bozuluyordu, D-01). Eski kodla beş ad
    testi ve `%`'li klasör testi kırmızı.
  - **M-02 (TeX disk kotası, 2026-12-02):** her derleme adımı sürerken `latex._DiskGuard` 2
    saniyede bir klasörün büyümesine (en çok 2 GB) ve boş alana (en az 256 MB) bakıyor; aşılınca
    süreç ağacı durduruluyor, açık Türkçe hata. Kullanıcının iptali aynen çalışıyor. Eski kodla
    20 MB yazan alt süreç (sınır 1 MB) sonuna kadar çalıştı (testte).
  - **CI gerilemeleri (2026-12-02, main'e birleştirdikten sonra fark edildi):** dalın CI'ı
    `481b852`'den beri iki işte kırmızıydı, yerelde görünmüyordu. (1) L-05'in `openin_any=p`'si
    Linux'ta LuaLaTeX'i tamamen (luaotfload `ScriptExtensions.txt`'i mutlak yoldan `io.open`
    ile açıyor) ve nomencl'i (makeindex `-s nomencl.ist`, "no extended check") bozuyordu; WSL
    TeX Live 2025'te yeniden üretildi. Düzeltme: yalnız lualatex ve makeindex `openin_any=r`
    (`latex._OPENIN_RESTRICTED`); LuaLaTeX'in mutlak yoldan okuması bilinen borçta. (2) Kısayol
    testi CI'da (cp1252) düştü: WScript.Shell kısayol hedefini kod sayfasına çeviriyordu;
    İngilizce Windows'ta `Çağrı` → `Cagri` (yanlış hedef), kod sayfasında olmayan harfte
    (`ł`, `Ω`) hata. Önceden var olan ürün hatası. Kısayollar artık IShellLinkW ile
    (`kurulum._SHELL_LINK_TYPE`, betik sabit, değerler ortamdan); test `.lnk`'yi dosya
    biçiminden okuyor (WScript.Shell okurken de çeviriyor). Ders: yerel takım yeşil diye CI'a
    bakmadan birleştirme yapılmaz.
  - **Antigravity dalgalarının denetimi (2026-12-04/05, `dalga-entegrasyon`):** Dalga 1–3
    (PDF → MD, reçeteler, Obsidian/Mermaid, yeniden boyutlandırma, kitapçık, LaTeX UX, ön yüz)
    K1–K12'den önce yazılmıştı. Beş inceleme ajanının bulguları kapatıldı; her biri için eski
    kodda kırmızı test var (`test_guvenlik_pdf_md.py`, `test_guvenlik_md_embed.py`,
    `test_latex_guvenlik.py`, `test_gecici_klasor.py`, `test_thumb_badge.py` ve ilgili
    takımlar).
    - PDF → MD (K5): `Page.get_image_info(xrefs=True)` ve `get_image_rects` xref eşlemek için
      her görseli `Pixmap` ile açıyor (bomba); yerleşim artık içerik süzgecinden kaynak adıyla
      (`JM_image_reporter`, `get_image_bbox`'ın yolu) alınıyor, boyut sözlükten (JPX'te ham
      akıştan) çözmeden denetleniyor, SMask dahil. `get_text("dict")` öntanımlı
      `TEXT_PRESERVE_IMAGES` ile her görseli çözüyordu; bayrak kaldırıldı. Görsel adedi/baytı
      sınırlı ve zip'e akıyor; sayfa ve toplam metin sınırı; toplam süre sınırı. `find_tables`
      tek çağrıda dakikalarca sürüp kesilemiyor: çizgi ızgarası tahmini sınırı aşan sayfada
      çağrılmıyor. PDF metni Markdown/HTML/Obsidian sözdizimine kaçışlanıyor (`[` → `&#91;`:
      ön işleme `\[ … \]`'yi formüle çeviriyor). Not: MuPDF JPX'i sayfa yorumlanırken açıyor
      (metin çıkarma dahil); bu motorun içinde, Toolia'nın bütün PDF araçlarında ortak.
    - Obsidian/Mermaid: gömme yelpazesine belge bütçesi (N³ ayrıştırma; telefondan kilit),
      `_ATX_HEADING` ve başlık anahtarında doğrusal tarama, `resolve_note`'ta karışık eğik
      çizgi/kodlanmış UNC (K1; `no_network_fs` casusu), ADS/aygıt adı/`~` reddi, komut
      satırında not klasörü/kasa hapsi, uyarıda host yolu yok (K10), DOM clobbering için
      `hasOwnProperty` (K10), sabitlenmemiş `mermaid.min.js` yok sayılıyor. Mermaid önizlemede
      hiç çalışmıyordu (srcdoc çerçevesi uygulamanın CSP'sini devralıyor): betik sabit
      `/api/md/mermaid/mermaid-offline.js` ucundan (K7 `lan`, yol girdisi yok), yalnız diyagram
      varken CSP'ye giriyor. `mermaid-offline.js`'te kenar ve not ifadeleri kübik geri
      izliyordu (8000 boşluk 72 sn); elle doğrusal tarama, kaynak/satır/düğüm/kenar sınırı.
    - Dalga 2 arka uç: LaTeX günlüğündeki yol gösterimi `resolve()` ile UNC açıyordu (K1);
      çevrimdışı MiKTeX araçlarına `--miktex-disable-installer` (K6/K9); hata bağlamı
      `safe_relative` + bileşen bileşen bağ reddi; geçici klasörler `tempdirs` ile (silinemeyen
      günlüğe yazılır, açılışta ve temizlik turunda bir günden eskiler süpürülür, bağ izlenmez);
      `JobManager._persist` yazma kilidi; `FileStore._move_in` bağ/çoklu sabit bağ reddi (K4);
      reçetenin OCR adımı OCR havuzunu paylaşıyor; pipeline hatası ara dosyanın adını
      (`step_01.pdf`) değil kullanıcının dosyasını anıyor.
    - Ön yüz: resim rozeti sunucunun küçük resmini kullanıyor (`thumb` resimde de; piksel
      sınırı çözmeden önce), rozetler `peek=1` ile dosyaya dokunmuyor, reçete sayfası sunucu
      yanıtına kadar telefon modu varsayıyor (K4). `mdpreview.shellKey` CSP'deki kaçışlı
      (`&#x27;`) nonce'u silmiyordu: önizleme her tuşta baştan yükleniyordu.
  - **v1.0.0 bilinen borç kapanışı (2026-12-06):** `GUVENLIK_KURALLARI.md` "Bilinen borç"
    listesindeki uygulanabilir tüm maddeler K12 kanıt testleriyle kapatıldı:
    - **L-05 (motor ortamı devamı, kapandı):** `engines.engine_environment` izin listesi
      LibreOffice (`office.py`, ölü vekil korunarak), OCR (`ocr.py`, `PYTHONSAFEPATH=1`),
      Ghostscript (`compress.py`) ve Chromium/Edge (`browser.py`) alt süreçlerine bağlandı;
      kullanıcı sırları (`OPENAI_API_KEY`, `AWS_*`, `TOOLIA_*` vb.) artık hiçbir belge motoruna
      geçmiyor (`tests/test_guvenlik_ortam.py`).
    - **G-06 (kapandı):** `markdown.parser.sanitize_html` sıfır bağımlılıklı, `html.parser`
      tabanlı izin listeli temizleyici eklendi (`<meta>`, `<base>`, `<script>`, `<iframe>`,
      `<object>`, `<embed>`, `<form>`, `<style>`, `on*`, `javascript:`, sunucu/UNC `file://`
      kesilir). `PreviewFrame.tsx`'ten `allow-same-origin` kaldırıldı (`sandbox="allow-scripts"`
      yalnız); canlı gövde güncelleme (`DOMParser` + `replaceChildren`, `innerHTML` yok) ve
      kaydırma senkronu `e.source` doğrulamalı `postMessage` ile yapılır. Ebeveyn pencere KaTeX,
      Mermaid ve `/api/md/asset/` kaynaklarını kendi oturum çereziyle çekip gömer; `SessionGuard`
      ve LAN cihaz yalıtımı dokunulmadan korundu (`tests/test_guvenlik_preview.py`, E2E yeşil).
    - **M-05 CSV formül enjeksiyonu (kapandı):** `office.sanitize_csv` `.csv` çıktısındaki
      `=`, `+`, `-`, `@`, `\t`, `\r` ile başlayan formül hücrelerini `'` önekiyle etkisizleştirir;
      geçerli negatif sayılar (`-12.5`, `-12,5`) ve UTF-8 BOM + `;` ayracı korunur
      (`tests/test_guvenlik_office.py`).
    - **M-01 cihaz kotası (kapandı):** `FileStore` `self._lock` altında eşleşmiş telefon cihazı
      oturumu başına en çok 200 dosya ve 2 GB sınırı uygular (`QuotaExceededError`, HTTP 413
      `QUOTA_EXCEEDED`); yerel kullanıcı serbesttir (`tests/test_guvenlik_limits.py`).
    - **M-02 parçalı yükleme + Faz 0.8 (kapandı):** arayüz `uploadFiles` 200'lük partilerle
      sıralı yükler (`web/src/api.test.ts`); `settings.py:load_settings` katı tür/aralık
      doğrulaması yapar (`tests/test_settings.py`); metin girdileri belleğe okunmadan 20 MB ile
      sınırlanır; `app.py` günlük satırlarında CR/LF temizlenir (`_log_safe`).
    - **D-01 taslaklar (kapandı):** Markdown taslakları `localStorage` yerine `sessionStorage`'da
      tutulur (ortak tarayıcı profilinde tarayıcı kapanınca silinir; eski `localStorage` taslakları
      taşınıp temizlenir; `web/src/drafts.test.ts`).
    - **Altyapı ve K11:** `SECURITY.md` eklendi; Dependabot eylem (SHA-sabitli) ve arayüz
      güncellemeleri alındı; `uvicorn[standard]` kullanılmayan 5 ekten arındırıldı; `pyright`
      kapsamı 40 modüle çıkarıldı (0 hata).
- **2026-12-28 — Sıkıştırma süreci ve PDF → Excel sınırları (`hata-duzeltme` dalı):**
    - **PDF → Excel (K5, M-02 ailesi, kapandı):** `to_excel.py`'de Markdown'daki ızgara ve toplam süre
      sınırı yoktu; `find_tables` tek sayfada kesilemeden sürüyordu. Sınırlar `convert/tables.py`'de
      ortak: çizgili sayfada tahmini hücre/çizgi, hizaya göre aramada kelime sayısı (10.000) ve
      `Deadline`. Kanıt: `tests/test_guvenlik_dos.py` (eski kodda kırmızı).
    - **Sıkıştırma ayrı süreçte (K3, K10):** MuPDF GIL'i bırakmadığı için 63 MB'lık dosya sunucuyu 8 sn
      donduruyor, iptal işlemiyordu. `core/_compress_run.py` `proc.run_lines` ile, `-P`, geçici çalışma
      klasörü, izin listeli ortam ve süre sınırıyla açılır; şifre stdin'den gider. Belgeyi asıl
      işleyen MuPDF çağrısının çökmesi artık sunucuyu düşürmez. Açılış denetimi (`opened`) ve az
      kazanç açıklaması (`image_share`) hâlâ ana süreçte. Kanıt: `tests/test_compress_process.py`.
    - Altı soru: (1) dosya içeriği; (2) MuPDF, yol `-m` modülüne stdin'deki JSON ile gider; (3) ağa
      çıkmaz, kullanıcı hesabının yetkisiyle çalışır (yalıtım katmanı borcu sürüyor); (4) telefon
      modunda açık, sahip denetimi ana süreçteki depoda; (5) süreç ölür ya da süre dolarsa iş hatayla
      biter; (6) yukarıdaki testler.
- **2026-12-28 — Hız çalışmasının güvenlik notları (`optimizasyon` dalı):**
    - **Yedek tarayıcı (K6):** `browser.prepare_spare` boş bir tarayıcı açar, sıradaki baskı alır. Belge
      görmüş tarayıcı geri konmaz ve baskıdan sonra kapanır: belgeler arasında durum taşınmaz. Aynı
      tarayıcıyı ya da LibreOffice'i işler arasında açık tutmak bu yüzden reddedildi. Yedeği yalnız bu
      bilgisayarın önizlemesi ısıtır; telefon ısıtamaz (`tests/test_yedek_tarayici.py`).
    - **Motor sürümü önbelleği (K6):** anahtarda dosyanın boyutu ve zamanı var, en çok 10 dakika geçerli;
      motor değişince sürüm denetimi yeniden çalışır, başarısız sorgu hatırlanmaz.
    - **gzip:** yalnız `/assets` (herkese açık derleme dosyaları) ve yalnız ağdan gelen istemci; `/api`
      yanıtları sıkıştırılmaz (BREACH). `index.html` `no-cache`: oturum çerezini o verir.
    - **Açılış:** port sunucudan önce dinlenir; oturum, köken ve süreç sahibi denetimleri değişmedi.
    - **Resim kodlama (K5):** Pillow kopyası bellek ister; 40 megapikselin üstünü MuPDF yazar.
    - **Tesseract DLL'i bilerek kesilmedi:** 101 MB'ın ~98 MB'ı hata ayıklama verisi, ama kesilen dosya
      imzasını ve bilinen özetini yitirir; Akıllı Uygulama Denetimi açıkken engellenebilir.
- **2026-12-28 — Komut satırında HTML baskısı sanal kökende (`smb-popup` dalı, 1.1.1):**
    - **G-05'in kalanı (K6, K10, kapandı):** `print_html(confine=False)` belgeyi `file://` adresinden
      açıyordu. Betiğin baskı sürerken açtığı `file://SUNUCU/` penceresi arada bir `context.route`'a
      takılmadan 445'e bağlanmayı deniyordu; CI'da `test_popup_cannot_open_smb_connection` bununla bir kez
      düştü. Pencereler aralıklarla açılınca 1.0.0 ve 1.1.0 kodunda yinelendi (her 60 pencerede 1–2);
      `confine=True` yolunda görülmedi. Artık iki yol da `VIRTUAL_ORIGIN`'den sunuluyor.
    - Kardeş dosyalar `browser.serve_folder` ile (önce yazım denetimi, sonra `resolve()`), `fetch`/XHR
      kapalı. Chromium'un durdurduğu `file:` adresleri konsol iletisinden uyarıya çevriliyor.
    - Değişen davranış: belgenin kendi klasörünü tam `file:///C:/...` adresiyle gösteren resim artık
      açılmaz (uyarı verilir); göreli adres kullanılmalı.
    - Altı soru: (1) dosya içeriği; (2) Chromium ve `safe_relative`'den geçen yol; (3) ağ kapalı, disk
      yalnız belgenin klasörü; (4) telefon modunda yol değişmedi (`confine=True`); (5) bulunamayan ya da
      klasör dışı adres engellenir; (6) `tests/test_guvenlik_html_kardes.py` (eski kodda kırmızı).
- **2026-12-28 — Paket güncellemesi (K11, 1.1.2):** pikepdf 10.19.0 (qpdf 12.4.4) özel hazırlanmış
  dosyalarla tetiklenen açıkları kapatıyor. Aynı sürümün temizleme düzeltmeleri (`/Rendition` içindeki
  `/JS`, form nesnelerindeki `/PieceInfo`) Toolia'yı etkilemiyordu: `security._strip_active` pikepdf'in
  temizleyicisini kullanmaz, bütün nesneleri kendisi gezer (kod okundu).
