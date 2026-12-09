"""
Saklama süresi dolan şifreli sağlık kurulu raporlarını temizleyen
bağımsız zamanlanmış görev (cron) betiği.
Uygulama worker süreçlerinden bağımsız çalıştırılmalıdır.
"""
from app import create_app
from app.services.report_service import purge_expired_reports


def main():
    app = create_app()
    with app.app_context():
        purged_ids = purge_expired_reports()
        print(f">>> [Cron] {len(purged_ids)} adet süresi dolmuş rapor temizlendi: {purged_ids}")


if __name__ == "__main__":
    main()
