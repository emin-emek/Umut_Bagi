"""
Build Script — Veritabanı tablolarını ve yeni sütunları güvenli biçimde oluşturur.
"""
from app import create_app, ensure_schema_columns

app = create_app()
ensure_schema_columns(app)
print(">>> [Build] Veritabanı şeması başarıyla hazırlandı.")
