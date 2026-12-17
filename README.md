# Umut Bağı - Engelsiz Dayanışma Platformu

Umut Bağı, engelli bireyler ile destek olmak isteyen bağışçıları güvenli, KVKK uyumlu ve erişilebilir bir arayüzde bir araya getiren yardımlaşma ve sosyal dayanışma platformudur.

---

## 📌 Proje Durumu ve Öne Çıkan Özellikler

| Modül / Özellik | Durum | Açıklama |
| :--- | :---: | :--- |
| **Backend & REST API (Flask)** | ✅ Tamamlandı | Application Factory deseni ve modüler Blueprint yapısı (`auth.py`, `main.py`, `pages.py`, `reports.py`, `voice.py`). |
| **Güvenlik & Oturum Yönetimi** | ✅ Tamamlandı | Sunucu taraflı oturum yönetimi, CSRF koruması (`security.py`), rol tabanlı erişim denetimi (`admin_required`, `login_required`), PII filtreleme. |
| **Veritabanı & ORM (SQLite / PostgreSQL)** | ✅ Tamamlandı | SQLAlchemy modelleri (`user.py`, `listing.py`, `report.py`), şema hazırlama (`build.py`) ve örnek veri yükleme (`seed.py`, `seed.sql`). |
| **Fernet Şifreli Rapor & Manuel Vakıf Doğrulaması** | ✅ Tamamlandı | KVKK açık rıza kaydı, statik dizin dışında Fernet ile şifreli PDF saklama (`report_service.py`), yetkili vakıf yöneticisi tarafından manuel doğrulama, denetim kaydı (audit log) ve süreli temizleme (`purge_expired_reports.py`). |
| **Erişilebilir Sesli AI Asistanı** | ✅ Tamamlandı | Sesli ihtiyaç/bağış ilanı oluşturma ve kayıt akışı (`voice.py`, `voice_assistant.py`), çok turlu takip soruları, KVKK PII maskeleme, SSB EVREN AI (yerli bulut) + yerel kural tabanlı fallback. |
| **Erişilebilir Web Arayüzü (Frontend)** | ✅ Tamamlandı | Responsive, cam efektli (glassmorphism) tasarım, ekran okuyucu ve sesli etkileşim dostu akışlar. |
| **Otomatik Test Paketi** | ✅ Tamamlandı | `pytest -v` ile 18 kapsamlı entegrasyon/birim testi (`tests/`) ve `verify_app.py` duman testi. |
| **Docker & Render Dağıtım Desteği** | ✅ Tamamlandı | Python 3.11 tabanlı `Dockerfile` ve Persistent Disk destekli `render.yaml`. |

---

## 🛠️ Mimari Genel Bakış

Proje, geliştirme hızı ve veri bütünlüğü sağlamak amacıyla katmanlı **Monolitik Mimari** ile tasarlanmıştır:

1. **Modüler Katmanlar:** Rotalar (`app/routes/`), iş mantığı servisleri (`app/services/`), güvenlik yardımcıları (`app/security.py`) ve ORM modelleri (`app/models/`) açıkça ayrılmıştır.
2. **Güvenli Rapor Doğrulama Akışı:** Engelli sağlık kurulu raporları hiçbir harici yapay zekâ servisine veya otomatik devlet doğrulama sistemine gönderilmez. Belgeler yalnızca KVKK açık rızası ile yüklenir, `cryptography` (Fernet) ile şifrelenerek `app/static/` dışındaki bir dizinde saklanır ve yetkili vakıf yöneticisi tarafından manuel olarak incelenip (`Doğrulandı`, `Doğrulanamadı`, `Yetersiz belge`) karar altına alınır.
3. **Erişilebilir Sesli AI Asistanı:** Görme engelli veya klavye/form kullanımında zorluk yaşayan kullanıcılar için sesli olarak ihtiyaç/bağış ilanı oluşturma ve kullanıcı kaydı/iletişim doldurma desteği sunar. `EVREN_API_KEY` tanımlıysa Türkiye içindeki SSB EVREN AI (OpenAI uyumlu) modeli ile yapısal çıktı üretir; anahtar yoksa veya erişim hatası oluşursa yerleşik kural tabanlı Türkçe ayrıştırıcı (fallback) ile kesintisiz çalışır. Metin içindeki T.C. kimlik numarası gibi hassas veriler KVKK gereği maskelenir.

