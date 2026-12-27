"""
Mesajı gönderilmeden önce denetleyen kurallar. Denetim tamamen bu sunucuda yapılır, mesaj hiçbir yapay zekâ
hizmetine gönderilmez. Kurallar kelimelere bakar: her yazımı yakalayamaz, alay veya ima gibi şeyleri anlamaz.
"""
import re

from app.services.matching import _fold
from app.services.phone import normalize_mobile
from app.services.voice_assistant import normalize_spoken_phone, tr_lower

ABUSE, THREAT, INSULT, MONEY, PRIVATE = 'abuse', 'threat', 'insult', 'money', 'private'

# --- Kişisel bilgi ---
# Telefon, T.C. kimlik, IBAN ve kart numarası: araya boşluk veya işaret konsa da uzun rakam dizisi
_LONG_NUMBER = re.compile(r"(?:\d[\s().,/_\-]*){10,}")
# Tarih ve saat, numara sanılmaması için denetimden önce çıkarılır
_DATE_OR_TIME = re.compile(
    r"(?<!\d)(?:0?[1-9]|[12]\d|3[01])[./](?:0?[1-9]|1[0-2])[./]20\d\d(?!\d)|(?<!\d)(?:[01]\d|2[0-3])[:.][0-5]\d(?![\d.])"
)
_ONLY_DIGITS = re.compile(r"[\d\s().,+/_\-]+")
_NUMBER_WORD = (
    r"(?:sifir|bir|iki|uc|dort|bes|alti|yedi|sekiz|dokuz|on|yirmi|otuz|kirk|elli|altmis|yetmis|seksen|doksan|yuz)"
)
# "beşyüzotuziki" gibi bitişik yazım da sayılır
_SPOKEN_NUMBER = re.compile(rf"\b(?:{_NUMBER_WORD}[\s,.\-]*){{7,}}")
_MOBILE = re.compile(r"(?:90|0)?5\d{9}")
_DIGIT_RUN = re.compile(r"\d(?:[\s().,/_\-]*\d)*")
_UNIT = re.compile(
    r"\s*(?:cm|mm|m|km|metre\w*|kg|gr|gram\w*|kilo\w*|gun\w*|hafta\w*|ay\w*|yil\w*|yas\w*|saat\w*|dakika\w*|adet|tane|"
    r"tl|lira\w*|volt\w*|kez|kere|defa)\b"
)
_EMAIL_OR_LINK = re.compile(
    r"@|https?:|www\.|\b[\w-]+\.(?:com|net|org|tr|me|io)\b|\b(?:gmail|hotmail|outlook|icloud|yahoo)\b"
    r"|[\[(]\s*at\s*[\])]|\bnokta\s+com\b"
)
# Başka uygulamaya çağırmak; "ilanı Facebook'ta gördüm" gibi yalnızca adını anmak serbesttir
_SOCIAL = re.compile(r"\b(?:instagram|insta|whats\s?app|watsap|vatsap|telegram|facebook|messenger|snapchat|discord|tiktok)")
_CONTACT_ME = re.compile(
    r"\b(?:yaz(?:in|iniz|alim|isalim|sana|ar misin\w*|abilir\w*)?|ara(?:yin|yiniz|sana|r misin\w*)?|ekle\w*|ulas\w*|konusalim|"
    r"mesaj\s+at\w*|gecelim|hesab\w*|kullanici|adim|adresim|takip|bul(?:un|abilir\w*|ursun\w*)?)\b"
)
# "sokakta", "caddede" ve "siteye" adres değildir; "sok" yalnızca kısaltma olarak yazıldıysa sayılır.
# Tek başına "apartman" binayı anlatır ("apartman 4 katlı"); adreste "Gül Apartmanı" veya "apt" yazılır
_STREET_NAME = (
    r"(?:mah|mahalle|mahallesi\w*|mahallem\w*|sok(?=\.|\s+no\b)|sk|sokak|sokagi\w*|cad|cd|cadde|caddesi\w*|bulvar|bulvari\w*|"
    r"apt|apartmani\w*|sitesi\w*)"
)
_STREET = re.compile(rf"\b{_STREET_NAME}\b")
_DOOR = re.compile(
    rf"\b(?:no|numara\w*|daire|kat|kapi)\b[\s:.]*\d|\b(?:\d{{1,4}}|{_NUMBER_WORD})\s*(?:numara\w*|nolu|no)\b"
    r"|\b\d{1,4}\s*/\s*\d{1,4}\b"
)
_BUILDING_FEATURE = r"\s*(?:katli|basamakli|asansorlu|daireli|bloklu|seritli)\b"
_STREET_AND_NUMBER = re.compile(
    rf"\b{_STREET_NAME}\b[\s.,]*\d{{1,4}}\b(?!{_UNIT.pattern})(?!{_BUILDING_FEATURE})"
)

