# Güvenlik Politikası (Security Policy)

*Concise English summary below.*

## Desteklenen sürümler

| Sürüm | Durum |
|---|---|
| `1.0.x` | ✅ Güvenlik güncellemeleri alıyor |
| `0.16.x` ve öncesi | ⚠️ Eski sürüm; `1.0.x` sürümüne güncelleyin |

## Güvenlik açığı bildirimi

Bir güvenlik açığı bulduysanız lütfen **herkese açık GitHub Issue açmayın**. Bunun yerine özel olarak bildirin:

- **GitHub Security Advisories (önerilen):** Depodaki *Security → Advisories → New draft security advisory*
  (`https://github.com/CagriBurk/Toolia/security/advisories/new`) üzerinden gizli bildirim açın.
- **Doğrudan iletişim:** Depo sahibine GitHub profili üzerinden özel olarak ulaşın.

Mümkünse yeniden üretme adımlarını, etkilenen sürümü ve varsa zararsız kavram kanıtını (PoC)
ekleyin.

## Tehdit modeli ve koruma özeti

Toolia'nın temel güvenlik hedefi şudur: **başkasından gelen bir dosyayı açmak, kullanıcının
bilgisayarına, hesabına ya da verisine zarar veremez** ve belge içeriği internete çıkmaz.

- **Güvenilmeyen girdiler:** Dışarıdan gelen belgeler (PDF, Office, resim, HTML, Markdown, `.tex`,
  `.zip` ve içindeki yollar), motorların ürettiği ara dosyalar (`.aux`, `.bcf`, `.log`), tarayıcıda
  açık başka yerel web siteleri (`127.0.0.1`), aynı bilgisayardaki diğer kullanıcı hesapları,
  telefon modundaki yerel ağ ve dağıtım zinciri.
- **Motor varsayımı:** LibreOffice, Ghostscript, MuPDF, Tesseract, Chromium/Edge ve TeX motorları
  ele geçirilebilir kabul edilir; girdiler daraltılır, ağ ve dosya erişimi kısıtlanır.
- **Başlıca önlemler:**
  - HTML/Markdown → PDF baskısı ölü vekil sunucu ve istek süzme ile ağa kapalı çalışır; UNC/SMB
    ağ yolları (`\\sunucu\...`) dosya sistemine verilmeden reddedilir.
  - LibreOffice her dönüşümde makroları kapalı, taze ve izole bir profille çalışır; zip bombaları
    açılmadan önce reddedilir.
  - LaTeX → PDF derlemesi `-no-shell-escape` ile çalışır; `latexmkrc`, `biber.conf`,
    `makeglossaries-lite` ve uzak `biber` kaynakları engellenir; ortam değişkenleri (API
    anahtarları vb.) süzülür.
  - Yerel sunucu `Origin`, `Sec-Fetch-Site` ve oturum belirteci denetimi uygular; telefon modu
    tek kullanımlık QR, eşleştiği ağ adresine bağlı 8 saatlik oturum ve sahip yalıtımı kullanır.
  - Tüm kalıcı güvenlik kuralları ve otomatik engeller için bkz.
    [GUVENLIK_KURALLARI.md](GUVENLIK_KURALLARI.md); geçmiş denetim kararları ve bilinen borçlar için
    bkz. [GUVENLIK_PLANI.md](GUVENLIK_PLANI.md).

## Şeffaf çevrimdışı istisnaları

Toolia belgelerinizi hiçbir sunucuya yüklemez; ancak aşağıdaki üç durumda dış ağ bağlantısı
oluşabilir:

1. **Microsoft Edge (Windows):** HTML/Markdown → PDF baskısında ve masaüstü uygulama penceresinde
   kullanılan Edge, kendi Microsoft hizmetlerine (telemetri/güncelleme vb.) bağlanabilir. Ağ
   çıkışı testlerinde (`tests/guvenlik/ag_cikisi.py`) bu trafikte **belge içeriğinin yer almadığı**
   doğrulanmıştır.
2. **MiKTeX otomatik paket indirme (Windows, LaTeX → PDF):** Kurulu olmayan bir LaTeX paketi
   istendiğinde MiKTeX CTAN üzerinden eksik paketi otomatik indirebilir. Belge içeriği
   gönderilmez; istenirse arayüzdeki "Çevrimdışı derle" seçeneği veya komut satırında
   `toolia latex --cevrimdisi` kullanılabilir.
3. **İsteğe bağlı güncelleme denetimi:** Yalnızca kullanıcı Ayarlar ekranından açıkça
   "Güncellemeleri denetle" düğmesine bastığında Toolia'nın kendi GitHub Releases sayfasına tek
   bir `GET` isteği gönderilir; telefon modundaki cihazlar bu denetimi tetikleyemez.

---

## English summary

- **Supported versions:** `1.0.x` receives security updates. Please upgrade from `0.16.x` or
  earlier.
- **Reporting vulnerabilities:** Do **not** open a public issue. Report privately via
  [GitHub Security Advisories](https://github.com/CagriBurk/Toolia/security/advisories/new) or by
  contacting the repository owner directly.
- **Threat model:** Untrusted documents, engine intermediate files, other local websites, other
  local OS users, LAN peers in phone mode, and the supply chain are all treated as untrusted.
  External engines (LibreOffice, Ghostscript, MuPDF, Tesseract, Edge/Chromium, TeX) are assumed
  compromisable: rendering runs offline, LibreOffice runs with macros disabled in fresh profiles,
  zip bombs and UNC/SMB paths are blocked, and local API endpoints enforce `Origin`,
  `Sec-Fetch-Site`, and session isolation. Full rules (`K1`–`K12`) live in
  [GUVENLIK_KURALLARI.md](GUVENLIK_KURALLARI.md) and history in
  [GUVENLIK_PLANI.md](GUVENLIK_PLANI.md).
- **Transparent offline exceptions:** Documents never leave your machine, with three known
  network exceptions:
  1. **Microsoft Edge** may contact Microsoft's own telemetry/service endpoints (verified to
     contain no document content).
  2. **MiKTeX** (Windows LaTeX → PDF) may auto-install missing packages from CTAN unless offline
     mode (`toolia latex --cevrimdisi` or the UI offline option) is used.
  3. **Optional update check** connects to GitHub Releases only when explicitly triggered by the
     local user.
