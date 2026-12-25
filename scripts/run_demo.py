"""
Adresi gizli gönderi denemesini örnek verilerle açar: http://localhost:5001/auth/view

Asıl veritabanına dokunmaz; her açılışta instance/deneme.db dosyasını sıfırdan oluşturur.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO_DB = ROOT / "instance" / "deneme.db"
sys.path.insert(0, str(ROOT))
os.environ.update(
    FLASK_ENV="development",
    DATABASE_URL=f"sqlite:///{DEMO_DB.as_posix()}",
    DEMO_SHOP_ENABLED="true",
    PAYCELL_TEST_ENABLED="true",
    ENABLE_DEMO_LOGIN="true",
    ADMIN_2FA_REQUIRED="false",
    SESSION_COOKIE_SECURE="false",
)

from app import create_app, db, ensure_schema_columns  # noqa: E402
from app.models import Listing, User  # noqa: E402
from app.models.report import utc_now  # noqa: E402


def build_demo():
    DEMO_DB.parent.mkdir(exist_ok=True)
    DEMO_DB.unlink(missing_ok=True)
    app = create_app()
    ensure_schema_columns(app)
    with app.app_context():
        # Demo giriş düğmeleri bu e-postaları kullanır (app/routes/auth.py)
        recipient = User(
            name="Ayşe Örnek", email="demo_disabled@umutbagi.local", role="disabled", is_verified=True,
            phone="0555 123 45 67", phone_verified_at=utc_now(), address="Dayanışma Mah. Umut Sok. No:1, Muratpaşa / Antalya",
        )
        db.session.add_all([
            recipient,
            User(name="Mehmet Örnek", email="demo_donor@umutbagi.local", role="donor", phone="0555 765 43 21",
                 phone_verified_at=utc_now()),
        ])
        db.session.flush()
        for title, description, device, specs in (
            ("Tekerlekli sandalye", "Dışarı çıkabilmek için bir tekerlekli sandalyeye ihtiyacım var.", "wheelchair",
             {"power": "manuel", "size": "yetiskin", "width": 45, "capacity": 80, "folding": "evet"}),
            ("Beyaz baston", "Eski bastonum kırıldı.", "white_cane", {"folding": "evet"}),
        ):
            db.session.add(Listing(
                title=title, description=description, category="Medikal", listing_type="need",
                approval_status="approved", city="Antalya", district="Muratpaşa",
                contact_phone=recipient.phone, contact_address=recipient.address, created_by=recipient.id,
                device=device, specs=json.dumps(specs),
            ))
        db.session.commit()
    return app


if __name__ == "__main__":
    build_demo().run(port=5001)
