# Umut Bağı - Engelsiz Dayanışma Platformu

Umut Bağı, engelli bireyler ile destek olmak isteyen bağışçıları güvenli, KVKK uyumlu ve erişilebilir bir arayüzde bir araya getiren yardımlaşma ve sosyal dayanışma platformudur.

---

## 📌 Proje Durumu ve Öne Çıkan Özellikler

| Modül / Özellik | Durum | Açıklama |
| :--- | :---: | :--- |
| **Backend & REST API (Flask)** | ✅ Tamamlandı | Application Factory deseni ve modüler Blueprint yapısı (`auth.py`, `documents.py`, `main.py`, `pages.py`, `reports.py`, `voice.py`). |
| **Güvenlik & Oturum Yönetimi** | ✅ Tamamlandı | Sunucu taraflı oturum yönetimi, CSRF koruması (`security.py`), rol tabanlı erişim denetimi (`admin_required`, `login_required`), PII filtreleme. |
| **Veritabanı & ORM (SQLite / PostgreSQL)** | ✅ Tamamlandı | SQLAlchemy modelleri (`user.py`, `listing.py`, `report.py`, `document_verification.py`), şema hazırlama (`build.py`) ve örnek veri yükleme (`seed.py`, `seed.sql`). |
| **Barkodlu Rapor Onayı** | ✅ Tamamlandı | İhtiyaç sahibi e-Devlet barkodunu ve T.C. kimlik numarasını girer, yönetici e-Devlet Belge Doğrulama sayfasında kontrol eder. Barkodu olmayan raporlar şifreli yüklenir. Kimlik görüntüsü alınmaz; karar verilince barkod, numara ve dosya silinir. |
| **Rapor Ön Kontrolü** | ✅ Tamamlandı | Yüklenen rapor için yerel Tesseract OCR, belge türü tanıma ve hesaptaki adla karşılaştırma (`services/documents/`). Kimlik belgesi tanınırsa dosya kaydedilmez. Resmî doğrulama değildir; karar yöneticinindir. |
| **Erişilebilir Sesli AI Asistanı** | ✅ Tamamlandı | Kayıtta ve ilanda sorular sırayla sesle sorulur, cevap beklenir ve "Doğru mu?" diye tekrar edilir (`voice.py`, `voice_listing.py`, `voice_assistant.py`). Söylenen eşya önce yerel kurallarla tanınır; tanınmazsa ve anahtar varsa maskelenmiş cümle SSB EVREN AI'ye (yerli bulut) sorulur. |
| **Erişilebilir Web Arayüzü (Frontend)** | ✅ Tamamlandı | Mobil uyumlu, yüksek kontrast modlu, klavye, ekran okuyucu ve sesli etkileşim dostu akışlar. |
| **Otomatik Öneri (Evet / Hayır)** | ✅ Tamamlandı | İhtiyaç ilanına uyan bağış bulununca kişiye gerekçesiyle tek soru sorulur (`services/matching.py`). Form doldurulmaz, ölçü veya kilo istenmez; ilanda yazmayan bilgi uyarı olarak gösterilir. Bağış önce en uzun süredir bekleyene 24 saat ayrılır, cevap gelmezse sıradakine geçer; 3 kişi cevap vermezse herkese açılır. Kişi isterse ilanları kendisi de arar. Kişiye Bildirimler sayfasından haber verilir; Turkcell Mesaj Üssü bağlanırsa SMS de gider ([docs/sms-bildirimleri.md](docs/sms-bildirimleri.md)). |
| **Hesabım** | ✅ Tamamlandı | Kişi adını, telefonunu ve adresini değiştirir, hesabını kendisi siler (`services/account.py`). Yeni adres açık ilanlara ve yola çıkmamış paketlere de geçer. Yolda paketi olan hesap silinemez. |
| **İlan Düzenleme** | ✅ Tamamlandı | Kişi, eşleşme olmadan ilanının başlığını, açıklamasını, cihaz cevaplarını, yerini, fotoğrafını ve teslimat bilgisini düzeltir (`PUT /api/listings/<id>`). Eşyanın türü değişmez; bekleme sırası türe göredir. Bağış o an birine soruluyorsa ve hâlâ uyuyorsa o kişiye haber gider, uymuyorsa sıra ilerler. |
| **İlan Şikâyeti** | ✅ Tamamlandı | Üye, ilanı nedenini seçerek şikâyet eder; yönetici "Şikâyetler" bölümünde ilanı kaldırır veya şikâyeti kapatır (`services/complaints.py`). İlan kendiliğinden kalkmaz. Şikâyet edeni ilan sahibi görmez. Sonuç şikâyet edene, kaldırma kararı ilan sahibine bildirilir. |
| **Mesajlaşma** | ✅ Tamamlandı | Eşleşen bağışçı ile ihtiyaç sahibi, telefon ve adres paylaşmadan site içinde yazışır. Kişisel bilgi, para isteme, küfür ve tehdit içeren mesaj gönderilmez; ağır durumda konuşma durur ve yöneticiye düşer. Konuşma kapatılabilir ve şikâyet edilebilir. BiP neden kullanılmadı: [docs/mesajlasma.md](docs/mesajlasma.md) |
| **Fotoğraftan İlan** | ✅ Tamamlandı | Bağışçı "Fotoğraftan doldur" deyince EVREN görsel modeli ürün türünü ve görünen durumu seçer, form dolar, bağışçı kontrol eder (`services/photo_assistant.py`). Fotoğraf kendiliğinden gönderilmez. Anahtar yoksa düğme görünmez. |
| **Otomatik Test Paketi** | ✅ Tamamlandı | `pytest -v` ile entegrasyon/birim testleri (`tests/`) ve `verify_app.py` duman testi. |
| **Docker & Render Dağıtım Desteği** | ✅ Tamamlandı | Python 3.11 tabanlı `Dockerfile` ve Persistent Disk destekli `render.yaml`. |

