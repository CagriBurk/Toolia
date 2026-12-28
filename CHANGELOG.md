# Değişiklikler

## 1.1.3 — 2026-12-29

Komut satırı düzeltmeleri. 1.1.0, 1.1.1 ve 1.1.2 ayrıca yayımlanmadı; bütün yenilikleri bu sürümde.

### Düzeltmeler
- **Komut satırı, çıktı bir dosyaya ya da başka bir programa yönlendirilince:** Türkçe Windows'ta
  `toolia --help` çöküyor, `toolia sikistir` dosyayı yazdığı halde hata koduyla çıkıyordu. Yönlendirilen
  çıktı artık UTF-8.
- **`toolia pdf-md -o ad.zip`:** belgede görsel yoksa düz metni `.zip` adıyla yazıyordu; artık içinde
  Markdown olan gerçek bir zip.

## 1.1.2 — 2026-12-28

Güvenlik güncellemesi. 1.1.0 ve 1.1.1 ayrıca yayımlanmadı; bütün yenilikleri bu sürümde.

### Güvenlik
- **PDF kitaplığı güncellendi (pikepdf 10.19, qpdf 12.4.4):** özel hazırlanmış PDF'lerle tetiklenen
  birkaç açığı kapatıyor. Toolia bu kitaplıkla şifreliyor, şifre kaldırıyor, onarıyor ve meta veri
  temizliyor.
- **Kod renklendirme (Pygments 2.21.1):** özel yazılmış kod bloğunun Markdown önizlemesini ve baskısını
  uzun süre kilitlemesine yol açan hatalar düzeltildi.

### Bakım
- FastAPI, Playwright, OCRmyPDF, Typer ve python-multipart güncellendi; README ekran görüntüleri yenilendi.

## 1.1.1 — 2026-12-28

Güvenlik düzeltmesi. 1.1.0 ayrıca yayımlanmadı; bütün yenilikleri bu sürümde.

### Güvenlik
- **Komut satırından HTML → PDF:** kötü niyetli bir HTML dosyasındaki betik, baskı sürerken pencere
  açarak ağdaki başka bir bilgisayara bağlanmayı deneyebiliyordu; bu, Windows oturumunun parola
  özetini sızdırabilirdi (1.0.0 ve öncesi de etkileniyor). Uygulama penceresinden yüklenen dosyalarda
  görülmedi. Belge artık bilgisayardaki adresinden değil yalıtılmış sanal bir adresten açılıyor;
  aynı klasördeki resim, CSS ve betikler eskisi gibi yükleniyor.

### Düzeltmeler
- Karakter kodlamasını bildirmeyen UTF-8 HTML dosyası arayüzden çevrilince Türkçe harfler artık
  bozulmuyor.

## 1.1.0 — 2026-12-28

Yeni ana ekran ve görünüm, donmayan sıkıştırma ve belirgin biçimde daha hızlı dönüşümler.

### Yeni
- **Yeni ana ekran:** Seçili dosyanın gerçek ilk sayfası ekranda durur; bir aracın üstüne gelince
  o aracın sayfaya ne yapacağı aynı sayfada görünür (dokunmatikte aracın simgesine dokununca).
  Araçlar ekrandaki dosyayla açılır, dosyaya uymayan araçlar soluk görünür. Dosya bir aracın
  satırına bırakılırsa doğrudan o araçla açılır.
- **Yeni görünüm bütün ekranlarda:** düz kâğıt yüzeyler, araç grubunun rengindeki başlık bandı, sayfaya
  ne olduğunu çizen araç simgeleri ve Familjen Grotesk yazı tipi. Açık ve koyu tema yenilendi.
- Bozuk PDF seçilince onarım, şifreli PDF'te şifre sorusu önerilir. PDF → Resim de başka ekrandan
  gelen şifreli dosyanın şifresini soruyor.

### Düzeltmeler
- **Araç ekranında kutunun dışına bırakılan dosya** artık tarayıcıda açılmıyor, aracın listesine giriyor.
  Yapıştırılan dosya da ekranı değiştirmeden açık araca ekleniyor.
- **Seçim adreste duruyor:** Araç ekranı yenilenince ya da geri dönülünce seçili dosyalar kaybolmuyor.
  Dosyalardan biri silinmişse kalanlar yine açılıyor.
- **Sıkıştır'daki kazanç** iş bittikten sonra listeye dosya eklenince değişmiyor.
- Bozuk yüzde kodlu adres boş sayfa yerine ana ekranı açıyor.
- **Büyük PDF sıkıştırılırken uygulama donmuyor:** sıkıştırma ayrı bir süreçte çalışıyor. Arayüz ve
  ilerleme açık kalıyor, iptal hemen etkili oluyor (önce sıkıştırma bitene kadar bekliyor, iş iptal
  edilmeden tamamlanıyordu). Bozuk bir belge sıkıştırmayı çökertirse uygulama açık kalıyor. Küçük
  dosyada iş yarım saniye kadar uzayabilir.
- **PDF → Excel'de sınır:** çizgisi ya da yazısı aşırı yoğun sayfa (10.000'den fazla hücre) işi uzun
  süre kilitlemiyor; sayfa atlanıyor ve hangisi olduğu söyleniyor. Toplam süre de sınırlı.
- **Zorla kapatmadan sonraki açılış** ~2 saniye daha kısa.

### Hız
Süreler geliştirme bilgisayarında, örnek belgelerle ölçüldü; kazanç belgeye göre değişir.
- **PDF → Word:** 30 sayfalık tablo dökümü 31 sn yerine ~5 sn. Çıkan belge aynı.
- **PDF → Markdown:** çizgisiz metin sayfalarında çok daha hızlı (200 sayfa 7 sn → 0,4 sn).
- **Sayfa sıralama, silme, ekleme:** büyük belgede sayfa sayısıyla katlanan bekleme kalktı (1000 sayfayı
  ters çevirmek 17 sn → 0,3 sn). Formlu PDF'te hız değişmedi.
- **Word / Excel / PowerPoint → PDF:** her dönüşüm ~3 sn daha kısa (LibreOffice ekran kartı aramıyor).
- **Markdown → PDF:** sıradaki baskı için boş bir tarayıcı hazır bekliyor (2,2 sn → 0,8 sn). Her belge
  yine kendi tarayıcısında basılıyor; bekleyen tarayıcı 2 dakika kullanılmazsa kapanıyor.