# --- Para isteme --- ("para göndermeyin", "para istemiyorum" gibi olumsuz cümleler serbesttir)
_MONEY = re.compile(
    r"\b(?:iban\w*|papara\w*|ininal\w*|kapora\w*|eft)\b"
    r"|\bhavale\w*\s+(?:yap|et|gonder|at)\w*"  # "havale geçirdi" bir sağlık bilgisidir
    r"|\bpara(?!siz)\w*\s+(?:gonder(?!me|di)|yolla(?!ma|di)|yatir(?!ma|di)|iste(?!mi|me)|isti(?!yor mu))\w*"
    r"|\b(?:ucret|masraf)(?!siz)\w*\s+(?:gonder(?!me|di)|yolla(?!ma|di)|yatir(?!ma|di)|iste(?!mi|me)|isti(?!yor mu))\w*"
    r"|\b(?:para|ucret|masraf)(?!siz)\w*\s+(?:sen|siz)\s+ode(?!me|di)\w*"
    # "bana 500 lira atar mısın"; "500 liraya almıştım" ve "150 TL tuttu" serbesttir
    rf"|(?:\b\d[\d.,]*|\b(?:{_NUMBER_WORD}|bin)(?:\s*(?:{_NUMBER_WORD}|bin))*)\s*(?:lira|lirayi|tl|₺)"
    r"(?:\s+(?:bana|hesabima|hesaba|kargo|icin|para|hemen|once|daha)){0,3}\s+"
    r"(?:at(?:in|iniz|ar mi\w*|arsan\w*|abilir\w*|sana|saniz)?|ver(?:in|iniz|ir mi\w*|irsen\w*|ebilir\w*|sene|seniz)?|"
    r"(?:gonder(?!me|di)|yolla(?!ma|di)|yatir(?!ma|di)|iste(?!mi|me)|isti(?!yor mu))\w*)\b"
)

# --- Küfür ve hakaret ---
# Harfler sadeleştirilmeden aranır: "sık sık", "götürmek", "amca", "vidaları sıktım" gibi olağan sözler takılmamalı
_ABUSE = re.compile(
    r"\b(?:amk|amq|aq|amına|amını|amina\s+ko\w*|amcık\w*|amcığ\w*|"
    r"siktir(?:in|iniz|git|ol)?|sıktır\s*(?:g[iı]t|ol)|siktiğ\w*|sikik\w*|siker(?:im|ler|iz)|sikey\w*|sikeceğ\w*|sikecem|"
    r"orospu\w*|orospunun|oruspu\w*|oç|p[iı]ç|piçi|piçin|piçler|piçsin|yarrak\w*|yarağ\w*|"
    r"göt|götü|götün|götüne|götünü|götveren\w*|götlek\w*|pezeven[kg]\w*|kahpe\w*|ibne\w*|gavat\w*|kaltak\w*|"
    r"sürtük\w*|şerefsiz\w*|serefsiz\w*|haysiyetsiz\w*|"
    r"seks(?:i|ten|e|üel\w*)?|porno\w*|çıplak\s+(?:foto|resim|resm|görüntü|video)\w*)\b"
)
_INSULT = re.compile(
    r"\b(?:salak(?!ça)\w*|aptal(?!ca)\w*|geri\s*zekal[ıi]\w*|gerzek\w*|dangalak\w*|embesil\w*|ahmak(?!ça)\w*|beyinsiz\w*|terbiyesiz\w*)\b"
)
_THREAT = re.compile(
    r"\b(?:(?<!kendimi )oldur(?:urum|ecegim|uruz|ecegiz)|gebert\w*|dov(?:erim|ecegim)|"
    r"seni\s+(?:bulurum|bulacagim|mahved\w*|yakarim|yakacagim)|"
    r"evini(?:zi)?\s+(?:biliyorum|bulurum|bulacagim|basar\w*)|canini\s+yak\w*|pisman\s+ed(?:erim|ecegim))\b"
)
_LOOKALIKE = str.maketrans("013457$", "oieasts")


