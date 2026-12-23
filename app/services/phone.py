import re


def normalize_mobile(value):
    """Türkiye cep telefonunu '05xx xxx xx xx' biçimine çevirir; geçerli değilse None döndürür."""
    text = value if isinstance(value, str) else ""
    if not re.fullmatch(r"[\d\s()+./-]+", text.strip()):
        return None
    match = re.fullmatch(r"(?:0090|90|0)?(5[0-9]{9})", re.sub(r"\D", "", text))
    if not match:
        return None
    digits = "0" + match.group(1)
    return f"{digits[:4]} {digits[4:7]} {digits[7:9]} {digits[9:]}"
