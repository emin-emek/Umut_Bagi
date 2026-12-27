# Mesajlaşma

Eşleşen bağışçı ile ihtiyaç sahibi **Mesajlar** sayfasından yazışır.

## Kurallar

- Yalnızca o ilanda eşleşen iki kişi yazabilir. Eşleşme bozulunca konuşma ikisine de kapanır; teslimattan sonra yalnızca okunur.
- Taraflar birbirinin adını kısaltılmış görür ("Ayşe Ö."). Telefon ve adres hiç gönderilmez.
- Her mesaj gönderilmeden önce denetlenir (aşağıda).
- Kişi konuşmayı istediği an kapatabilir. Kapatılan konuşmayı yalnızca kapatan açar; karşı şikâyet veya yönetici kararı onun yerine açmaz.
- Şikâyet edilen konuşma inceleme bitene kadar durur. Yönetici "kapalı kalsın" derse iki taraf da açamaz ve yeniden şikâyet edemez.
- Yönetici yalnızca şikâyet edilen veya denetimin durdurduğu konuşmayı, karar verene kadar açabilir. Her açılış denetim kaydına yazılır.
- Mesajlar 30 gün sonra silinir. Okunmamış mesajı olan kişiye yeniden bildirim gitmez. SMS'te mesajın içeriği yazmaz.

## Mesaj denetimi

Kurallar `app/services/message_filter.py` içindedir. Denetim bu sunucuda yapılır, mesaj yapay zekâ servisine gönderilmez. Engellenen mesaj karşı tarafa hiç gitmez.

| Ne yazıldı? | Ne olur? |
| :--- | :--- |
| Tehdit, küfür, cinsel içerik | Konuşma hemen durur, yönetici inceler |
| T.C. kimlik no, telefon, kart, IBAN, e-posta, sosyal medya hesabı, bağlantı, açık adres | Kişi uyarılır, üçüncüde konuşma durur |
| Para isteme, hakaret | Kişi uyarılır, üçüncüde konuşma durur |

- Kişisel bilgi içeren mesajın metni saklanmaz, yönetici de göremez. Diğer engellenen mesajlar karar verilince silinir.
- Kelimelere bakan bir denetimdir: her yazımı, alayı veya imayı yakalayamaz, seyrek de olsa iyi niyetli bir sözü engelleyebilir. Bu yüzden son kararı yönetici verir, şikâyet düğmesi de durur.
- Numara parça parça yazılırsa ilk parçalar gider, numarayı tamamlayan parça engellenir. Araya söz veya başka mesaj girse de yakalanır.

## Neden BiP kullanılmadı?

- BiP'in [geliştirici API'si](https://github.com/Turkcell/BiP.AI) bir **kurumun** takipçileriyle yazışması içindir. İki kullanıcıyı numaralarını gizleyerek konuşturan bir özelliği belgelerde bulunamadı.
- Kullanıcı adı ve parolayı Turkcell verir. Belge ve örnekler eskidir, güncel başvuru yolu doğrulanamadı.
- Kişileri doğrudan BiP'te buluşturmak telefon numaralarını birbirine gösterir; bu, "adres gizlidir" kararına aykırıdır.

Turkcell ile anlaşılırsa BiP, SMS gibi **haber verme** kanalı olarak eklenebilir ("Yeni bir mesajınız var"). Konuşma yine sitede kalır.