- **PDF → Resim:** taranmış sayfada PNG ~3, JPEG ~2 kat hızlı. JPEG dosyaları %7–11 büyük, pikseller aynı.
- **Yazı, sayfa numarası, filigran ekleme** ve **resimden PDF** hızlandı.
- **Açılış:** pencere sunucunun hazırlanmasını beklemeden açılıyor. Güncellemeden sonraki ilk açılış da
  kısaldı.
- **Telefon modu:** arayüz sıkıştırılarak gönderiliyor ve tarayıcıda saklanıyor.
- Uzun notta önizleme, önceki yanıt gelmeden yeni istek göndermiyor.

### Bakım
- Python, arayüz ve CodeQL bağımlılıkları güncellendi (PyMuPDF 2.3, pikepdf 10.18, FastAPI 0.168, Vite 8.4 …).

## 1.0.0 — 2026-12-06

Toolia'nın ilk kararlı tam sürümü. Kalan uygulanabilir güvenlik borçları kapatıldı, altyapı ve
test ağı tamamlandı.

### Güvenlik
- **Markdown önizlemesinde tam köken yalıtımı (G-06):** Önizleme çerçevesinden `allow-same-origin`
  kaldırıldı (`sandbox="allow-scripts"` yalnız); canlı güncelleme ve kaydırma eşitlemesi doğrulanmış
  `postMessage` üzerinden çalışır. Markdown içindeki ham HTML artık izin listesiyle temizlenir
  (`<meta http-equiv="refresh">`, `<script>`, `<iframe>`, `<form>`, `on*`, `javascript:`, ağ
  paylaşımı `file://` adresleri engellenir).
- **Tüm dış motorlarda temiz süreç ortamı (L-05):** TeX'in yanı sıra LibreOffice, OCR/Tesseract,
  Ghostscript ve Chromium/Edge de artık kullanıcının ortam değişkenlerini (API anahtarları, sırlar)
  devralmadan, dar bir izin listesiyle çalışır.
- **CSV formül enjeksiyonu koruması (M-05):** Hesap tabloları CSV'ye dönüştürülürken `=`, `+`,
  `-`, `@` ile başlayan tehlikeli formül hücreleri etkisizleştirilir; normal negatif sayılar
  (`-12,5`) ve UTF-8 BOM / `;` ayracı bozulmaz.
- **Telefon modu dosya kotası (M-01):** Eşleşmiş telefon cihazları oturum başına en fazla 200
  dosya ve 2 GB yükleyebilir; yerel kullanıcıda sınır yoktur.
- **Taslak gizliliği (D-01):** Markdown taslakları artık ortak tarayıcı profillerinde kalıcı
  `localStorage` yerine tarayıcı kapanınca temizlenen `sessionStorage`'da saklanır.
- **Sınırlar ve doğrulama:** `config.toml` ayarları katı tür ve aralık denetiminden geçer; metin
  girdileri belleğe okunmadan 20 MB ile sınırlanır; `baslat.bat` dış argüman aktarmaz (M-06).
- **`SECURITY.md` eklendi:** Güvenlik bildirimi, tehdit modeli özeti ve şeffaf çevrimdışı
  istisnaları (Edge, MiKTeX) belgelendi.

### İyileştirmeler ve Altyapı
- **1.000+ dosya yükleme desteği (M-02):** Arayüz çok sayıda dosyayı otomatik olarak 200'lük
  partiler hâlinde yükleyerek birleşik ilerleme gösterir.
- **Yapısal hata kodları (`error_code`):** Arka uç hataları ve iş kayıtları standart hata kodu
  taşır ("Onarmayı dene" düğmesi artık Türkçe metin aramasına bağlı değil).
- **CI, paket bütünlüğü ve tip denetimi:** Python 3.11 / Node 24 sabitlemesi, haftalık güvenlik
  taraması, CodeQL, Dependabot (eylem ve arayüz güncellemeleri alındı), `pyright` tip denetimi
  (40 çekirdek modül, 0 hata), `pytest-timeout`, eksik İngilizce çeviri denetimi, paket bütünlüğü
  (`PY_SHA256`, `--require-hashes`, motor sürüm kaydı) ve etiketle tetiklenen Linux sürüm akışı.
- **Gereksiz çalışma bağımlılıkları temizlendi:** `uvicorn[standard]` yerine yalın `uvicorn`
  kullanılır; 5 kullanılmayan paket üretim bağımlılıklarından çıkarıldı.

## 0.16.0 — 2026-12-05

### Yeni
- **PDF → Markdown:** PDF'i başlıkları, listeleri, tabloları ve kod bloklarıyla Markdown'a
  çevirir; görseller varsa notla birlikte bir `.zip` paketine konur. İki sütunlu sayfalar
  sütun sütun okunur, cümle içindeki "1914." gibi sayılar liste sanılmaz. Komut satırında
  `toolia pdf-md`.
- **İş akışı reçeteleri:** OCR, sıkıştırma, meta veri temizliği, onarım, filigran, sayfa
  numarası, sayfa başına birden çok sayfa ve kitapçık adımlarını sırayla tek seferde uygular.
  Hazır reçeteler var; kendi reçeteni kaydedebilirsin (telefondan yalnız hazır reçeteler).
- **Markdown'da Obsidian notları:** başka notu ya da bir bölümünü gömme (`![[not]]`,
  `![[not#Başlık]]`, `![[#Başlık]]`), başlık bağlantıları ve internetsiz çizilen Mermaid
  diyagramları (akış, sıra, pasta, durum). Baskıda kısa bilgi kutuları sayfa arasında
  bölünmez, küçük tablolar sayfaya yayılmaz.
- **Dönüştürmede yeniden boyutlandırma:** resimlerin uzun kenarı en çok N piksele indirilir;
  zaten küçük olan resim yeniden kodlanmaz (kalite kaybı olmaz).
- **Kitapçık dizilimi** ve LaTeX'te çevrimdışı derleme ile hata satırının çevresinin
  gösterilmesi.
- Dosya listesinde PDF ve resimlerin küçük resimleri, resim kalitesini seçerken canlı
  önizleme, Ctrl+V ile dosya ya da resim yapıştırma ve iş panelinde "Devam et" menüsü.

### Düzeltmeler
- Kurulum güvenliği: `kur` komutuna Toolia kurulumu olmayan, dolu bir klasör verilirse artık
  içindekiler silinmiyor, kurulum reddediliyor. Güncelleme sırasında kopyalama yarıda kalırsa
  (ör. disk doldu) önceki sürüm bozulmadan yerinde kalıyor. Kaldırırken "verileri de sil"
  seçilirse yalnız Toolia'nın kendi veri klasörü siliniyor; ayar dosyasında başka bir yere
  çevrilmiş veri klasörüne dokunulmuyor.
