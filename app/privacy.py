"""
KVKK aydınlatma ve açık rıza metinleri.

Kurul'un 2026/347 sayılı ilke kararı gereği aydınlatma metni ile açık rıza metni ayrı tutulur ve ayrı
beyan alınır. Aydınlatma için yalnızca "okudum" bilgisi istenir, onay istenmez.
Metin değiştiğinde ilgili sürüm numarası da artırılmalıdır.
"""
import hashlib

from flask import current_app

from app import db
from app.models.report import ConsentRecord
from app.services import fast_login, sms
from app.services.messages import RETENTION_DAYS as MESSAGE_RETENTION_DAYS
from app.services.report_service import DELIVERY_CONTACT_RETENTION_DAYS

NOTICE_VERSION = "aydinlatma-v16"
ACCOUNT_CONSENT_VERSION = "riza-hesap-v1"
REPORT_CONSENT_VERSION = "riza-rapor-v2"

ACCOUNT_CONSENT_TEXT = (
    "Engelli birey olduğuma ilişkin bilginin, ihtiyaç ilanı açabilmem ve bağış talep edebilmem amacıyla "
    "Umut Bağı tarafından işlenmesine açık rıza veriyorum. İlanımda adımın kısaltılmış hâlinin, ilimin ve "
    "ilçemin görüneceğini biliyorum. Rızamı istediğim zaman geri alabilirim."
)
REPORT_CONSENT_TEXT = (
    "Engelli sağlık kurulu raporumdaki bilgilerin, yalnızca hak sahipliğimin yetkili yönetici tarafından "
    "doğrulanması amacıyla işlenmesine açık rıza veriyorum. Karar verildiğinde rapor dosyamın, barkod ve "
    "T.C. kimlik numaramın silineceğini; onaylanırsam aynı raporun başka hesapta kullanılmaması için numaramın "
    "yalnızca gizli anahtarla üretilmiş özetinin hesabım açık kaldıkça saklanacağını biliyorum. Rızamı istediğim zaman geri alabilirim."
)