def _plain(text):
    """Gizlenmiş yazımı açar: 'a.m.k', 's i k t i r', 'şerefsiiiz' ve '0rospu' olağan yazıma çevrilir."""
    text = tr_lower(text)
    text = re.sub(r"\b\w*[^\W\d_]\w*\b", lambda m: m.group().translate(_LOOKALIKE), text)
    text = re.sub(
        r"(?<!\w)(?:[^\W\d_][\s.,*_\-]+){2,}[^\W\d_](?!\w)", lambda m: re.sub(r"[\W_]+", "", m.group()), text
    )
    return re.sub(r"([^\W\d_])\1{2,}", r"\1", text)


def _digit_runs(text):
    """Metindeki rakam öbekleri; tarih, saat ve "45 cm" gibi ölçüler sayılmaz."""
    folded = _fold(_DATE_OR_TIME.sub(" ; ", text))
    return [re.sub(r"\D", "", m.group()) for m in _DIGIT_RUN.finditer(folded) if not _UNIT.match(folded, m.end())]


def _phone_in_pieces(text, earlier):
    """Araya söz konarak veya ayrı mesajlarla yazılan cep numarası ("Numaram 0532", "sonu 123 45 67")."""
    current = _digit_runs(text)
    runs = [run for previous in reversed(earlier) for run in _digit_runs(previous)] + current
    for start, first in enumerate(runs):
        if len(first) < 3 and not first.startswith("0"):
            continue
        joined = ""
        for end in range(start, len(runs)):
            joined += runs[end]
            if len(joined) > 12:
                break
            if end >= len(runs) - len(current) and _MOBILE.fullmatch(joined):
                return True
    return False


def has_private_info(text, earlier=()):
    """
    Telefon, kimlik, kart, e-posta, sosyal medya hesabı, bağlantı veya açık adres var mı? `earlier`, kişinin az önceki
    mesajlarıdır (en yenisi önce); numarayı parça parça göndermek de yakalanır.
    """
    text = _DATE_OR_TIME.sub(" ; ", text)
    folded = _fold(text)
    # "O532 l23" gibi harfle gizlenen rakamlar
    folded = re.sub(r"\b(?=\w*\d)[\dol]+\b", lambda m: m.group().replace("o", "0").replace("l", "1"), folded)
    digits = re.sub(r"\D", "", text)
    if digits and _ONLY_DIGITS.fullmatch(text.strip()):
        for previous in earlier:
            if not _ONLY_DIGITS.fullmatch(previous.strip()):
                break
            digits += re.sub(r"\D", "", previous)
    return bool(
        (len(digits) >= 10 and _ONLY_DIGITS.fullmatch(text.strip()))
        or _LONG_NUMBER.search(folded)
        or _SPOKEN_NUMBER.search(folded)
        or _EMAIL_OR_LINK.search(folded)
        or (_SOCIAL.search(folded) and _CONTACT_ME.search(folded))
        or _STREET_AND_NUMBER.search(folded)
        or (_STREET.search(folded) and _DOOR.search(folded))
        or _phone_in_pieces(text, earlier)
        or normalize_mobile(normalize_spoken_phone(text) or "")
    )


def check(text, earlier=()):
    """Mesajın engellenme nedenini, sorun yoksa None döndürür. En ağır neden önce gelir."""
    plain, folded = _plain(text), _fold(_plain(text))
    if _THREAT.search(folded):
        return THREAT
    if _ABUSE.search(plain):
        return ABUSE
    if has_private_info(text, earlier):
        return PRIVATE
    if _MONEY.search(folded):
        return MONEY
    return INSULT if _INSULT.search(plain) else None
