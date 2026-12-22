"""Ters vekil (proxy) arkasında gerçek istemci IP adresinin güvenli biçimde belirlenmesi."""
import ipaddress

# İç ağ, geri döngü ve bağlantı-yerel adresler (platform yük dengeleyicileri bu ağlardan bağlanır)
_PRIVATE_NETWORKS = (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10",
    "::1/128", "fc00::/7", "fe80::/10",
)
# Kaynak: https://www.cloudflare.com/ips/
_CLOUDFLARE_NETWORKS = (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18",
    "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17",
    "162.158.0.0/15", "104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
    "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32", "2405:8100::/32",
    "2a06:98c0::/29", "2c0f:f248::/32",
)
_KEYWORDS = {"private": _PRIVATE_NETWORKS, "cloudflare": _CLOUDFLARE_NETWORKS, "none": ()}


def parse_trusted_proxies(value):
    """Virgülle ayrılmış 'private', 'cloudflare', 'none' veya CIDR değerlerini ağ listesine çevirir."""
    networks = []
    for item in (value or "").split(","):
        item = item.strip().lower()
        if not item:
            continue
        for cidr in _KEYWORDS.get(item, (item,)):
            try:
                networks.append(ipaddress.ip_network(cidr, strict=False))
            except ValueError as exc:
                raise RuntimeError(f"TRUSTED_PROXIES geçersiz bir değer içeriyor: {item}") from exc
    return networks


def _parse_ip(value):
    try:
        ip = ipaddress.ip_address((value or "").strip())
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def resolve_client_ip(remote_addr, forwarded_for, networks):
    """
    X-Forwarded-For zincirini sağdan sola okur ve güvenilen vekil olmayan ilk adresi döndürür.
    İstemcinin kendi eklediği (soldaki) değerlere bu nedenle hiçbir zaman güvenilmez.
    """
    current = _parse_ip(remote_addr)
    if current is None:
        return remote_addr

    for part in reversed((forwarded_for or "").split(",")):
        if not any(current in network for network in networks):
            break
        previous = _parse_ip(part)
        if previous is None:
            break
        current = previous
    return str(current)


class TrustedProxyMiddleware:
    """Bağlantı güvenilen bir vekilden geliyorsa REMOTE_ADDR değerini gerçek istemci adresiyle değiştirir."""

    def __init__(self, wsgi_app, networks):
        self.wsgi_app = wsgi_app
        self.networks = networks

    def __call__(self, environ, start_response):
        environ["REMOTE_ADDR"] = resolve_client_ip(
            environ.get("REMOTE_ADDR"), environ.get("HTTP_X_FORWARDED_FOR"), self.networks
        )
        return self.wsgi_app(environ, start_response)