---

## 🛠️ Mimari Genel Bakış

Proje, geliştirme hızı ve veri bütünlüğü sağlamak amacıyla katmanlı **Monolitik Mimari** ile tasarlanmıştır:

1. **Modüler Katmanlar:** Rotalar (`app/routes/`), iş mantığı servisleri (`app/services/`), güvenlik yardımcıları (`app/security.py`) ve ORM modelleri (`app/models/`) açıkça ayrılmıştır.
2. **Rapor Onayı Akışı:** Raporlar hiçbir harici yapay zekâ servisine gönderilmez. Kullanıcı e-Devlet barkodunu verir (veya barkodsuz raporunu yükler), yetkili yönetici elle doğrular (`Doğrulandı`, `Doğrulanamadı`, `Yetersiz belge`). Karardan sonra yalnızca sonuç, tarih ve raporun geçerlilik süresi kalır; süre dolunca onay kendiliğinden düşer.
3. **Erişilebilir Sesli AI Asistanı:** Görme engelli veya klavye/form kullanımında zorluk yaşayan kullanıcılar için sesli olarak ihtiyaç/bağış ilanı oluşturma ve kullanıcı kaydı/iletişim doldurma desteği sunar. `EVREN_API_KEY` tanımlıysa Türkiye içindeki SSB EVREN AI (OpenAI uyumlu) modeli ile yapısal çıktı üretir; anahtar yoksa veya erişim hatası oluşursa yerleşik kural tabanlı Türkçe ayrıştırıcı (fallback) ile kesintisiz çalışır. Metin içindeki T.C. kimlik numarası gibi hassas veriler KVKK gereği maskelenir.

---

## 💻 Teknoloji Yığını (Tech Stack)

- **Dil & Çalışma Zamanı:** Python **3.11+** (`cryptography==51.0.1` ve `render.yaml` ile uyumlu)
- **Backend:** Flask 3.1.3 (Application Factory Pattern), Flask-SQLAlchemy 3.1.1, Flask-Cors 6.0.5, Gunicorn 27.0.1
- **Veritabanı:** SQLite (lokal geliştirme/test) / PostgreSQL (`psycopg2-binary==2.9.9`, üretim)
- **Şifreleme & Güvenlik:** `cryptography==51.0.1` (Fernet simetrik şifreleme), oturum tabanlı CSRF koruması, `HttpOnly` / `SameSite=Lax` / `Secure` çerez politikaları
- **Sesli AI Entegrasyonu:** SSB EVREN AI (`evren-llmapi.ssyz.org.tr/v1`, opsiyonel, veriler yurt dışına çıkmaz) + yerel Türkçe kural tabanlı fallback motoru
- **Frontend:** HTML5, CSS3 (`app/static/css/style.css`; derleme adımı yoktur), Vanilla JavaScript, Web Speech API (sürekli STT/TTS). İkonlar (Font Awesome Free 6.4.0) ve yazı tipleri (metinde az gören okurlar için tasarlanmış Atkinson Hyperlegible Next, başlıklarda okumayı kolaylaştırmak için tasarlanmış Lexend) `app/static/vendor/` altından sunulur; harici CDN kullanılmaz. Sarı ihtiyacı, mavi bağışı gösterir, görseller gerçek ilan fotoğraflarıdır. Ana sayfadaki sarı şerit, kaldırımlardaki kılavuz yoldur (`app/static/img/yol-*.svg`): çubuk "yürü", nokta "geldin" demektir.
- **Test:** `pytest>=8.0.0`
- **Konteynerizasyon & Dağıtım:** Docker (`python:3.11-slim`), Render Blueprint (`render.yaml`)

