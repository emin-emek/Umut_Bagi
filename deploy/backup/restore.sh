#!/bin/bash
# Kullanım: docker compose run --rm restore 2026-12-22_030000
# DİKKAT: Mevcut veritabanının yerine yedektekini koyar.
set -euo pipefail
umask 077

stamp="${1:-}"
if [ -z "$stamp" ] || [ ! -f "/backups/$stamp.dump.age" ] || [ ! -f "/backups/$stamp.images.tar.age" ]; then
    echo "Geçerli bir yedek adı verin. Eldeki yedekler:" >&2
    find /backups -maxdepth 1 -name '*.dump.age' -printf '%f\n' | sed 's/\.dump\.age$//' | sort >&2
    exit 1
fi

# Çözülmüş kopya yalnızca bu geçici kapsayıcının içindedir; "run --rm" bitince onunla birlikte yok olur
work="$(mktemp -d)"
# Önce iki dosya da tamamen çözülüp denetlenir; bozuk yedek veritabanına dokunmadan durur
age -d -i /key.txt "/backups/$stamp.dump.age" > "$work/db.dump"
age -d -i /key.txt "/backups/$stamp.images.tar.age" > "$work/images.tar"
pg_restore --list "$work/db.dump" > /dev/null
tar -tf "$work/images.tar" > /dev/null

# Tek işlem: hata olursa eski veritabanı olduğu gibi kalır
pg_restore --clean --if-exists --no-owner --no-privileges --single-transaction --exit-on-error \
    --dbname "$PGDATABASE" "$work/db.dump"
# Yedekten sonra kapatılmış oturumlar geri gelmesin
psql -v ON_ERROR_STOP=1 -qc "DELETE FROM user_sessions"
# Var olan görseller silinmez, yedektekiler eklenir
tar -C /images --no-same-owner -xf "$work/images.tar"
echo "Geri yüklendi: $stamp"
echo "Bu yedekten SONRA silinen hesaplar geri geldi; silme taleplerini yeniden uygulayın."
