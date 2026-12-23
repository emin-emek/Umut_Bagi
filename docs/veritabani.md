# Veritabanı kurulumu ve yedekleme

Türkiye'deki tek bir Linux sunucusu içindir. Sunucuda Docker, `docker compose` ve `openssl` gerekir.

## İlk kurulum

```bash
./deploy/setup.sh                                 # parolaları ve anahtarları üretir (bir kez)
docker compose up -d --build                      # veritabanı, uygulama ve yedekleme
docker compose ps                                 # hepsi çalışıyor olmalı
docker compose exec app flask create-admin        # ilk yönetici
```

`setup.sh` bitince `.env` ve `yedek-anahtari.txt` dosyalarını parola yöneticinize kaydedin, sonra
`yedek-anahtari.txt` dosyasını sunucudan silin. Yedek anahtarı kaybolursa hiçbir yedek açılamaz.

`seed.py` ve `seed.sql` örnek hesap oluşturur; canlı veritabanında çalıştırmayın.

Uygulama yalnızca sunucunun içinden, `127.0.0.1:8080` adresinden açılır. Oturum çerezi HTTPS istediği için önüne
bir HTTPS vekili gerekir. Sunucuya kurulu Caddy ile `/etc/caddy/Caddyfile`:

```
alanadiniz.org {
    reverse_proxy 127.0.0.1:8080
}
```

## Hesaplar

| Hesap | Kullanan | Yetki |
| :--- | :--- | :--- |
| `postgres` | Yalnızca kurulum ve bakım | Tam yetki |
| `umut_app` | Uygulama | Yalnızca `umut_bagi` veritabanı |
| `umut_backup` | Yedekleme | Salt okunur |

Veritabanının portu dışarıya açılmaz. Elle bakmak için: `docker compose exec db psql -U postgres umut_bagi`

## Yedekler

- Açılışta ve her gece 03.00'te `backups/` klasörüne şifreli yedek alınır, 14 gün sonra silinir.
- Yedekte veritabanı ve ilan görselleri vardır. Karar bekleyen rapor dosyaları kısa ömürlü ve hassas olduğu için
  yedeklenmez; sunucu kaybolursa bu kişilerin raporu yeniden yüklemesi gerekir.
- `backups/` aynı sunucudadır. Sunucu kaybına karşı klasörü Türkiye'deki ikinci bir yere düzenli kopyalayın.
  Aydınlatma metni 14 gün sınırı verdiği için o kopyaları da 14 günde silin.
- Durum: `docker compose ps` çıktısında `backup` için `healthy` yazmalı. Hemen yedek almak için:
  `docker compose exec backup backup.sh`

## Geri yükleme

`yedek-anahtari.txt` dosyasını geçici olarak depo klasörüne koyun, iş bitince yeniden silin:

```bash
docker compose stop app
docker compose run --rm restore                       # eldeki yedekleri listeler
docker compose run --rm restore 2026-12-22_030000     # mevcut veritabanının yerine geçer
docker compose start app
```

Yedekten sonra silinen hesaplar geri gelir; silme taleplerini yeniden uygulayın. Kullanıcılar yeniden giriş yapar.

Yedeğin gerçekten çalıştığını ayda bir, ayrı bir makinede geri yükleyerek deneyin.