---

## 🔒 Güvenlik ve KVKK / GDPR Uyumluluğu

- **Aydınlatma ve Açık Rıza Ayrı:** Aydınlatma metni `/aydinlatma` sayfasındadır ve yalnızca "okudum" bilgisi alınır. Açık rıza ayrı metin ve ayrı kutudur; kayıtta (ihtiyaç sahibi rolü) ve rapor başvurusunda istenir. İkisi de metin özeti ve zaman damgasıyla `consent_records` tablosuna yazılır. Metinler `app/privacy.py` içindedir ve canlıya geçmeden önce hukukçu incelemesi gerektirir.
- **Veri Minimizasyonu:** Kimlik kartı görüntüsü istenmez ve kabul edilmez. Barkod ve T.C. kimlik numarası Fernet ile şifreli saklanır, karar verilince silinir.
- **Telefonla Hesap:** Kayıt ve giriş cep telefonuyla yapılır, e-posta isteğe bağlıdır. Teslimat adresi yalnızca ihtiyaç sahibinden istenir. Numara, Turkcell Hızlı Giriş kullanılırsa doğrulanır ve parola gerekmez; şimdilik yalnızca deneme ekranı vardır ([docs/hizli-giris.md](docs/hizli-giris.md)). Parolayla açılan hesapta numara doğrulanmaz; böyle bir hesaba Hızlı Giriş ile ilk girişte hesabın parolası da sorulur.
- **Adresi Gizli Teslimat:** Tek teslim şekli kargodur. İhtiyaç sahibi ilanı açarken cihaz sorularını ve adresini bir kez girer, ayrıca kabul istenmez. Bağışçı "Elimde var" derse eşyasını aynı sorularla tarif eder; uyuyorsa rastgele bir `UB-...` kodu alır. "Üstlen" derse uygun ürünü anlaşmalı firmadan alır. İki yolda da adresi yalnızca yönetici, panelde paketin koduyla ve kayda geçerek açar; paket teslim edilince adres açılmaz. Kodun kendisi adres içermez. Kargo ücretini bağışçı öder. Deneme mağazası kapalıysa yönetici "Kargo" sekmesinden alıcı bilgilerini kargo firmasının ekranına girer ve firmanın verdiği kodu yazar.
- **Adresin Silinmesi:** Alıcı "Teslim aldım" deyince ilandaki telefon ve adres silinir; onay verilmezse kod girildikten 30 gün sonra temizlik görevi siler.
- **Yöneticiye İki Adımlı Giriş:** Yönetici ilk girişinde telefonundaki doğrulama uygulamasını karekodla bağlar, sonraki girişlerde 6 haneli kod girer. Telefonunu kaybeden yönetici için: `flask reset-admin-2fa --email ornek@vakif.org`.
- **Denetim Kaydı:** Barkod, rapor ve alıcı adresi görüntüleme, karar, eşleşme onayı ve temizleme işlemleri `audit_logs` tablosuna kaydedilir.
- **Tek Kimlik, Tek Onaylı Hesap:** Onayda T.C. kimlik numarasının anahtarlı özeti (HMAC) `users.tc_hash` sütununa yazılır; aynı numarayla ikinci hesap onaylanamaz. Özetin anahtarı `REPORT_ENCRYPTION_KEY` değerinden türetilir; bu anahtar değişirse eski özetler eşleşmez.
- **İptal Edilebilen Oturum:** Oturumlar `user_sessions` tablosundadır; çıkışta silinir ve çerezin kopyası çalışmaz. Yönetici oturumu 8 saatte veya 30 dakika hareketsizlikte kapanır.
- **Temizlenen İlan Görselleri:** Görseller EXIF/GPS bilgisi olmadan ve rastgele adla kaydedilir. Önceki sürümden kalan görseller için bir kez `flask clean-listing-images` çalıştırın.
- **Eşleşme Sınırı:** Bir bağışçı en çok 3 ihtiyacı göndermeden üstlenebilir, bir ihtiyaç sahibinin en çok 3 açık talebi olabilir. Üstlenilip 72 saatte ödenmeyen veya kargoya verilmeyen ihtiyaç yeniden yayınlanır.
- **Süreli Saklama ve İmha:** Karar verilmeyen başvuruların verileri en geç `REPORT_RETENTION_DAYS` (varsayılan 30) gün sonunda silinir. Docker kapsayıcısı temizliği (`purge_expired_reports.py`) saatte bir kendisi çalıştırır; Docker dışında bu betiği zamanlayıcıyla çalıştırın.
- **PII Maskeleme & CSRF:** Sesli asistan girişlerindeki 11 haneli T.C. kimlik numarası gibi hassas veriler işlenmeden önce maskelenir; tüm yazma (POST/PUT/PATCH/DELETE) istekleri CSRF belirteci ile korunur.

