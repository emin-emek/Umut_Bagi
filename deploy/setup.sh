#!/bin/bash
# İlk kurulumda bir kez çalışır: parolaları ve anahtarları üretip .env dosyasını yazar.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."

if [ -e .env ] || [ -e yedek-anahtari.txt ]; then
    echo ".env veya yedek-anahtari.txt zaten var. Üzerine yazmak verilere erişimi kaybettirir; durduruldu." >&2
    exit 1
fi

read -rp "Veri sorumlusunun unvanı (aydınlatma metninde görünür): " controller
read -rp "KVKK başvuru e-postası: " contact
for value in "$controller" "$contact"; do
    if [ -z "$value" ] || [[ "$value" == *[\'\\]* ]]; then
        echo "Boş bırakmayın; kesme işareti ve ters bölü kullanmayın." >&2
        exit 1
    fi
done

docker build -q -t umut-bagi-backup deploy/backup > /dev/null
backup_key="$(docker run --rm umut-bagi-backup age-keygen 2> /dev/null)"
public_key="$(sed -n 's/^# public key: //p' <<< "$backup_key")"
[ -n "$public_key" ] || { echo "Yedek anahtarı üretilemedi." >&2; exit 1; }

mkdir -p backups
printf '%s\n' "$backup_key" > yedek-anahtari.txt
cat > .env <<ENV
# deploy/setup.sh tarafından üretildi. Kimseyle paylaşmayın, git'e eklemeyin.
DB_ADMIN_PASSWORD=$(openssl rand -hex 24)
APP_DB_PASSWORD=$(openssl rand -hex 24)
BACKUP_DB_PASSWORD=$(openssl rand -hex 24)
SECRET_KEY=$(openssl rand -hex 32)
# Bu anahtar kaybolursa raporlar ve yönetici doğrulama kayıtları açılamaz; değiştirmeyin
REPORT_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')
REPORT_RETENTION_DAYS=30
BACKUP_PUBLIC_KEY=$public_key
BACKUP_RETENTION_DAYS=14
BACKUP_HOUR=3
DATA_CONTROLLER_NAME='$controller'
DATA_CONTROLLER_CONTACT='$contact'
EVREN_API_KEY=
ENV

echo
echo "Hazır. Şimdi .env ve yedek-anahtari.txt dosyalarını parola yöneticinize kaydedin,"
echo "ardından yedek-anahtari.txt dosyasını bu sunucudan silin."
