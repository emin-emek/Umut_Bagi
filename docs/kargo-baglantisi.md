# Kargo firması bağlantısı

Site, paketin yola çıktığını ve teslim edildiğini kargo firmasından öğrenir. Firma her paketi `UB-...` koduyla (müşteri referans numarası) tanır; kod alıcının adını veya adresini içermez.

## Bugünkü durum

- **Hazır olan:** Firmanın bildirim göndereceği imzalı uç nokta, panelin ve kullanıcı ekranlarının kendiliğinden güncellenmesi, deneme kargo şubesi (`/deneme-kargo`).
- **Anlaşma gerektiren:** Gerçek bir firmaya bağlı değildir. Alıcı bilgilerinin firmaya otomatik iletilmesi yazılmamıştır, çünkü her firmanın servisi farklıdır. O zamana kadar bilgileri yönetici "Elle düzelt" altından açıp iletir.
- Firma aşağıdaki biçimde bildirim gönderemiyorsa araya firmanın servisini sorgulayan küçük bir uyarlayıcı yazılır; o da `apply_carrier_event` işlevini çağırır (`app/services/shipping.py`).

## Bildirim biçimi

`POST /api/kargo/olay`

```json
{"code": "UB-7K4M9P2X", "event": "picked_up"}
```

`event`: `picked_up` (paket şubeye verildi) veya `delivered` (alıcıya teslim edildi).

| Başlık | Değer |
| :--- | :--- |
| `X-Kargo-Zaman` | Unix zamanı (saniye). 5 dakikadan eski veya ileri olan reddedilir. |
| `X-Kargo-Imza` | `HMAC-SHA256(CARGO_WEBHOOK_SECRET, zaman + "." + gövde)`, onaltılık |

| Yanıt | Anlamı |
| :--- | :--- |
| `200` | İşlendi (`done`) veya daha önce işlenmişti (`unchanged`). Aynı bildirimi yeniden göndermek zararsızdır. |
| `401` | İmza veya zaman geçersiz. |
| `404` | Kod yok veya bağlantı kapalı. |
| `409` | Paket uygun durumda değil (ödenmemiş veya eşleşmesi bozulmuş). |

```python
import hashlib, hmac, json, time, urllib.request

body = json.dumps({"code": "UB-7K4M9P2X", "event": "picked_up"}).encode()
stamp = str(int(time.time()))
signature = hmac.new(SECRET.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
urllib.request.urlopen(urllib.request.Request("https://SITE/api/kargo/olay", body, {
    "Content-Type": "application/json", "X-Kargo-Zaman": stamp, "X-Kargo-Imza": signature}))
```

## Deneme kargo şubesi

`DEMO_SHOP_ENABLED=true` iken `/deneme-kargo` sayfası, kodu girilen paket için aynı bildirimleri elle gönderir. Sayfayı yönetici açabilir. Parolasız demo girişi açık olan yerel denemede herkes açabilir; canlı ortamda kod bağışçıda da olduğu için bağışçıya kapalıdır.