---

## 📂 Proje Klasör Yapısı

```text
📁 umut_bagi/
│
├── 📁 app/                                 # Flask Uygulama Kökü
│   ├── 📁 models/                          # SQLAlchemy ORM modelleri
│   │   ├── 📄 __init__.py
│   │   ├── 📄 user.py                      # Kullanıcı modeli (disabled, donor, admin)
│   │   ├── 📄 listing.py                   # İhtiyaç ve bağış ilanı modeli
│   │   ├── 📄 document_verification.py     # VerificationApplication, UploadedDocument
│   │   └── 📄 report.py                    # ConsentRecord, HealthReport, ManualVerificationRecord, AuditLog
│   ├── 📁 routes/                          # API ve sayfa blueprint'leri
│   │   ├── 📄 __init__.py                  # API blueprint kayıt merkezi
│   │   ├── 📄 auth.py                      # Kimlik doğrulama ve oturum API'leri
│   │   ├── 📄 documents.py                 # Belge tanıma, tutarlılık ve yönetici inceleme API'leri
│   │   ├── 📄 main.py                      # İlan CRUD, eşleştirme ve filtreleme API'leri
│   │   ├── 📄 reports.py                   # Şifreli rapor yükleme, yönetici inceleme ve karar API'leri
│   │   ├── 📄 voice.py                     # Erişilebilir Sesli AI Asistanı API'leri
│   │   └── 📄 pages.py                     # Jinja2 HTML sayfa rotaları
│   ├── 📁 services/                        # İş mantığı servis katmanı
│   │   ├── 📁 documents/                   # Yerel OCR, sınıflandırma, alan çıkarma ve tutarlılık kontrolü
│   │   ├── 📄 masking.py                   # KVKK ad/telefon/adres maskeleme
│   │   ├── 📄 report_service.py            # Fernet şifreleme, doğrulama, KVKK ve süre dolumu temizliği
│   │   └── 📄 voice_assistant.py           # EVREN AI + yerel fallback sesli ayrıştırma ve PII maskeleme
│   ├── 📁 static/                          # Statik arayüz varlıkları
│   │   ├── 📁 css/
│   │   ├── 📁 img/
│   │   ├── 📁 js/
│   │   └── 📁 uploads/                     # Örnek ilan görselleri (şifreli raporlar burada TUTULMAZ)
│   ├── 📁 templates/                       # Jinja2 HTML şablonları
│   │   ├── 📄 base.html
│   │   ├── 📄 index.html
│   │   ├── 📄 listings.html
│   │   ├── 📄 auth.html
│   │   └── 📄 admin.html
│   ├── 📄 security.py                      # Oturum, rol denetimi ve CSRF koruması
│   └── 📄 __init__.py                      # Application Factory ve şema güncelleme yardımcısı
│
├── 📁 tests/                               # Otomatik pytest test paketi
│   ├── 📄 conftest.py                      # Proje kökünü Python yoluna ekler
│   ├── 📄 synthetic_docs.py                # Sentetik kimlik/rapor görseli üreticileri
│   ├── 📄 test_access_hardening.py         # Giriş ve kayıt sınırı, istemci IP ve CORS testleri
│   ├── 📄 test_auth_security.py            # Parola, oturum, hız sınırı ve gizli anahtar testleri
│   ├── 📄 test_consistency_fixes.py        # Akışlar arası çelişki ve regresyon testleri
│   ├── 📄 test_document_verification.py    # OCR, sınıflandırma ve belge başvurusu testleri
│   ├── 📄 test_kvkk_masking.py             # KVKK maskeleme testleri
│   ├── 📄 test_privacy_flow.py             # Barkodlu onay, rıza, kargo kodlu teslimat ve iki adımlı giriş testleri
│   ├── 📄 test_report_data_integrity.py    # Veri bütünlüğü ve dosya temizliği testleri
│   ├── 📄 test_report_workflow.py          # Şifreli rapor, KVKK, manuel onay, CSRF ve purge testleri
│   └── 📄 test_voice_assistant.py          # Sesli AI asistanı, rol sınırı, PII maskeleme ve fallback testleri
│
├── 📄 Dockerfile                           # Python 3.11 slim + build.py + Gunicorn konteyner tanımı
├── 📄 render.yaml                          # Render Web ve PostgreSQL Blueprint yapılandırması
├── 📄 requirements.txt                     # Python bağımlılık listesi
├── 📄 .env.example                         # Ortam değişkeni şablonu
├── 📄 build.py                             # Veritabanı tablolarını ve sütunlarını güvenli hazırlama betiği
├── 📄 purge_expired_reports.py             # Süresi dolmuş rapor verilerini temizleme betiği
├── 📄 schema.sql                           # SQLite uyumlu referans veritabanı şeması
├── 📄 seed.sql                             # SQL ile yüklenebilir örnek test verileri
├── 📄 seed.py                              # Örnek kullanıcı ve ilanları görselleriyle oluşturan betik
├── 📄 run_app.py                           # Lokal geliştirme sunucusu başlatıcısı
├── 📄 verify_app.py                        # Geçici veritabanı üzerinde hızlı akış doğrulama betiği
└── 📄 README.md                            # Proje dokümantasyonu
```