- Markdown önizlemesi yazarken her değişiklikte baştan yükleniyordu; artık yerinde güncellenip
  kaydırma konumunu koruyor.
- Linux'ta LuaLaTeX ile derleme ve nomencl sözlüğü yeniden çalışıyor (güvenlik sertleştirmesi
  onları bozmuştu).
- Kurulum klasörünün yolunda Windows'un dil ayarında olmayan harfler (ör. İngilizce Windows'ta
  `Çağrı`) olunca masaüstü ve Gönder kısayolları yanlış yeri gösteriyor ya da hiç
  oluşmuyordu.

### Güvenlik
- Yeni özellikler güvenlik kurallarına göre gözden geçirildi. PDF → Markdown'da dev ya da
  bomba görseller, binlerce görsel, aşırı metin ve tablo tuzağı kurulmuş sayfalar bilgisayarı
  yormuyor; dönüşümün süre sınırı var; PDF'teki yazı nota resim etiketi, not gömme ya da formül
  olarak geçemiyor. Markdown'da bir not, binlerce gömmeyle ya da çok uzun bir başlık veya
  diyagram satırıyla sunucuyu kilitleyemiyor; gömme ağ yoluna dokunmuyor, not klasörü ve
  kasanın dışına çıkmıyor.
- LaTeX hata günlüğündeki ağ yolları artık açılmıyor (Windows parola özetini sızdırabilirdi);
  çevrimdışı modda MiKTeX'in yardımcı araçları da paket indirmeye kalkmıyor; hata satırı
  gösterimi proje dışındaki dosyayı okumuyor.
- Dev bir resim dosya listesinde tarayıcıyı kilitlemiyor (küçük resmi bilgisayar üretiyor);
  listeyi açmak dosyaları otomatik temizlikten korumuyor. Silinemeyip kalan geçici klasörler
  (şifresi çözülmüş kopya içerebilir) bir gün sonra temizleniyor; bağ (link) olan bir çıktı
  dosyası depoya alınmıyor.
- Kritik: başkasından gelen bir LaTeX projesine konmuş bir program, XeLaTeX derlemesi sırasında
  çalışabiliyordu. XeLaTeX artık şekilleri yalnız Toolia'nın güncel Ghostscript'iyle çeviriyor
  ve içinde program dosyası bulunan klasör derlenmiyor.
- OCR ve PDF → Word dönüşümü artık en çok 6 saat sürebiliyor; sıraya aynı anda en çok 100 iş
  girebiliyor ve bozuk değerli (çok uzun ad, geçersiz açı) istekler en baştan reddediliyor.
- `CON.rapor.pdf` gibi Windows'un aygıt saydığı adlar artık dosya adı olarak kullanılmıyor;
  klasör yolunda `%` olan LaTeX projelerinde EPS şekiller çevriliyor.
- Güvenlik açığı bilinen eski LuaTeX sürümlerinde (TeX Live 2022 ve öncesi, eski MiKTeX)
  LuaLaTeX artık çalıştırılmıyor; bu sürümlerde bir belge komut çalıştırabiliyordu. TeX Live
  2023'te belge LuaLaTeX'i kendiliğinden seçtiremiyor, motoru elle seçmek gerekiyor. Ayarlar'da
  uyarı çıkıyor.
- Aynı bilgisayarda çalışan başka bir yerel sitenin sayfası (ör. `127.0.0.1:3000`) artık
  Toolia'ya oturumla istek atamıyor. Telefon modunda bağlantısı kesilen cihaz canlı iş
  durumunu almayı hemen bırakıyor; cihaz bilgisayarın önizleme resimlerine ulaşamıyor ve
  önizleme önbelleğini boşaltamıyor.
- Telefon modunda cihaza giden hata ve iş iletileri artık bilgisayarın klasör yollarını ve
  kullanıcı adını göstermiyor. Yüklenen bir HTML dosyasındaki betik, PDF'e bilgisayardaki dosya
  yolunu yazamıyor.
- LaTeX derlemesinde belgenin ürettiği dev günlükler ve yüzlerce sözlük/dizin bildirimi
  artık belleği ve süreyi tüketmiyor; dış araçların çok uzun çıktı satırları bölünüyor. Diski
  dolduran bir belgenin derlemesi duruyor.
- Telefon modunda cihazın yüklediği ve sabitlediği dosyalar (imzalar dahil) artık
  bilgisayarda kalıcı yer kaplamıyor: "Bağlantıları kes" onları siliyor, kesilmezse cihaz
  oturumu bittikten sonra temizlik siliyor. Bilgisayarda sabitlenen dosya kalır. Boyutu
  önceden bildirilmeyen yüklemede de disk dolmadan duruluyor.
- "Meta veriyi temizle" artık PDF'teki etkin içeriği de siliyor: program ya da JavaScript
  çalıştıran, form verisini dışarı gönderen ve başka dosya açan bağlantılar ve eylemler, sayfa
  açılınca kendiliğinden çalışan tetikleyiciler, dosya ekleri, küçük resimler ve resimlerin
  meta verisi. Web bağlantıları ve sayfa içi bağlantılar yerinde kalıyor.
- Kaldırma, kurulum klasörünü artık sabit bir PowerShell komutuyla siliyor; klasör yolunda `%`
  ya da Türkçe dışı karakter olunca eski betik yanlış yolu deneyebiliyordu. CI'daki GitHub
  eylemleri değişmez sürümlere sabitlendi.
- Küçük sağlamlaştırmalar: güncelleme denetimi yalnız Toolia'nın kendi sürüm sayfasına bağlantı
  veriyor; ayarlarda denetim karakteri olunca ayar dosyası bozulmuyor; formüllerde boyut ve
  makro genişletme sınırı var.
- Aşırı uzun sayfa aralıkları, çok sayıda kare içeren ya da sonraki karesi dev olan resimler ve
  sıkıştırma bombası Office dosyaları artık bilgisayarı yormadan reddediliyor.
- Telefon modunda eşleşmiş cihaz artık bilgisayarın klasör yollarını (kullanıcı adı dahil)
  görmüyor, motorları yeniden yoklatamıyor ve bilgisayara güncelleme denetimi yaptıramıyor.
  Oturumu olmayan bir istemci disk doluluğunu öğrenemiyor; arayüz hata günlüğü taşırılamıyor.
