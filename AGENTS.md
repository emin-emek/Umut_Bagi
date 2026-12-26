# Umut Bağı: yapay zekâ ajanları için ortak kurallar

Bu dosyayı projede çalışan bütün ajanlar (Claude Code, Codex, Antigravity) okur. Depo herkese açıktır: buraya anahtar, parola, kişisel bilgi veya özel plan yazmayın.

Umut Bağı, engelli bireylerle bağışçıları bir araya getiren bir Flask uygulamasıdır. Sağlık bilgisi ve ev adresi işler; gizlilik ve erişilebilirlik her özellikten önce gelir. Özellikler, ayarlar ve klasörler için `README.md`, dış servisler için `docs/` klasörüne bakın.

## Değişmeyen kararlar

Bunları kullanıcı verdi. Değiştirmek gerekiyorsa önce kullanıcıya sorun.

- **Üç rol vardır:** engelli birey (`disabled`), bağışçı (`donor`), yönetici (`admin`). Firma veya kargo görevlisi için yeni rol, hesap ya da panel eklenmez. `/deneme-kargo` yalnızca deneme ekranıdır.
- **Teslimat yalnızca kargoyladır.** Elden teslim yoktur.
- **Adres gizlidir.** Bağışçı ve satıcı firma alıcının telefonunu ve adresini hiçbir ekranda veya API yanıtında görmez. Adresi yalnızca yönetici, paketin `UB-...` koduyla ve denetim kaydı bırakarak açar. Paket teslim edilince adres açılmaz.
- **Bağışçının iki yolu vardır:** "Elimde var" (eşyasını tarif eder, kargo kodu alır) ve "Üstlen" (uygun ürünü anlaşmalı medikal firmadan alır). Engelli bireyden ayrıca kabul istenmez. Bugün gerçek bir firma bağlı değildir; "Üstlen" örnek ürünlü deneme mağazasını açar (`app/services/shipping.py`).
- **Kimlik kartı görüntüsü istenmez ve saklanmaz.** Yanlışlıkla yüklenen dosya kimlik belgesi olarak tanınırsa kaydedilmeden reddedilir. Rapor kararını yönetici verir; OCR sonucu resmî doğrulama değildir.
- **Raporlar yapay zekâ servisine gönderilmez.** Yalnızca EVREN AI kullanılır: ilan metni maskelendikten, bağış fotoğrafı konum bilgisi silindikten sonra gider. `EVREN_API_KEY` yokken yerel ayrıştırıcı çalışmaya devam etmelidir.
- **Giriş yapmayan ziyaretçi** ihtiyaç ilanında yalnızca eşyayı, kategoriyi ve ili görür. API yanıtında bunların yanında yalnızca `id` ve `status` gibi teknik alanlar bulunur; kişiyi tanıtan bilgi eklenmez (`_serialize_for_guest`, `app/routes/main.py`).
- **Ödeme denemedir.** Paycell'in test ortamı kullanılır; gerçek kart bilgisi istenmez, gerçek para çekilmez.

## Kim ne yapar

| Ajan | Asıl görevi |
| :--- | :--- |
| Claude Code | Planlama, birkaç dosyaya yayılan geliştirme, hata çözümü |
| Codex | Pull request incelemesi, eksik testler, sınırları belli küçük düzeltmeler |
| Antigravity | Uygulamayı tarayıcıda deneme, arayüz ve erişilebilirlik düzeltmeleri |

Bu bir başlangıç dağılımıdır; kullanıcının o anki isteği tablodan önce gelir.

- Bir dalda aynı anda tek ajan yazar. İşe başlamadan `git status` ve `git branch` ile bakın; size ait olmayan, kaydedilmemiş değişiklik varsa dokunmayın, kullanıcıya söyleyin.
- `app/static/js/main.js`, `app/routes/main.py` ve `app/templates/admin.html` büyüktür ve çakışmaya açıktır. İki ajan bu dosyalarda aynı anda çalışmaz.
- Aynı anda iki iş yürüyecekse her biri ayrı bir git worktree'de yapılır.
- Kodu yazan ajan kendi işini onaylamaz; başka bir ajan inceler. Yazım düzeltmesi gibi küçük işlerde inceleme gerekmez.
- İnceleyen ajan kodu değiştirmez, bulduklarını yazar. Düzeltmeyi dalın sahibi yapar.
- Yalnızca istenen işi yapın. Yolda gördüğünüz başka sorunu düzeltmeyin, bildirin.

## Çalıştırma

```bash
pip install -r requirements.txt
python scripts/run_demo.py    # http://localhost:5001/auth/view
python run_app.py             # http://127.0.0.1:5000
```

Denemeler için `scripts/run_demo.py` kullanın: örnek veriyle açılır, asıl veritabanına dokunmaz ve her açılışta `instance/deneme.db` dosyasını sıfırlar. `run_app.py` ise `.env` ayarlarını ve asıl yerel veritabanını kullanır.

## Test

İş bitmeden ikisi de geçmelidir:

```bash
node --check app/static/js/main.js
python -m pytest tests -q
```

