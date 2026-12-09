-- Umut Bağı Veritabanı Şeması (SQLite uyumlu referans şema)

-- Users (Kullanıcılar) Tablosu
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name VARCHAR(255) NOT NULL,
    email VARCHAR(255) UNIQUE NOT NULL,
    role VARCHAR(50) NOT NULL CHECK (role IN ('disabled', 'donor', 'admin')),
    is_verified BOOLEAN DEFAULT 0 NOT NULL,
    disability_summary TEXT,
    disability_percentage INTEGER,
    disability_group VARCHAR(100),
    tc_hash VARCHAR(64) UNIQUE,
    report_expiry_date DATE,
    phone VARCHAR(20),
    address TEXT
);

-- Listings (İlanlar/İhtiyaçlar) Tablosu
CREATE TABLE IF NOT EXISTS listings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title VARCHAR(255) NOT NULL,
    description TEXT NOT NULL,
    category VARCHAR(100) NOT NULL,
    status VARCHAR(50) DEFAULT 'open' NOT NULL CHECK (status IN ('open', 'matched', 'closed')),
    approval_status VARCHAR(50) DEFAULT 'pending_verification' NOT NULL CHECK (
        approval_status IN ('pending_verification', 'approved', 'rejected', 'insufficient_document')
    ),
    rejection_reason VARCHAR(500),
    listing_type VARCHAR(50) DEFAULT 'donation' NOT NULL,
    city VARCHAR(100),
    district VARCHAR(100),
    image_url VARCHAR(255),
    claimer_name VARCHAR(150),
    claimer_phone VARCHAR(20),
    claimer_address TEXT,
    contact_phone VARCHAR(20),
    contact_address TEXT,
    created_by INTEGER NOT NULL,
    matched_donor_id INTEGER,
    FOREIGN KEY (created_by) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (matched_donor_id) REFERENCES users (id) ON DELETE SET NULL
);

-- KVKK Açık Rıza Kayıtları
CREATE TABLE IF NOT EXISTS consent_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    consent_version VARCHAR(50) NOT NULL,
    consent_text_hash VARCHAR(64) NOT NULL,
    accepted_at DATETIME NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

-- Şifreli Sağlık Raporu Başvuruları
CREATE TABLE IF NOT EXISTS health_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    listing_id INTEGER,
    consent_record_id INTEGER NOT NULL,
    storage_filename VARCHAR(128),
    file_size_bytes INTEGER NOT NULL,
    status VARCHAR(32) DEFAULT 'pending' NOT NULL CHECK (
        status IN ('pending', 'verified', 'unverified', 'insufficient_document')
    ),
    user_notice VARCHAR(500) NOT NULL,
    uploaded_at DATETIME NOT NULL,
    decided_at DATETIME,
    retention_expires_at DATETIME,
    file_deleted_at DATETIME,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (listing_id) REFERENCES listings (id) ON DELETE SET NULL,
    FOREIGN KEY (consent_record_id) REFERENCES consent_records (id) ON DELETE RESTRICT
);

-- Manuel Doğrulama Kayıtları (Devlet sistemine otomatik erişim yoktur)
CREATE TABLE IF NOT EXISTS manual_verification_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id INTEGER NOT NULL,
    admin_user_id INTEGER,
    result VARCHAR(32) NOT NULL CHECK (
        result IN ('verified', 'unverified', 'insufficient_document')
    ),
    verification_method VARCHAR(100) NOT NULL,
    reference_note VARCHAR(500),
    verified_at DATETIME NOT NULL,
    is_manual BOOLEAN DEFAULT 1 NOT NULL,
    created_at DATETIME NOT NULL,
    FOREIGN KEY (report_id) REFERENCES health_reports (id) ON DELETE CASCADE,
    FOREIGN KEY (admin_user_id) REFERENCES users (id) ON DELETE SET NULL
);

-- Denetim Kayıtları (Audit Log)
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_user_id INTEGER,
    actor_role VARCHAR(50) NOT NULL,
    action VARCHAR(64) NOT NULL,
    report_id INTEGER,
    listing_id INTEGER,
    details VARCHAR(500),
    created_at DATETIME NOT NULL,
    FOREIGN KEY (actor_user_id) REFERENCES users (id) ON DELETE SET NULL,
    FOREIGN KEY (report_id) REFERENCES health_reports (id) ON DELETE SET NULL,
    FOREIGN KEY (listing_id) REFERENCES listings (id) ON DELETE SET NULL
);