- Bilgisayarın belleğini ya da diskini doldurmaya yarayan istekler sınırlandı: çok uzun bir
  sayfanın küçük resmi, aynı dosyanın yüzlerce kez istendiği ZIP, büyük imza yüklemesi ve aşırı
  oranlı bir kutuya gerdirilen resim (özellikle telefon modunda önemli).
- Markdown önizlemesinde not, resim etiketiyle uygulamanın başka uçlarına istek
  attırabiliyordu; resimler artık yalnız notun kendi resimlerinden yükleniyor. `toolia md --html`
  çıktısı da artık betik çalıştırmayan bir güvenlik politikasıyla yazılıyor.
- LibreOffice artık ağ ayarlarında da çevrimdışı: bir belge ya da LibreOffice'in kendisi
  internete çıkmak isterse istek kapalı bir adrese gidip düşüyor (ek güvenlik katmanı).
- Telefon modunda eşleşmiş bir cihaz bilgisayardaki Markdown şablonlarını görebiliyor,
  silip değiştirebiliyordu. Artık her cihazın kendi şablonları var; bağlantılar kesilince silinir.
- Güçlü sıkıştırmada Ghostscript, `@` ya da `-` ile başlayan dosya adını seçenek sanabiliyordu;
  yolda `%` olunca çıktı bozuluyordu. Dosya artık her zaman dosya olarak veriliyor.
- LaTeX derlemesi artık kullanıcının ortam değişkenlerini (ör. API anahtarları) TeX'e
  geçirmiyor; bir belge LuaLaTeX ile bunları okuyup PDF'e yazabiliyordu. Linux'ta (TeX Live) TeX
  artık proje dışındaki dosyaları (`/etc/...`, `../`) okuyamıyor; alt klasördeki ana dosya üst
  klasöre başvuruyorsa ne yapılacağı söyleniyor.
- Kalıcı güvenlik kuralları (`GUVENLIK_KURALLARI.md`) ve bunları denetleyen otomatik engeller
  (ruff güvenlik kuralları, kural testleri) eklendi; kod yazan ajanlar kuralları her oturumda
  görüyor.
- Windows'un kendi programları (PowerShell, cmd, Gezgin) artık tam yolla çağrılıyor: komut satırı
  bir klasörde çalışırken oraya bırakılmış aynı adlı sahte program çalışabiliyordu. PATH'te
  `.bat`/`.cmd` sarmalayıcıları motor olarak kullanılmıyor.
- Paylaşılan bilgisayarda başka bir kullanıcının oturum çerezini alması engellendi: süreç
  sahibi denetimi `X-Forwarded-For` başlığıyla atlatılabiliyordu. Sunucu artık bu başlığa
  bakmıyor; denetim emin olamadığında reddediyor ve Linux'ta da çalışıyor.
- Tarayıcıda açılan herhangi bir web sitesi, uygulamanın adresine özel bir yol isteyerek
  Windows'un ağ paylaşımına bağlanmasını ve parola özetini (NTLMv2) göndermesini
  sağlayabiliyordu. Arayüz dosyaları artık açılışta bir kez listeleniyor; istekteki yol
  dosya sisteminde hiç aranmıyor.
- Klasör seçme penceresi, masaüstü kısayolları ve paket imza denetimi PowerShell'e yolları
  artık betiğin içine yazarak değil ayrı değer olarak veriyor. Yolda tipografik kesme işareti
  (`’`) olunca PowerShell onu dize sonu sayıyor ve yolun geri kalanını komut olarak
  çalıştırabiliyordu.
- Başkasından gelen bir Markdown notu ya da LaTeX projesi, ağ paylaşımını gösteren bir resim,
  `\input`, `\usepackage` ya da kaynakça yoluyla (`//sunucu/pay/...`) Windows'un o
  bilgisayara bağlanıp parola özetini göndermesine yol açabiliyordu. Bu yollar artık dosya
  sistemine hiç verilmeden eleniyor. Kasa ağ paylaşımındaysa göreli resim yolları yine
  çalışır; ağdaki bir kaynakçayı kullanmak için `.bib` dosyasını projeye ekle.
- biblatex'in kaynak listesi (`.bcf`) artık biber gibi XML olarak okunuyor; okunamazsa
  kaynakça oluşturulmuyor. Eski denetim, kaynağın XML'in farklı biçimlerine saklandığı
  durumları görmüyordu.
- HTML → PDF'te belgenin betikle açtığı yeni pencere (`window.open`) çevrimdışı denetimin
  dışında kalıyordu ve başka bir bilgisayara bağlanabiliyordu; denetim artık bütün pencereleri
  kapsıyor.
