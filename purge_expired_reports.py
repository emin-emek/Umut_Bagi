"""
Saklama süresi dolan şifreli sağlık kurulu raporlarını temizleyen
bağımsız zamanlanmış görev (cron) betiği.
Uygulama worker süreçlerinden bağımsız çalıştırılmalıdır.
"""
import sys

from app import create_app
from app.services.report_service import purge_expired_reports


def main(config_override=None):
    try:
        app = create_app(config_override)
        with app.app_context():
            purged_ids = purge_expired_reports()
            print(f">>> [Cron] {len(purged_ids)} adet süresi dolmuş rapor temizlendi: {purged_ids}")
        return 0
    except Exception as exc:
        print(f">>> [Cron] Rapor temizleme sırasında hata oluştu: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