---

## ⚙️ Ortam Değişkenleri (`.env`)

`.env.example` dosyasını `.env` olarak kopyalayıp değerleri kendi ortamınıza göre doldurun:

| Değişken | Varsayılan / Örnek | Açıklama |
| :--- | :--- | :--- |
| `FLASK_APP` | `app:create_app` | Flask CLI uygulama fabrikası giriş noktası. |
| `FLASK_ENV` | `development` | Çalışma ortamı (`development` veya canlıda `production`). |
| `SECRET_KEY` | `change-me-to-a-secure-key` | Oturum imzalama anahtarı (canlıda rastgele ve gizli olmalı). |
| `SESSION_COOKIE_SECURE` | `false` | HTTPS canlı ortamda `true`, lokal HTTP'de `false` olmalıdır. |
| `DATABASE_URL` | `sqlite:///umut_bagi.db` | Veritabanı bağlantı dizesi (canlıda PostgreSQL URI). |
| `ALLOWED_ORIGINS` | *(boş)* | `/api/*` için izinli ek kökenler (virgülle ayrılır). Boşsa yalnızca aynı alan adı; `*` üretimde yok sayılır. |
| `LOGIN_RATE_LIMIT` / `LOGIN_RATE_WINDOW_SECONDS` | `10` / `900` | Aynı IP ve hesap için pencere (sn) başına hatalı giriş sınırı; IP ve hesap geneli sınır 5 katıdır. |
| `REGISTER_RATE_LIMIT` / `REGISTER_RATE_WINDOW_SECONDS` | `10` / `3600` | Aynı ağdan pencere (sn) başına açılabilecek yeni hesap; kayıt denemesi sınırı 5 katıdır. |
| `SESSION_MAX_HOURS` | `336` | Oturumun en uzun süresi (saat). |
| `ADMIN_SESSION_MAX_HOURS` / `ADMIN_SESSION_IDLE_MINUTES` | `8` / `30` | Yönetici oturumunun en uzun süresi (saat) ve hareketsizlik sınırı (dakika). |
| `MAX_PENDING_OFFERS` / `MAX_ACTIVE_CLAIMS` | `3` / `3` | Bağışçının üstlenip henüz göndermediği ihtiyaç, ihtiyaç sahibinin açık talep sınırı. |
| `MATCH_OFFER_EXPIRE_HOURS` | `72` | Üstlenilip ödenmeyen veya kargoya verilmeyen ihtiyacın yeniden yayınlanma süresi (saat). |
| `DELIVERY_CONFIRM_HOURS` | `72` | Kargo teslim ettiğini bildirdikten sonra alıcı onaylamazsa ilanın kapanma süresi (saat). |
| `TRUSTED_PROXIES` | *(canlıda `private,cloudflare`)* | `X-Forwarded-For` başlığına güvenilecek vekiller (`private`, `cloudflare`, `none` veya CIDR). |
| `REPORT_ENCRYPTION_KEY` | *(Fernet anahtarı)* | Şifreli PDF depolama için zorunlu 32-bayt URL-safe base64 Fernet anahtarı. |
| `REPORT_RETENTION_DAYS` | `30` | Yüklenen şifreli sağlık raporlarının saklama süresi (gün). |
| `ADMIN_2FA_REQUIRED` | `true` | Yönetici girişinde iki adımlı doğrulama. Yalnızca yerel geliştirmede `false` yapılabilir; üretimde yok sayılır. |
| `DATA_CONTROLLER_NAME` / `DATA_CONTROLLER_CONTACT` | `Umut Bağı` / `info@umutbagi.org` | Aydınlatma metninde görünen veri sorumlusu ve başvuru adresi. |
| `DATA_HOSTING_NOTE` | *(boş)* | Veriler yurt dışında tutuluyorsa aydınlatma metnine eklenecek cümle. |
| `DOC_*` | *(bkz. `.env.example`)* | Belge boyutu, sayfa, hız sınırı, günlük kota ve sınıflandırma eşikleri. |
| `TESSERACT_CMD` / `TESSDATA_DIR` | *(otomatik bulunur)* | *(Opsiyonel)* Tesseract çalıştırılabilir dosyası ve `tur.traineddata` dizini. Raporun nasıl okunduğunu denemek için: `flask test-report rapor.pdf` (ad ve numara ekrana yazılmaz). |
| `SEED_USER_PASSWORD` | *(boş)* | *(Opsiyonel)* `seed.py` örnek hesaplarına atanacak parola (en az 8 karakter). |
| `REPORT_STORAGE_DIR` | `instance/encrypted_reports` | *(Opsiyonel)* Şifreli rapor dosyalarının yazılacağı kalıcı dizin (`app/static` dışında olmalı). |
| `ENABLE_DEMO_LOGIN` | `false` | Demo giriş uç noktasını açar; canlı ortamda her zaman `false` olmalıdır. |
| `DEMO_SHOP_ENABLED` | `true` | Deneme mağazasını ve `UB-...` kargo kodlarını açar. "Üstlen" diyen bağışçı `/deneme-magaza` sayfasında öder. Paketin aşamasını deneme kargo şubesi (`/deneme-kargo`) bildirir; yönetici yalnızca "Takılan paketler" sekmesine düşenlerle ilgilenir. Gerçek ürün göndermediği için gerçek kullanıcı alınmadan önce `false` yapılmalıdır; o zaman kargo firmasının verdiği kodu yönetici girer. |
| `MESAJ_USSU_*` / `SMS_DEMO_ENABLED` | *(boş)* / `true` | Turkcell Mesaj Üssü hesabı. Boşken SMS gönderilmez; deneme açıksa gidecek metin bildirim sayfasında gösterilir. Bkz. [docs/sms-bildirimleri.md](docs/sms-bildirimleri.md) |
| `HIZLI_GIRIS_*` | *(boş)* | Turkcell Hızlı Giriş ayarları. Boşken yerelde deneme ekranı açılır, canlıda düğme görünmez. Bkz. [docs/hizli-giris.md](docs/hizli-giris.md) |
| `VOICE_LISTING_RATE_LIMIT` / `VOICE_LISTING_RATE_WINDOW_SECONDS` | `60` / `300` | Sesle ilan açarken kişinin pencere (sn) başına gönderebileceği cevap. |
| `MESSAGE_RATE_LIMIT` / `MESSAGE_RATE_WINDOW_SECONDS` | `30` / `300` | Kişinin pencere (sn) başına gönderebileceği mesaj. |
| `CARGO_WEBHOOK_SECRET` | *(boş)* | Kargo firmasının paket durumunu bildirirken kullandığı imza anahtarı (en az 32 karakter). Tanımlıysa `UB-...` kodları deneme mağazası kapalıyken de üretilir. Bkz. [docs/kargo-baglantisi.md](docs/kargo-baglantisi.md) |
| `PAYCELL_TEST_ENABLED` | `true` | Deneme mağazasının ödemesini Paycell'in herkese açık test ortamından geçirir. Yayımlanmış test kartı kullanılır, gerçek para çekilmez. Kapalıysa örnek ekran gösterilir. |
| `EVREN_API_KEY` | *(boş)* | *(Opsiyonel)* evren.ssyz.org.tr üzerinden alınan `evren_llm_...` anahtarı. Boşsa yerel kural tabanlı ayrıştırıcı çalışır. |
| `EVREN_MODEL` | `auto` | Kullanılacak EVREN AI model adı (`EVREN_API_BASE_URL` ile birlikte). |
| `EVREN_VISION_MODEL` | `qwen3-vl-30b` | Fotoğraftan ilan için görsel model. Denemek için: `flask test-photo foto.jpg` |