- OCR, komut satırının çalıştığı klasöre bırakılmış Python dosyalarını yükleyebiliyordu (ör.
  İndirilenler'de `toolia ocr` çalıştırınca). Artık yüklemiyor.
- LuaLaTeX ağ erişimi (`--nosocket`) kapalı çalışıyor; biber'in çıktı klasörü ve günlük dosyası
  sabit. Boşlukla, noktayla başlayan ya da `...tex` gibi ana dosya adları reddediliyor.

## 0.15.0 — 2026-11-28

LaTeX → PDF: Overleaf projelerini bilgisayarında, süre sınırına takılmadan derle.

### LaTeX → PDF
- **Yeni araç: LaTeX → PDF.** Overleaf'ten indirilen proje `.zip`'i ya da ana `.tex` (yanındaki
  resim, PDF şekil ve `.bib` dosyalarıyla) bilgisayarda, Overleaf'in süre sınırına takılmadan derlenir. Ana dosya
  `\documentclass` satırından bulunur (öncelik `main.tex`); derleyici `% !TEX program` satırından
  ya da paketlerden seçilir (`fontspec` → XeLaTeX), elle de seçilebilir. Kaynakça (bibtex /
  biber), dizin (makeindex), sözlük (glossaries, makeindex ile), kısaltma listesi
  (nomencl) ve çapraz başvurular için gereken ek geçişler kendiliğinden yapılır. EPS şekiller
  Ghostscript ile önceden PDF'e çevrilir (kabuk komutu gerekmez).
- MiKTeX'te `cm-super` yazı tipleri yoksa ilk pdfLaTeX derlemesinden önce bir kez kurulur
  (T1 kodlamalı belgeler bulanık çıkmasın); düğmeyle kurulan MiKTeX'te eksik paketlerin sormadan
  inmesi açılır. TeX Live'da eksikse Ayarlar'da kurulum komutu gösterilir.
- `minted` / `svg` gibi kabuk komutu isteyen paketlerde ne olduğunu ve ne yapılabileceğini
  anlatan ileti. Türkçe babel'in kısaltmaları (`= : !`) cleveref / biblatex / `width=` hatalarına
  yol açtığında `shorthands=off` önerilir.
- `main.tex` yoksa ana dosya, öbür dosyaları içe alan ve kendisi içe alınmayan dosya olarak
  seçilir (tez.tex, thesis.tex gibi adlar öncelikli). imakeidx ile birden çok dizin, bozuk
  `.bib` için biber/bibtex hatasının dosya ve satırı, paket dosyalarındaki hatalar (ör. fontspec
  pdfLaTeX'le derlenince "XeLaTeX seç") okunur iletiyle gösterilir.
- Gerçekçi 29 Overleaf projesiyle denendi (makale, biblatex, natbib, XeLaTeX + Windows yazı
  tipleri, beamer, tez + dizin, EPS, sözlük, LuaLaTeX, Türkçe dosya adı); ısınmış derleme 3–9 sn.
  Linux'ta (Ubuntu 26.04, TeX Live 2025) aynı set ve testler de geçti; Linux kurulum ipucuna
  `cm-super` eklendi (yoksa Türkçe harfler PDF'te aranamıyor). Bulunamayan yazı tipi için
  okunur ileti.
- Overleaf gibi: hata olsa da PDF üretilebiliyorsa üretilir, hatalar dosya ve satır numarasıyla
  uyarı olarak gösterilir; PDF çıkmazsa ilk hata okunur bir dille bildirilir ("Eksik paket:
  tikzcd.sty"). Tanımsız atıf/etiket ve bitmap (Type 3) yazı tipi uyarısı.
- TeX dağıtımı pakete eklenmez: MiKTeX ya da TeX Live bulunur; yoksa Ayarlar'dan ve araç
  ekranından tek düğmeyle MiKTeX kurulur (winget). Perl gerekmez (MiKTeX'in latexmk'si Perl
  istediği için latexmk kullanılmaz). Komut satırı: `toolia latex proje.zip`.
- Güvenlik: kabuk komutları (`\write18`) kapalı, projedeki `latexmkrc` okunmaz, zip açılırken
  güvensiz yollar ve aşırı boyut reddedilir. TeX diskteki başka dosyaları okuyabildiği için
  derleme telefon modunda kapalıdır.
- **Bağımsız güvenlik denetimi (2026-11-28, `LATEX_DENETIM_RAPORU.md`), yayımdan önce
  kapatıldı:** makeglossaries-lite üzerinden komut çalıştırma (artık kullanılmıyor; sözlükler
  `.aux`'tan sıkı denetimle okunur), biber.conf ile proje dışına yazma (`--noconf`, sabit
  çıktı) ve biber'in uzak kaynak indirmesi (proje dışını gösteren kaynakta biber çalışmaz).
  Ayrıca zip'te NTFS akışı / Windows aygıt adları / ortak kota / sıkıştırma bombası,
  seçenek gibi okunan dosya adları, eski `main.pdf`'in başarı sayılması, süre bütçesi,
  eşzamanlı derleme sınırı, `toolia motorlar`'ın isteğe bağlı LaTeX yüzünden hata vermesi,
  Linux'ta büyük harfli `.TEX`, `\%` sonrası paket algılama, preamble/sınıf dosyasındaki
  fontspec, özel sözlük türleri, telefon modunda arayüz ve erişilebilirlik düzeltmeleri.
  CI'da TeX'li ayrı bir iş gerçek derleme testlerini çalıştırır.

## 0.14.0 — 2026-11-21

Linux masaüstü kurulum paketi ve İngilizce arayüz desteği.

### Linux desteği ve kurulum paketi
- **Hazır Linux paketi (`Toolia-0.14.0-linux-x86_64.tar.gz`)**: gömülü Python 3.11
  (`python-build-standalone`), bütün Python bağımlılıkları ve derlenmiş arayüz paketin içinde;
  yönetici izni istemeden `./kur.sh` ile `~/.local/opt/toolia` altına kurulur (`~/.local/bin/toolia`,
  uygulama menüsü `.desktop` girişi ve kelebek simgesi). Belgeler ve ayarlar
  `~/.local/share/Toolia` klasöründe ayrı saklanır; `./kaldir.sh` temizce kaldırır.
- **Dağıtıma göre tek komut motor kurulumu**: kurulum sonunda eksik dış motorlar (LibreOffice,
  Tesseract + Türkçe dil paketi, Ghostscript, Chromium/Chrome) denetlenir ve dağıtıma göre
  (`apt` / `dnf` / `pacman`) tek kurulum komutu sunulur.
- **Masaüstü penceresi ve yerel bütünleşme**: `toolia uygulama` Linux'ta Chrome/Chromium/Edge
  uygulama penceresi (`--class=Toolia`), `zenity` / `kdialog` / `notify-send` ileti kutusu,
  `xdg-open` yedeği ve `SIGTERM`/`SIGHUP` temiz kapanışı destekler. Klasör seçme
  (`zenity` / `kdialog`) ve dosya yöneticisinde gösterme (`dbus-send FileManager1` / `xdg-open`)
  artık Linux masaüstünde de çalışır.
- **Snap Chromium / LibreOffice uyumu**: Snap paketleri otomatik tespit edilir, Ayarlar'da uyarı
  gösterilir ve geçici dosyalar/profil Snap'in okuyabildiği `~/snap/<paket>/common` altına alınır.
- **Telefon modu iyileştirmeleri**: `docker0`, `virbr0`, `tun0`, `wg0` gibi sanal/VPN ve kapalı
  arayüzler elenir; çoklu ağ arayüzü varsa Ayarlar'da QR kodu seçilen IP'ye göre değiştirilebilir;
  Linux'ta `sudo ufw allow <port>/tcp` güvenlik duvarı ipucu gösterilir.
- **Motor ve font tespiti**: Linux'ta LibreOffice sürümü `versionrc` dosyasından okunur, Office
  font uyarıları `fc-list` ile gerçek kurulu fontlara bakar, Tesseract kurulu ama Türkçe dil
  paketi eksikse Ayarlar'da ve CLI'da doğrudan `tesseract-ocr-tur` kurulum komutu görünür;
  PDF editörü Linux sistem font klasörlerini (Liberation, DejaVu) de tanır.

### İngilizce arayüz (TR / EN)
- **Ayarlar → Görünüm → Dil**: Sistem / Türkçe / English seçimi (tüm ekranlar, araçlar,
  komut paleti, motor açıklamaları, tarih biçimi ve PDF varsayılan metinleri dahil 840+ anahtar).
- Çeviri bütünlüğü denetimi (`web/scripts/i18n-eksik.mjs` + Vitest testleri).

## 0.13.0 — 2026-11-21

Güvenlik sürümü ve arayüz yenilemesi. **0.12.x kullanan herkesin güncellemesi önerilir**: özellikle
sağ tık → Gönder menüsündeki açık, dışarıdan gelen bir dosyanın adıyla bilgisayarda komut
çalıştırılmasına izin veriyordu.

### Güvenlik
- **Gönder → PDF'e çevir / JPG'ye çevir**: adında `&` olan bir dosya (ör. `fatura&calc&.pdf`)
  bilgisayarda komut çalıştırabiliyordu. Gönder menüsü artık komut istemini (cmd) hiç kullanmıyor;
  dosya adındaki hiçbir karakter komut olarak yorumlanamaz.
- **HTML / Markdown → PDF**: kötü niyetli bir HTML ya da not, baskı sırasında bilgisayarı başka bir
  sunucuya (Windows dosya paylaşımı, SMB) bağlatabiliyordu; bu, Windows oturum parolasının
  özetini sızdırabilirdi. Artık başka bilgisayarı gösteren adresler hiç açılmıyor.
- **Telefon modu**: telefonun oturumu eşleştiği ağ adresine bağlı ve 8 saat sonra kapanıyor;
  QR kodu 10 dakika geçerli. Telefon yalnızca kendi yüklediği dosyaları ve işlerini görüyor:
  bilgisayardaki belgeler, imzalar ve Obsidian kasası ona kapalı. Böylece aynı Wi-Fi'de oturumu
  ele geçiren biri bilgisayardaki belgelere ulaşamıyor.
- **Sıkıştırma bombası**: birkaç MB'lık özel hazırlanmış bir Word/Excel dosyası uygulamanın
  gigabaytlarca bellek tüketmesine yol açabiliyordu; artık sınırlı okunuyor, aşırı sıkıştırılmış
  dosya "sıkıştırma bombası olabilir" diye reddediliyor.
- **Paylaşılan bilgisayar**: aynı bilgisayardaki başka bir Windows kullanıcısı uygulamaya
  bağlanıp dosyalarını göremiyor. Aynı bilgisayardaki başka bir yerel web sitesi uygulamaya
  istek gönderemiyor.
- **LibreOffice**: her dönüşümde makrolar kapalı, dış bağlantılar güncellenmiyor (sürümün
  varsayılanlarına güvenilmiyor). LibreOffice ya da Ghostscript güvenlik güncellemesi almayan
  eski bir sürümse Ayarlar'da uyarı çıkıyor.
- **Motorların bulunması**: komut satırı bir klasörde çalıştırıldığında o klasöre bırakılmış
  sahte bir `soffice` / `gswin64c` / `winget` artık gerçek programın yerine geçmiyor.
- **İndirilen paketi doğrulama**: sürüm sayfasında zip'in SHA-256 özeti (`.sha256`) var; README
  `Get-FileHash` ile nasıl doğrulanacağını anlatıyor.
- **Bilinen istisna**: Markdown / HTML baskısında kullanılan Microsoft Edge kendi Microsoft
  hizmetlerine bağlanabiliyor; belgelerin içeriği bu bağlantıda yok (ölçüldü). README'de yazıyor.

### Arayüz

Kapsamlı UI/UX denetimi ve "Sıcak Atölye" arayüz yenilemesi (yalnızca ön yüz `web/src/`).

### Eklenenler
- **Evrensel Biçim Dönüştür**: Tek ekranda PDF (`→ PNG, JPG, Word .docx, Excel .xlsx`), resimler (`JPG/PNG/WEBP/TIFF/HEIC → JPG/PNG/WEBP/TIFF/PDF`) ve Office/HTML/TXT belgeleri (`→ PDF` veya kendi ailesi içi) dönüştürülebiliyor; belge türüne göre hedef sekmesi ve seçenekler kendiliğinden uyarlanıyor.
- **Sık kullanılanlar (favoriler) & kategori süzgeci**: Ana sayfada araçlar kategori sekmeleriyle (`Tümü | Dönüştür | Düzenle | Ekle | Optimize`) süzülebiliyor; kartlardaki yıldızla sabitlenen araçlar üstte **Sık kullanılanlar** şeridinde (`localStorage`) kalıyor.
- **Her ekrandan sürükle-bırak**: İşler, Ayarlar ve Ana Sayfa'da dosya pencereye sürüklenince buzlu cam bırakma katmanı açılıyor ve dosya türüne göre doğru araca yönlendiriliyor.
- **Renk kodlu kıvrık köşeli dosya rozetleri**: PDF, Word, Excel, Sunu, Resim ve Markdown dosyaları tek bakışta renk ve biçimle ayrılıyor.
- **Modern geçiş ve geri bildirimler**: Bölümler arası `View Transitions API` geçişleri, `<dialog>` ve komut paletinde `@starting-style` + `allow-discrete` animasyonları, yelpaze gibi açılan bırakma illüstrasyonu, çalışan iş çubuğunda parıltı, tamamlanınca çizilerek beliren SVG onay işareti ve Sıkıştır ekranında önce/sonra görsel tasarruf çubuğu.

### İyileştirilenler & Sadeleştirilenler
- **Sıcak Atölye görsel dili**: Soğuk gri tuval yerine sıcak fildişi zemin (`#f6f4ef`), koyu temada ince üst ışık kenarları, buzlu cam üst çubuk (`backdrop-filter`) ve 3B tuş görünümlü `<kbd>` kısayolları.
- **Ana sayfa dengesi**: *Dönüştür* grubu tam genişlikte öne çıkarılıp **Biçim Dönüştür** vurgulu ana kart yapıldı; 6 kutuluk statik "Bırakınca ne olur?" bloğu tek satırlık açılır **Akıllı yönlendirme** çekmecesine sadeleştirildi.
- **Koyu tema & erişilebilirlik**: Önizleme kâğıdı koyu temada göz yormayan yumuşak kreme alındı; tekil odak/hover parlaklıkları, mobil (390 px) ve tablet (900 px) düzenleri sıfır yatay taşmayla doğrulandı.

## 0.12.2 — 2026-11-21

- **Masaüstü simgesi artık değişiyor**: 0.12.1'i kurunca masaüstünde eski turuncu "PDF" simgesi
  kalıyordu (Windows simgeyi dosya yoluna göre önbelleğe alıyor, yol aynıydı). Simge dosyasının
  adı artık sürümü taşıyor ve kurulum Windows'un simge önbelleğini yeniliyor.
- **Görev çubuğu simgesi keskin**: bulanık görünüyordu; artık her boyut için ayrı çizilmiş simge
  kullanılıyor.
- **Pencerenin başlık çubuğu temayı izliyor**: uygulamada koyu temayı seçince başlık çubuğu da
  koyu oluyor (önce Windows açık temadaysa koyu sayfanın üstünde beyaz bir şerit kalıyordu).

## 0.12.1 — 2026-11-21

- **Yeni simge**: turuncu "PDF" simgesinin yerine Toolia'nın kelebeği (masaüstü, Başlat, Gönder
  menüsü, "Uygulamalar" listesi, tarayıcı sekmesi ve uygulamanın üst çubuğu). Kanatlar
  uygulamadaki dört araç grubunun renginde.
- **Daha küçük paket**: indirilen zip 301 → 230 MB, kurulu hâli 755 → 618 MB. Kullanılmayan
  parçalar (bir kütüphanenin kapalı tuttuğumuz yapay zekâ modülü, video desteği) artık pakete
  girmiyor; hiçbir özellik değişmedi.

## 0.12.0 — 2026-11-20

PDF'in yanında artık biçim dönüştürme: fotoğraflar ve Office belgeleri. Uygulamanın yeni adı **Toolia** (eski adı PDF Atölyesi).

**Kurulum ve güncelleme**: yeni paketi indirip ayıkla, **Kur**'a çift tıkla. Eski sürümü
kaldırmaya gerek yok; belgelerin, imzaların ve ayarların korunur. Kurarken uygulama
penceresi kapalı olmalı. Masaüstündeki "PDF Atölyesi" simgesi "Toolia" olur (eskisi
kendiliğinden silinir).
Eski "PDF Atölyesi" kurulumu kendiliğinden kaldırılır; belgelerin, imzaların, şablonların
ve ayarların ilk açılışta yeni klasöre (`%LOCALAPPDATA%\Toolia`) taşınır.

### Yeni araç: Biçim Dönüştür
- **Resimler**: JPG, PNG, WEBP, HEIC (iPhone), GIF, TIFF, BMP → JPG, PNG, WEBP ya da TIFF.
  Telefon fotoğrafları doğru yönde çıkar; saydam resim JPG'e giderken saydam yerler seçtiğin
  renkle (varsayılan beyaz) dolar; JPG/WEBP'te kalite ayarlanır. Hareketli GIF'in yalnız ilk
  karesi alınır (söylenir).
- **Office belgeleri** (LibreOffice ile, aynı tür içinde): Word ↔ DOCX, ODT, RTF, TXT; Excel ↔
  XLSX, ODS, CSV; PowerPoint ↔ PPTX, ODP. Eski `.doc`, `.xls`, `.ppt` dosyalarını yeni biçime
  çevirmek de bununla olur.
- CSV, Türkçe Excel'de çift tıklayınca doğru açılır (`;` ayraç, ğ/ş/ı bozulmaz). Birden çok
  sayfalı kitaptan CSV'ye yalnız ilk sayfa gider; bu söylenir.
- Parolalı bir Office belgesi beklemeden "parola korumalı" hatası verir.
- Birden çok dosya birlikte çevrilir; biri bozuksa diğerleri yine çevrilir.

### Yeni yollar
- Ana sayfaya resim ya da Office belgesi bırakınca "PDF'e çevir" ya da "Başka biçime
  dönüştür" diye sorulur.
- İşler ve dosyalar'da uygun her dosyada **Dönüştür…** düğmesi.
- Sağ tık → Gönder → **JPG'ye çevir**: HEIC/PNG/WEBP fotoğrafları uygulamayı açmadan JPG
  yapar, dosyanın yanına yazar.

### Düzeltmeler
- Sayfa aralığı yazarken: "1 3" artık sessizce 13. sayfa olmuyor, hata veriyor; tek başına
  "-" hata; "HEPSİ" ve "tümü" her yazılışta tanınıyor; çok büyük sayılar ve "²" gibi
  karakterler çökme yerine anlaşılır hata veriyor.

## 0.11.0 — 2026-11-17

Yeni görünüm, yeni araç (Sayfa Düzeni ve Yazdırma), Markdown şablonları ve telefon modunun
tek tıkla açılması.

**Kurulum ve güncelleme**: yeni paketi indirip ayıkla, **Kur**'a çift tıkla. Eski sürümü
kaldırmaya gerek yok; belgelerin, imzaların ve ayarların korunur. Kurarken PDF Atölyesi
penceresi kapalı olmalı.

### Yeni görünüm
- Arayüz baştan tasarlandı: ferah açık zemin, her araç grubunun kendi rengi ve ikonu, daha
  okunur yazı tipi. **Açık / koyu tema** düğmesi üst çubukta (seçmezsen Windows'un temasını
  izler).
- Üst menü sayfayı kaydırınca da yerinde kalıyor. **Araçlar**'ın yanındaki ok, 16 aracın hepsini
  her ekrandan açıyor; **Araç ara** (Ctrl+K ya da `/`) yazarak araca götürüyor.
- Ana sayfada **Son dosyalar** ve bir dosyayı bırakınca hangi aracın açılacağı görünüyor.
- Bir iş başka ekrandayken biterse üst çubukta "1 iş bitti" yazıyor.
- Araç ekranları aynı düzende: solda dosyalar ve seçenekler, sağda özet ve büyük eylem
  düğmesi; sonuç kartında dosya adları artık kesilmiyor.

### Yeni araç: Sayfa Düzeni ve Yazdırma
- Bir kağıda birden çok sayfa (N-up), ders slaytlarının yanına çizgili not alanı, kenar kırpma ve
  büyük sayfayı birkaç A4'e bölerek poster basma.

### Markdown → PDF
- **Şablon ekle** menüsü: 14 hazır şablon (ders notu başlığı, ödev / lab raporu, tanım, teorem,
  örnek ve çözüm, soru – cevap, dikkat ve özet kutuları, 2 sütunlu sınav özeti, numaralı formül,
  tablo, kod, görev listesi, sayfa sonu).
- **Kendi şablonların**: editörde bir metni seç (ya da seçmeden notun tamamını) ve "şablon
  olarak kaydet"; sonra tek tıkla eklenir. Yeniden adlandırılabilir, silinebilir. Şablonlar
  belgelerin yanında `sablonlar` klasöründe `.md` dosyaları olarak durur, temizlikte silinmez.
- **Formülleri onar** düğmesi: ChatGPT gibi araçlardan yapıştırılan `\( … \)` ve `\[ … \]`
  formüllerini `$ … $` biçimine çevirir (Ctrl+Z ile geri alınır). Önizleme bu formülleri onarmadan
  da doğru çiziyor.
- Yeni "2 sütunlu sınav özeti" düzeni. Obsidian'daki `[[#Başlık]]` bağlantıları PDF'te o başlığa
  götüren tıklanır bağlantı oluyor.

### Telefon modu
- Ayarlar'da telefon modunu açınca ne olacağını anlatan bir pencere çıkıyor; **Aç ve yeniden
  başlat** deyince uygulama birkaç saniyede kendini yeniden başlatıyor ve QR kod görünüyor.
  Artık "baslat.bat'ı çalıştır" gibi bir adım yok.
- Wi-Fi Windows'ta "Ortak ağ" olarak görünüyorsa telefon bağlanamaz; pencere bunu ve nasıl
  düzeltileceğini anlatıyor.

### Düzeltmeler
- **Klasörde göster** her dosyada Belgeler klasörünü açıyordu; artık dosyanın klasörünü açıp
  dosyayı seçili gösteriyor.
- Şifre penceresi açılınca yazmaya doğrudan şifre alanında başlanıyor.
- Büyük ya da bozuk dosyalarda çökme ve bellek sorunları giderildi; sayfa düzenleyicide
  kaydetme sürerken ikinci bir kaydetme başlamıyor; büyük PDF'lerde küçük resimler daha hızlı.
- Koyu temada açılışta bir an beyaz ekran görünmüyor.

## 0.10.0 — 2026-11-08

Yeni araçlar: PDF → Word ve PDF → Excel; A0'a kadar kağıt.

**Kurulum ve güncelleme**: yeni paketi indirip ayıkla, **Kur**'a çift tıkla. Eski sürümü
kaldırmaya gerek yok; belgelerin, imzaların ve ayarların korunur. Kurarken PDF Atölyesi
penceresi kapalı olmalı.

### Yeni araçlar
- **PDF → Word**: yazı, paragraf, tablo ve resimler düzenlenebilir bir Word belgesine (.docx)
  aktarılıyor. Sayfa aralığı seçilebiliyor.
- **PDF → Excel**: PDF'teki tablolar (çizgili ya da çizgisiz) Excel dosyasına (.xlsx) yazılıyor.
  Sayfadan sayfaya süren tablo tek tablo olarak birleşiyor; "1.234,56" gibi tutarlar Excel'de
  toplanabilir sayı oluyor, telefon / hesap numarası ve tarihler olduğu gibi kalıyor.

### Büyük kağıtlar
- Resim → PDF ve Markdown → PDF'te **A2, A1 ve A0** kağıt seçilebiliyor (önce en büyüğü A3'tü).
- PDF → Resim A0 paftayı 300 DPI'da da çıkarabiliyor; sayfa çok büyükse seçilebilecek en yüksek
  DPI söyleniyor.

### Diğer
- Sayfa düzenleyicide büyük önizlemeyi Esc ile kapatıp hemen oklarla başka sayfaya geçince
  klavye odağı bazen önizlenen sayfaya geri sıçrıyordu; artık geçtiğin sayfada kalıyor.
- Linux'ta kaynak koddan çalışma (README'de "Linux" bölümü).

## 0.9.1 — 2026-11-07

İlk arkadaş denemesinden gelenler ve ürün deneyimi.

**Kurulum ve güncelleme**: yeni paketi indirip ayıkla, **Kur**'a çift tıkla. Eski sürümü
kaldırmaya gerek yok; belgelerin, imzaların ve ayarların korunur. Kurarken PDF Atölyesi
penceresi kapalı olmalı.

### Büyük dosyalar
- Dosya başına sınır 1 GB'tan **8 GB**'a çıktı (tek seferde toplam 16 GB).
- Çok büyük bir dosya sınırı aşarsa sayfa düzenleyici artık bunu söylüyor (önce hiçbir şey
  olmuyordu).
- Sayfa düzenleyici büyük PDF'lerde yalnızca ekranda görünen sayfaları yüklüyor; 2 GB'lık
  dosyanın tamamı tarayıcı belleğine çekilmiyor.

### Sıkıştırma
- **Güçlü** sıkıştırma taranmış/pafta dosyalarında çok daha hızlı (248 MB'lık örnekte 2,5 dk →
  30 sn) ve ilerlemeyi gösteriyor; uzun işlerde geçen süre yazıyor.
- Bütün seviyeler gömülü yazı tiplerini küçültüyor: yazı ağırlıklı PDF'ler belirgin biçimde daha
  çok küçülüyor (örnekte %20 → %61), kalite ve metin aynı kalıyor.
- Dosya az küçüldüyse nedeni söyleniyor (ör. "dosyanın çoğu yazı; büyük kazanç beklenmez").

### Ayarlar ve ilk açılış
- Ayarlar ekrandan değişiyor: dosyaların saklanma süresi, Obsidian kasası (Klasör seç…),
  Markdown için varsayılan tema ve kağıt, telefon modu. Geliştirici bilgileri "Gelişmiş" altında.
- Telefon modu masaüstü uygulamasından açılıyor; port ya da telefon modu değişince uygulama
  pencere kapanmadan yeniden başlıyor.
- İlk açılışta kısa tanıtım ve eksik bir şey varsa (ör. LibreOffice) ne yapılacağı.

### Kullanım
- Bir ekran hata verirse beyaz sayfa yerine açıklama ve hata kimliği çıkıyor.
- Markdown önizlemesi yazarken kaydığın yerde kalıyor.
- İşler ve dosyalar: bütün işlerin adı Türkçe, dosyalar yeniden adlandırılabiliyor, "Klasörde
  göster"; telefonda dosya listesi kart düzeninde.
- Sayfa düzenleyici yalnızca klavyeyle de kullanılabiliyor (oklar, Boşluk, Alt+oklarla taşıma).

### Lisans
- PDF Atölyesi GNU AGPL v3 ile lisanslı (LICENSE).

## 0.9.0 — 2026-11-07

İlk masaüstü paketi: tek dosyadan kurulum, kendi penceresinde çalışan uygulama, gömülü OCR
(Türkçe + İngilizce) ve Ghostscript.
