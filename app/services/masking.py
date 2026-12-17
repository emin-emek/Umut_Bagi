import re


def mask_name(full_name: str) -> str:
    """
    Ad Soyad bilgisini KVKK uyumlu biçimde maskeler.
    Örn: 'Ahmet Yılmaz' -> 'Ahmet Y.', 'Mehmet Emin Emek' -> 'Mehmet E. E.'
    """
    if not full_name:
        return "Bilinmeyen Kullanıcı"
    parts = [p for p in full_name.strip().split() if p]
    if not parts:
        return "Bilinmeyen Kullanıcı"
    if len(parts) == 1:
        word = parts[0]
        return f"{word[0]}***" if len(word) > 1 else "*"
    first = parts[0]
    masked_rest = " ".join(f"{p[0].upper()}." for p in parts[1:])
    return f"{first} {masked_rest}"


def mask_phone(phone: str) -> str:
    """
    Telefon numarasını maskeler.
    Örn: '0537 834 67 12' -> '0537 *** ** 12'
    """
    if not phone:
        return None
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 7:
        return "***"
    return f"{digits[:4]} *** ** {digits[-2:]}"


def mask_address(address: str, city: str = None, district: str = None) -> str:
    """Açık ev adresini maskeleyerek yalnızca İl / İlçe düzeyinde genel konum döndürür."""
    if city and district:
        return f"{city} / {district}"
    if city:
        return city
    if not address:
        return None
    return "*** (Tam adres yalnızca eşleşen taraflara gösterilir)"