Fernet anahtarı üretmek için:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

---

## 🚀 Kurulum ve Lokal Çalıştırma

### Ön Koşullar
- **Python 3.11+**
- **Tesseract OCR** ve Türkçe dil verisi (`tur.traineddata`) — görsel ve taranmış belgelerin tanınması için (Docker imajında hazır gelir)

### 1. Ortam ve Bağımlılıkların Kurulması
```bash
python -m venv .venv
# Windows (PowerShell): .venv\Scripts\Activate.ps1
# Linux / macOS: source .venv/bin/activate
pip install -r requirements.txt
```

### 2. `.env` Dosyasının Hazırlanması
```bash
cp .env.example .env
```
`.env` içinde en azından `SECRET_KEY` ve geçerli bir `REPORT_ENCRYPTION_KEY` tanımlayın.

### 3. Veritabanı ve Örnek Verilerin Hazırlanması
Tabloları oluşturmak için:
```bash
python build.py
```
Örnek kullanıcıları ve görselli ilanları yüklemek için:
```bash
python seed.py
```
Örnek hesaplarla parola kullanarak giriş yapmak için önce `.env` içinde `SEED_USER_PASSWORD` tanımlayın.

Açık kayıt yönetici rolüne kapalıdır; yönetici hesabı oluşturmak için:
```bash
flask create-admin
```