---

## 💻 Teknoloji Yığını (Tech Stack)

- **Dil & Çalışma Zamanı:** Python **3.11+** (`cryptography==48.0.0` ve `render.yaml` ile uyumlu)
- **Backend:** Flask 3.0.2 (Application Factory Pattern), Flask-SQLAlchemy 3.1.1, Flask-Cors 4.0.0, Gunicorn 21.2.0
- **Veritabanı:** SQLite (lokal geliştirme/test) / PostgreSQL (`psycopg2-binary==2.9.9`, üretim)
- **Şifreleme & Güvenlik:** `cryptography==48.0.0` (Fernet simetrik şifreleme), oturum tabanlı CSRF koruması, `HttpOnly` / `SameSite=Lax` / `Secure` çerez politikaları
- **Sesli AI Entegrasyonu:** SSB EVREN AI (`evren-llmapi.ssyz.org.tr/v1`, opsiyonel, veriler yurt dışına çıkmaz) + yerel Türkçe kural tabanlı fallback motoru
- **Frontend:** Vanilla HTML5, CSS3 (Glassmorphism), Vanilla JavaScript, Web Speech API (sürekli STT/TTS)
- **Test:** `pytest>=8.0.0`
- **Konteynerizasyon & Dağıtım:** Docker (`python:3.11-slim`), Render Blueprint (`render.yaml`)

---

## 🔒 Güvenlik ve KVKK / GDPR Uyumluluğu

- **Açık Rıza Zorunluluğu:** Rapor yüklenmeden önce kullanıcıdan KVKK açık rıza onayı alınır ve metin özeti (`consent_text_hash`) ile zaman damgası `consent_records` tablosuna kaydedilir.
- **Statik Dizin Dışında Şifreli Saklama:** Yalnızca geçerli PDF başlığına (`%PDF-`), `application/pdf` MIME tipine ve 5 MB sınırına uyan dosyalar kabul edilir; Fernet ile şifrelenip tahmin edilemez dosya adlarıyla `REPORT_STORAGE_DIR` (varsayılan `instance/encrypted_reports`) dizinine yazılır. `app/static/` altına kayıt yapılması servis katmanında engellenir.
- **Manuel Vakıf Yöneticisi İncelemesi:** Rapor dosyaları yalnızca `admin` rolündeki oturum sahiplerine çözülerek sunulur. Her görüntüleme, karar ve temizleme işlemi `audit_logs` tablosuna kaydedilir.
- **Süreli Saklama ve İmha:** Rapor dosyaları varsayılan 30 gün (`REPORT_RETENTION_DAYS`) sonunda `purge_expired_reports.py` veya `flask purge-expired-reports` komutu ile diskten kalıcı olarak silinir.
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
│   │   └── 📄 report.py                    # ConsentRecord, HealthReport, ManualVerificationRecord, AuditLog
│   ├── 📁 routes/                          # API ve sayfa blueprint'leri
│   │   ├── 📄 __init__.py                  # API blueprint kayıt merkezi
│   │   ├── 📄 auth.py                      # Kimlik doğrulama ve oturum API'leri
│   │   ├── 📄 main.py                      # İlan CRUD, eşleştirme ve filtreleme API'leri
│   │   ├── 📄 reports.py                   # Şifreli rapor yükleme, yönetici inceleme ve karar API'leri
│   │   ├── 📄 voice.py                     # Erişilebilir Sesli AI Asistanı API'leri
│   │   └── 📄 pages.py                     # Jinja2 HTML sayfa rotaları
│   ├── 📁 services/                        # İş mantığı servis katmanı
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
│   ├── 📄 conftest.py                      # Ortak test istemcisi ve geçici veritabanı fixture'ları
│   ├── 📄 test_report_workflow.py          # Şifreli rapor, KVKK, manuel onay, CSRF ve purge testleri
│   └── 📄 test_voice_assistant.py          # Sesli AI asistanı, rol sınırı, PII maskeleme ve fallback testleri
│
├── 📄 Dockerfile                           # Python 3.11 slim + build.py + Gunicorn konteyner tanımı
├── 📄 render.yaml                          # Render Web, Cron ve PostgreSQL Blueprint yapılandırması
├── 📄 requirements.txt                     # Python bağımlılık listesi
├── 📄 .env.example                         # Ortam değişkeni şablonu
├── 📄 build.py                             # Veritabanı tablolarını ve sütunlarını güvenli hazırlama betiği
├── 📄 purge_expired_reports.py             # Süresi dolmuş şifreli raporları temizleme (cron) betiği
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
| `ALLOWED_ORIGINS` | `*` | `/api/*` CORS izinli kökenleri (canlıda uygulama domaini ile sınırlandırın). |
| `REPORT_ENCRYPTION_KEY` | *(Fernet anahtarı)* | Şifreli PDF depolama için zorunlu 32-bayt URL-safe base64 Fernet anahtarı. |
| `REPORT_RETENTION_DAYS` | `30` | Yüklenen şifreli sağlık raporlarının saklama süresi (gün). |
| `REPORT_STORAGE_DIR` | `instance/encrypted_reports` | *(Opsiyonel)* Şifreli rapor dosyalarının yazılacağı kalıcı dizin (`app/static` dışında olmalı). |
| `ENABLE_DEMO_LOGIN` | `false` | Demo giriş uç noktasını açar; canlı ortamda her zaman `false` olmalıdır. |
| `EVREN_API_KEY` | *(boş)* | *(Opsiyonel)* evren.ssyz.org.tr üzerinden alınan `evren_llm_...` anahtarı. Boşsa yerel kural tabanlı ayrıştırıcı çalışır. |
| `EVREN_MODEL` | `evren-llm-7b` | Kullanılacak EVREN AI model adı (`EVREN_API_BASE_URL` ile birlikte). |

