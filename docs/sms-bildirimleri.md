# Bildirimler ve SMS

Önemli her olay kişinin **Bildirimler** sayfasında görünür. Numarası doğrulanmış ve SMS'i kapatmamış kişiye aynı haber Turkcell Mesaj Üssü üzerinden SMS olarak da gider.

## Bugünkü durum

- **Hazır olan:** Bildirimler, SMS metinleri, Mesaj Üssü istemcisi, gönderim kuyruğu, deneme görünümü.
- **Eksik olan:** Mesaj Üssü hesabı ve gönderici başlığı. Gerçek servisle hiç denenmedi.
- Resmî API belgesinin adresi (`mesajussu.turkcell.com.tr/samples/MesajUssu-API-Dokumani-v2.2.pdf`) artık belgeyi açmıyor. Adresler ve alanlar, birbirinden bağımsız ve birbiriyle uyuşan iki açık kaynak örnekten alındı: [PHP](https://github.com/kdrulgr/turkcell-mesajussu-php-sms-api), [C#](https://github.com/Cengmesutkaya/Csharp-Turcell-Gsm-Api). İkisi de 2021 tarihlidir.

## Kurallar

- SMS'te eşyanın adı, sağlık veya engel bilgisi, adres, kargo kodu ve kişi adı yazmaz. Ayrıntı sitededir.
- Doğrulanmamış numaraya SMS gitmez; numara başkasının olabilir.
- Mesajlar 09.00-21.00 arasında gönderilir. Gece oluşanlar sabahı bekler, bir günden eskiyen gönderilmez.
- Bir mesaj en çok bir kez gönderilir. Gönderim sırasında bağlantı koparsa tekrarlanmaz, çünkü mesaj ulaşmış olabilir.
- Bildirimler 90 gün sonra silinir.

## Gerçek servisi açma

| Değişken | Açıklama |
| :--- | :--- |
| `MESAJ_USSU_USERNAME`, `MESAJ_USSU_PASSWORD` | API izni olan Mesaj Üssü hesabı |
| `MESAJ_USSU_SENDER` | Onaylı gönderici başlığı |
| `MESAJ_USSU_URL` | Gerekirse değiştirilir |

İlk üçü birlikte tanımlanınca SMS gönderilir; biri eksikse uygulama açılmaz. Docker kapsayıcısı kuyruğu kendisi çalıştırır. Docker dışında: `flask send-sms --watch`.

Bağlamadan önce kontrol edilecekler: uç nokta adresleri, başarı kodu (`responseCode`), IP kaydı gerekip gerekmediği, tek mesajın toplu gönderim uç noktasından gidip gitmediği, mesajın ticari olmadığını bildiren alan (`etkFlag`) ve bu mesajların bilgilendirme sayıldığının hukukçuyla teyidi.

## Deneme

`SMS_DEMO_ENABLED=true` iken hiçbir yere istek gitmez. Gidecek metin, "SMS (deneme)" olarak kişinin kendi bildirim sayfasında gösterilir. Gerçek kullanıcı alınmadan önce `false` yapılmalı veya gerçek servis bağlanmalıdır.