def notice_sections():
    """Aydınlatma sayfasının bölümlerini (başlık, paragraflar) döndürür."""
    config = current_app.config
    report_days = int(config.get("REPORT_RETENTION_DAYS", 30))
    transfer = [
        "Siteye giriş yapmamış kişiler ihtiyaç ilanınızda yalnızca eşyayı, kategoriyi ve ilinizi görür. Giriş yapan "
        "üyeler ilandaki açıklamayı, cihaz özelliklerini, kısaltılmış adınızı, ilçenizi ve raporunuzun onaylı olduğunu da görür.",
        "Kargoyla teslimde alıcının adı, telefonu ve adresi yalnızca kargo firmasına iletilir. Bağışçı "
        "telefon ve adresi görmez; ilandaki kısaltılmış adı ve kargo kodunu görür. Gönderiyi oluşturan yetkili yönetici bilgileri görür ve her "
        "görüntüleme kayda geçer.",
        "Sesle doldurma özelliğini kullanırsanız konuşmanız (parolanızı sesle söylerseniz o da), tarayıcınızın ses tanıma hizmeti tarafından yazıya "
        "çevrilir. Özelliği kullanmak zorunda değilsiniz; aynı bilgileri yazabilirsiniz.",
    ]
    if config.get("DEMO_SHOP_ENABLED"):
        transfer[1] = (
            "Kargoyla teslimde alıcının adı, telefonu ve adresi yalnızca kargo firmasına iletilir. Yetkili yönetici "
            "paketi kodundan bulup bilgileri açar; her görüntüleme kayda geçer ve paket teslim edilince bir daha "
            "açılamaz. Bağışçı ve ürünü satan firma telefon ve adresi görmez; bağışçı ilandaki kısaltılmış adı ve "
            "paketin aşamasını görür."
        )
    if config.get("EVREN_API_KEY"):
        transfer.append(
            "Sesle ilan hazırlarken yazdığınız metin, ad, telefon, e-posta ve adres gibi bilgiler gizlendikten "
            "sonra ilan taslağı oluşturmak için EVREN AI hizmetine gönderilir."
        )
        transfer.append(
            "Bağış ilanında \"Fotoğraftan doldur\" düğmesine basarsanız seçtiğiniz fotoğraf, konum bilgisi silinerek "
            "Türkiye'deki EVREN AI hizmetine gönderilir. Bu düğmeyi kullanmak zorunda değilsiniz."
        )
    if fast_login.mode():
        transfer.append(
            "Hızlı Giriş'i kullanırsanız telefon numaranızı Turkcell doğrular ve bize yalnızca doğrulanmış numaranızı "
            "iletir. Bu yolu kullanmak zorunda değilsiniz; parolayla da hesap açabilirsiniz."
        )
    if sms.mode():
        transfer.append(
            "Numaranız doğrulanmışsa rapor sonucu ve paket durumu gibi haberler Turkcell'in mesaj servisiyle SMS olarak "
            "da gönderilir. Mesajda eşyanın adı, sağlık bilginiz ve adresiniz yazmaz. SMS'i Bildirimler sayfasından kapatabilirsiniz."
        )
    transfer.append(
        "Bir ilanı şikâyet ederseniz adınızı ve yazdığınız açıklamayı yalnızca yönetici görür; ilan sahibine söylenmez."
    )
    transfer.append(
        "Eşleştiğiniz kişiyle siteden yazışabilirsiniz; karşı taraf kısaltılmış adınızı görür. Mesajları ikiniz "
        "okursunuz. Güvenliğiniz için mesajlar gönderilmeden önce bu sitede otomatik denetlenir: kişisel bilgi, para "
        "isteme, küfür veya tehdit içeren mesaj gönderilmez, gerekirse konuşma durdurulur. Yönetici konuşmayı yalnızca "
        "biriniz şikâyet ederse veya denetim durdurursa açabilir ve her açılış kayda geçer."
    )
    if config.get("DATA_HOSTING_NOTE"):
        transfer.append(config["DATA_HOSTING_NOTE"])

    backup_days = int(config.get("BACKUP_RETENTION_DAYS") or 0)
    backup_note = [
        f"Silinen bilgiler, yalnızca arıza durumunda kullanılan şifreli yedeklerde en fazla {backup_days} gün "
        "daha kalabilir."
    ] if backup_days else []

    return [
        ("Verilerinizi kim işliyor?", [
            f"Veri sorumlusu: {config['DATA_CONTROLLER_NAME']}. Başvuru adresi: {config['DATA_CONTROLLER_CONTACT']}.",
        ]),
        ("Hangi verileri, neden işliyoruz?", [
            "Ad, telefon ve parola: hesabınızı açmak ve korumak için. E-posta vermek isteğe bağlıdır. Hukuki sebep: üyelik ilişkisinin kurulması "
            "ve yürütülmesi (Kanun m. 5/2-c). Parolanız okunamayacak biçimde özetlenerek saklanır.",
            "İhtiyaç sahibinin telefonu ve adresi: eşyanın size ulaştırılabilmesi için. Bağışçıdan adres istemiyoruz. Hukuki sebep: m. 5/2-c.",
            "Engelli birey olduğunuz bilgisi ve sağlık kurulu raporunuz: ihtiyaç ilanı açma ve bağış talep etme "
            "hakkınızı doğrulamak için. Hukuki sebep: açık rızanız (m. 6/3-a).",
            "İlan metinleriniz ve cihaz sorularına verdiğiniz cevaplar: ihtiyacınıza uyan bağışları size önermek için otomatik karşılaştırılır; sırayı bekleme süreniz belirler. "
            "Kilonuzu ve beden ölçünüzü sormuyoruz. Raporunuzdaki bilgiler kullanılmaz ve siz \"Evet\" demeden bağış ayrılmaz. Hukuki sebep: m. 5/2-c.",
            "İşlem kayıtları: güvenlik ve denetim için. Hukuki sebep: meşru menfaat (m. 5/2-f).",
            "Kimlik kartı görüntüsü istemiyoruz.",
        ]),
        ("Bilgileriniz ne zaman siliniyor?", [
            "Barkod ve T.C. kimlik numaranız ile yüklediğiniz rapor dosyası, yönetici karar verdiğinde silinir. "
            f"Karar verilmezse en geç {report_days} gün içinde silinir. Geriye yalnızca karar, tarihi ve raporun "
            "geçerlilik süresi kalır.",
            "Başvurunuz onaylanırsa T.C. kimlik numaranızın gizli anahtarla üretilmiş özeti, aynı raporla ikinci bir "
            "hesap açılmasını önlemek için hesabınız açık kaldıkça saklanır. Özet, numaranın kendisini göstermez.",
            "İlandaki telefon ve adres, eşyayı teslim aldığınızı onayladığınızda silinir. Onaylamazsanız kargo "
            f"kodu girildikten en geç {DELIVERY_CONTACT_RETENTION_DAYS} gün sonra silinir. Hesabınıza kaydettiğiniz "
            "telefon ve adres, hesabınız açık kaldıkça durur.",
            "Sitedeki bildirimler 90 gün sonra silinir.",
            f"Mesajlar {MESSAGE_RETENTION_DAYS} gün sonra silinir; şikâyet edilen veya durdurulan konuşma, yönetici karar verene kadar durur.",
            "Engellenen mesajda kişisel bilgi varsa metni hiç saklanmaz. Diğer engellenen mesajlar yönetici karar verince, "
            f"karar gerekmezse {MESSAGE_RETENTION_DAYS} gün sonra silinir.",
            "Bir ilanı şikâyet ederseniz yazdığınız açıklama, yönetici karar verince silinir.",
            *backup_note,
        ]),
        ("Verileriniz kimlerle paylaşılıyor?", transfer),
        ("Verilerinizi nasıl topluyoruz?", [
            "Yukarıdaki veriler, sitedeki formları doldurduğunuzda elektronik ortamda toplanır.",
        ]),
        ("Haklarınız", [
            "Bilgilerinizi Hesabım sayfasından düzeltebilir, hesabınızı oradan kendiniz silebilirsiniz. Hesabınızı "
            "sildiğinizde verdiğiniz rızalar da geri alınmış olur. Yolda bir paketiniz varsa önce teslimatın bitmesi gerekir.",
            "Kanun'un 11. maddesi kapsamındaki diğer haklarınız ve rızanızı geri almak "
            f"için {config['DATA_CONTROLLER_CONTACT']} adresine yazabilirsiniz.",
        ]),
    ]


def _notice_text():
    return "\n".join(line for title, lines in notice_sections() for line in (title, *lines))


def add_consent_record(user_id, version, text):
    """Beyanı, gösterilen metnin özetiyle birlikte kaydeder (commit çağıran işleme aittir)."""
    record = ConsentRecord(
        user_id=user_id,
        consent_version=version,
        consent_text_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )
    db.session.add(record)
    return record


def add_notice_record(user_id):
    return add_consent_record(user_id, NOTICE_VERSION, _notice_text())


def is_accepted(value):
    """JSON ve form gövdelerindeki onay kutusu değerini yorumlar."""
    return value is True or str(value).strip().lower() in ("true", "1", "on", "yes")