Fernet anahtarı üretmek için:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

---

## 🚀 Kurulum ve Lokal Çalıştırma

### Ön Koşullar
- **Python 3.11+**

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

### Render (`render.yaml`) ve Persistent Disk / Cron Mimari Notu
`render.yaml`, web servisi için `/var/data` bağlama noktasında bir **Persistent Disk** ve `REPORT_STORAGE_DIR=/var/data/encrypted_reports` yapılandırması tanımlar.

> **Önemli Mimari Kısıt:** Render üzerinde Persistent Disk yalnızca tek bir servise bağlanabilir; **Render Cron Job servisleri web servisiyle Persistent Disk paylaşmaz**. Bu nedenle `umut-bagi-report-purge` cron servisi ayrı bir konteynerde çalışırken PostgreSQL veritabanındaki süresi dolmuş kayıtları güncelleyebilse de web servisinin `/var/data/encrypted_reports` diskindeki şifreli `.enc` dosyalarına doğrudan erişip silemez.
>
> Canlı üretim ortamında dosya imhasının kesintisiz çalışması için şu iki yaklaşımdan biri tercih edilmelidir:
> 1. Şifreli rapor dosyalarını yerel disk yerine paylaşımlı bir **harici nesne depolama** hizmetinde (Amazon S3, Cloudflare R2, Google Cloud Storage vb.) saklamak, **veya**
> 2. Temizleme işlemini bağımsız disk erişimi olmayan bir cron konteyneri yerine, `/var/data` diskine erişimi olan **web servisi üzerinden** (ör. yalnızca gizli belirteçle çağrılabilen korumalı bir iç temizleme uç noktası veya web servisi içi görev tetikleyicisi ile) çalıştırmak.

---

## 📝 Testler ve Doğrulama

Tüm otomatik test paketini (`tests/test_report_workflow.py` ve `tests/test_voice_assistant.py`) çalıştırmak için:
```bash
pytest -v
```

Geçici ve izole bir SQLite veritabanı üzerinde temel model/akış doğrulaması yapmak için:
```bash
python verify_app.py
```