- Bütün testler tek işlemde yaklaşık 5 dakika sürer. `pip install pytest-xdist` kuruluysa `-n auto` ekleyin; GitHub da böyle çalıştırır.
- Çalışırken yalnızca ilgili dosyayı çalıştırın, örneğin `python -m pytest tests/test_shipping.py -q`.
- Belge okuma testleri Tesseract ve Türkçe dil verisi ister.
- Davranış değişikliği testiyle birlikte gelir. Testi geçirmek için testi silmeyin veya gevşetmeyin.
- Çalıştırmadığınız testi "geçti" diye yazmayın.

## Kod kuralları

- Arayüz metinleri, hata iletileri, yorumlar ve commit mesajları Türkçedir. Değişken ve işlev adları İngilizcedir.
- Kullanıcıya görünen metin kısa ve sade olur; teknik terim kullanılmaz.
- Rotalar `app/routes/`, iş kuralları `app/services/`, tablolar `app/models/` altındadır.
- **Veritabanı değişikliği üç yerde yapılır:** model, `schema.sql` ve `app/__init__.py` içindeki `ensure_schema_columns`. Model ve `ensure_schema_columns` hem SQLite hem PostgreSQL'de çalışmalıdır; `schema.sql` yalnızca SQLite için referanstır.
- **Yazma istekleri** CSRF belirteci ister. Tek istisna kargo firmasının bildirimidir (`/api/kargo/olay`); çerez kullanmaz, imza ve zaman damgasıyla doğrulanır. Yeni istisna eklemeyin. Rotaları `login_required`, `admin_required` ve gerekiyorsa `rate_limit` ile koruyun (`app/security.py`); ayrıca kaydın o kullanıcıya ait olduğunu denetleyin.
- **HTML'e yazılan kullanıcı metni** her yerde kaçışlanır: `main.js` içinde `escapeHtml`, `admin.html` içinde `esc`, Jinja şablonlarında otomatik kaçış (`|safe` kullanmayın). Güvenlik ilkesi satır içi koda izin verdiği için bu zorunludur.
- **Dış kaynak yoktur:** yazı tipi, ikon ve betikler `app/static/vendor/` altından gelir, CDN eklenmez.
- `style.css` veya `main.js` değişince `app/templates/base.html` içindeki `?v=` numarasını artırın.
- Yeni ayar eklenince `.env.example` ve `README.md` de güncellenir.
- Kişisel verinin kullanımı değişirse `app/privacy.py` içindeki metin ve sürüm numarası da güncellenir.
- Zaman UTC saklanır (`utc_now`), gün hesabı Türkiye tarihine göre yapılır (`turkey_date`); ikisi de `app/models/report.py` içindedir.
- Yöneticinin kişisel veriyi görmesi ve verdiği kararlar `record_audit_log` ile kaydedilir (`app/services/report_service.py`).
- SMS metninde eşya adı, sağlık bilgisi, adres veya kişi adı yazmaz (`app/services/notifications.py`).

## Erişilebilirlik

Kullanıcıların bir bölümü ekran okuyucu, yalnızca klavye veya sesli komut kullanır. Arayüz değişikliğinde şunları deneyin:

- Her işlem yalnızca klavyeyle yapılabiliyor ve odak görünüyor.
- Düğme ve alanların ekran okuyucuya okunan bir adı var; anlam yalnızca renkle verilmiyor.
- Değişen durum ve hatalar ekran okuyucuya duyuruluyor.
- Sayfa 375 piksel genişlikte yana kaymıyor.

## Gizli bilgiler

- `.env`, `instance/`, `backups/` ve `yedek-anahtari.txt` içeriğini okumayın, yazdırmayın, commit etmeyin. Ayar adları için `.env.example` yeterlidir.
- Testte ve ekran görüntüsünde yalnızca uydurma kişi bilgisi kullanın.
- Günlüğe veya hata iletisine T.C. kimlik numarası, telefon, adres ya da rapor içeriği yazmayın.

## Git

- `main` dalına doğrudan commit atılmaz. Her iş için kısa, Türkçe karakter içermeyen bir dal açılır: `ilan-sikayeti`.
- Commit başlığı `Alan: ne değişti` biçimindedir: `Kargo: kodsuz kalan eşleşmelere de otomatik kod ver`.
- Commit, push ve pull request yalnızca kullanıcı isteyince yapılır. Birleştirme kararı kullanıcınındır.
- Zorla push, geçmişi yeniden yazma ve başkasının dalını veya worktree'sini silme yapılmaz.
- Pull request açıklamasında ne değiştiği, nasıl denendiği ve denenmeyen ne kaldığı yazar.

## Code Review Rules

Bulguları önem sırasıyla, dosya ve satır numarasıyla, hatanın nasıl ortaya çıkacağını anlatarak yazın. Sorun yoksa bunu açıkça söyleyin. Önce şunlara bakın:

1. Telefon, adres, tam ad, T.C. kimlik numarası veya sağlık bilgisi yetkisiz birine gidiyor mu? Yalnızca ekrana değil, JSON yanıtına da bakın.
2. Kullanıcı başkasının ilanını, paketini veya başvurusunu görebiliyor ya da değiştirebiliyor mu?
3. Yöneticinin kişisel veriyi açması denetim kaydına yazılıyor mu?
4. Kaçışlanmamış kullanıcı metni HTML'e giriyor mu?
5. Aynı anda gelen iki istek bir ilanı iki kişiye verebiliyor mu?
6. Eski veritabanı yeni sürümle açılıyor mu?
7. "Değişmeyen kararlar" bölümüne aykırı bir şey var mı?
8. Yeni davranışın testi var mı?