### 4. Uygulamayı Başlatma
```bash
python run_app.py
```
Uygulama lokalde `http://127.0.0.1:5000` adresinde çalışacaktır.

---

## ☁️ Docker ve Render Dağıtımı

### Docker ile Çalıştırma
`Dockerfile`, `python:3.11-slim` taban imajını kullanır ve konteyner başlangıcında önce `python build.py` ile veritabanı şemasını hazırlayıp ardından Gunicorn'u başlatır:
```bash
docker build -t umut-bagi .
docker run -p 8080:8080 --env-file .env umut-bagi
```

### Türkiye'deki Bir Sunucuya Kurulum (önerilen)
`docker-compose.yml` PostgreSQL, uygulama ve şifreli günlük yedeklemeyi birlikte kurar. Adımlar: [docs/veritabani.md](docs/veritabani.md)

### Render (`render.yaml`)
`render.yaml`, web servisini `Dockerfile` ile kurar ve `/var/data` üzerinde bir **Persistent Disk** tanımlar. Şifreli dosyalar bu diskte durduğu ve Render cron servisleri diski göremediği için süresi dolan veriler ayrı bir cron servisiyle değil, web kapsayıcısının içinde saatte bir silinir.

---

## 📝 Testler ve Doğrulama

GitHub her pull request'te testleri kendisi çalıştırır (`.github/workflows/test.yml`); sonuç pull request sayfasında görünür.

Tüm otomatik test paketini bilgisayarda çalıştırmak için:
```bash
pytest -v
```

Geçici ve izole bir SQLite veritabanı üzerinde temel model/akış doğrulaması yapmak için:
```bash
python verify_app.py
```
