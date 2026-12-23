#!/bin/bash
# Veritabanını ve ilan görsellerini şifreleyerek yedekler; şifresiz kopya diske hiç yazılmaz.
# Sunucuda yalnızca açık anahtar vardır: sunucuyu ele geçiren biri eski yedekleri okuyamaz.
set -euo pipefail
umask 077

keep="${BACKUP_RETENTION_DAYS:-14}"
[[ "$keep" =~ ^[1-9][0-9]*$ ]] || { echo "BACKUP_RETENTION_DAYS pozitif bir sayı olmalı." >&2; exit 1; }
stamp="$(date +%Y-%m-%d_%H%M%S)"

# Yarım kalan yedek hep aynı geçici dosyada durur ve sonraki denemede üzerine yazılır
tar -C /images -cf - . | age -r "$BACKUP_PUBLIC_KEY" > /backups/.images.part
pg_dump --format=custom --no-owner --no-privileges | age -r "$BACKUP_PUBLIC_KEY" > /backups/.dump.part
mv /backups/.images.part "/backups/$stamp.images.tar.age"
mv /backups/.dump.part "/backups/$stamp.dump.age"

# Bir saatlik pay, günlük yedeğin süresi dolduğu gün silinmesini sağlar (yoksa bir gün fazla kalır).
# Eski yedekler ancak yenisi başarıyla alındıktan sonra, yalnızca bu betiğin adlandırma kalıbıyla silinir
find /backups -maxdepth 1 -type f -name '20??-??-??_??????.*.age' -mmin "+$((keep * 1440 - 60))" -delete
echo "Yedek alındı: $stamp"
