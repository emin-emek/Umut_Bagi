import os
from app import create_app, ensure_schema_columns

app = create_app()
ensure_schema_columns(app)
print(">>> Veritabanı tabloları kontrol edildi/oluşturuldu.")

if __name__ == '__main__':
    print(">>> Flask sunucusu başlatılıyor...")
    debug_enabled = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(debug=debug_enabled, port=5000)
