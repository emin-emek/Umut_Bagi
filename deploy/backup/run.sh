#!/bin/bash
# Açılışta ve her gün BACKUP_HOUR saatinde yedek alır; başarısız olursa 15 dakikada bir yeniden dener.
set -uo pipefail
trap 'exit 0' TERM INT

while true; do
    until backup.sh; do
        echo "YEDEK ALINAMADI, 15 dakika sonra yeniden denenecek." >&2
        sleep 900 & wait $!
    done
    next="$(date -d "today ${BACKUP_HOUR:-3}:00" +%s)"
    now="$(date +%s)"
    [ "$next" -gt "$now" ] || next="$(date -d "tomorrow ${BACKUP_HOUR:-3}:00" +%s)"
    sleep "$((next - now))" & wait $!
done
