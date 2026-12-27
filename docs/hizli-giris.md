# Turkcell Hızlı Giriş

Kişi hesabına parola yerine telefon numarasını Turkcell'e doğrulatarak girer. Böylece numaranın gerçekten kendisine ait olduğu bilinir ve parola unutma sorunu kalmaz.

## Bugünkü durum

- **Hazır olan:** OpenID Connect istemcisi, giriş ve kayıt akışı, aynı akışı gösteren deneme ekranı.
- **Eksik olan:** Turkcell'den alınacak kimlik bilgileri. Gerçek servisle hiç denenmedi; aşağıdaki "Kontrol edilecekler" bağlanmadan önce resmî belgeyle karşılaştırılmalıdır.
- Kodu yazarken resmî belge sitesi (`hizligiris.turkcell.com.tr`) yanıt vermiyordu. Adresler ve alan adları arama sonuçlarındaki belge özetlerinden ve [açık kaynak bir istemciden](https://github.com/inarli/turkcell-fastlogin) alındı.

## Akış

1. Kişi "Hızlı Giriş ile devam et"e basar, Turkcell'in sayfasına yönlenir.
2. Numarasını orada onaylar ve `/hizli-giris/donus` adresine döner.
3. Site, dönen kodu sunucudan sunucuya doğrulanmış telefon numarasına çevirir. Yalnızca `openid phone` istenir; ad veya e-posta alınmaz.
4. Numaranın hesabı varsa giriş yapılır. Yoksa kişi rolünü, adını ve gereken onayları vererek parolasız hesap açar.

Güvenlik kuralları:

- İstek, başladığı tarayıcıya bağlıdır (`state`), bir kez kullanılır ve 10 dakika geçerlidir. Kimlik belirtecinde `nonce`, `aud` ve `exp` denetlenir.
- Numara, elle yazılıp hiç doğrulanmamış bir hesaptaysa hesap açılmaz; önce hesabın parolası sorulur. Numara kayıtta yanlış yazılmış olabilir ve hesapta ad, adres, engel bilgisi bulunur. Parolayı bilmeyen kişi hesaptan hiçbir bilgi görmez; numarasını o hesaptan kaldırıp kendi hesabını açabilir. Hesabın sahibine sitede haber verilir.
- Yönetici hesapları bu yolla açılamaz; parola ve doğrulama kodu gerekir.

## Gerçek servisi açma

| Değişken | Açıklama |
| :--- | :--- |
| `HIZLI_GIRIS_CLIENT_ID`, `HIZLI_GIRIS_CLIENT_SECRET` | Turkcell'in verdiği kimlik bilgileri |
| `HIZLI_GIRIS_USERINFO_URL` | Kullanıcı bilgisi uç noktası. Güncel adres doğrulanamadığı için varsayılanı yoktur |
| `HIZLI_GIRIS_REDIRECT_URI` | `https://SITE/hizli-giris/donus`; Turkcell'e bildirilenle birebir aynı olmalıdır |
| `HIZLI_GIRIS_AUTHORIZE_URL`, `HIZLI_GIRIS_TOKEN_URL` | Gerekirse değiştirilir |

İlk dördü birlikte tanımlanınca deneme ekranı kapanır ve gerçek servis kullanılır. Biri eksikse uygulama açılmaz.

Kontrol edilecekler: uç nokta adresleri, `phone_number` biçimi, belirtecin imzalama yöntemi, diğer operatör abonelerinin kullanıp kullanamadığı, düğmede kullanılacak ad ve görsel kuralları.

## Deneme ekranı

`HIZLI_GIRIS_DEMO_ENABLED=true` ve `ENABLE_DEMO_LOGIN=true` iken, yalnızca yerel ortamda açılır. Turkcell'e bağlanmaz ve Turkcell'in sayfası olmadığını yazar. Numara yazdırmaz, sabit iki örnek numara sunar; yazdırsaydı herkes başkasının numarasıyla onun hesabına girebilirdi. `FLASK_ENV=production` iken hiçbir durumda açılmaz.
