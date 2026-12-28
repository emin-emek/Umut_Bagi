-- Umut Bağı Veritabanı Şeması (SQLite uyumlu referans şema)

-- Users (Kullanıcılar) Tablosu
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name VARCHAR(255) NOT NULL,
    login_phone VARCHAR(20) UNIQUE,
    phone_verified_at DATETIME,
    sms_enabled BOOLEAN DEFAULT 1 NOT NULL,
    email VARCHAR(255) UNIQUE,
    password_hash VARCHAR(255),
    role VARCHAR(50) NOT NULL CHECK (role IN ('disabled', 'donor', 'admin')),
    is_verified BOOLEAN DEFAULT 0 NOT NULL,
    disability_summary TEXT,
    disability_percentage INTEGER,
    disability_group VARCHAR(100),
    tc_hash VARCHAR(64) UNIQUE,
    report_expiry_date DATE,
    phone VARCHAR(20),
    address TEXT,
    totp_secret_encrypted TEXT,
    totp_confirmed_at DATETIME,
    totp_last_step INTEGER,
    identity_document_status VARCHAR(32) DEFAULT 'not_submitted' NOT NULL,
    disability_report_status VARCHAR(32) DEFAULT 'not_submitted' NOT NULL,
    document_classification_status VARCHAR(32) DEFAULT 'pending' NOT NULL,
    document_consistency_status VARCHAR(32) DEFAULT 'pending' NOT NULL,
    verification_submitted_at DATETIME,
    verification_reviewed_at DATETIME,
    verification_reviewer_id INTEGER,
    donation_eligibility_status VARCHAR(32) DEFAULT 'not_eligible' NOT NULL,
    FOREIGN KEY (verification_reviewer_id) REFERENCES users (id) ON DELETE SET NULL
);

-- Sitede gösterilen ve istenirse SMS olarak gönderilen bildirimler
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    kind VARCHAR(32) NOT NULL,
    text VARCHAR(500) NOT NULL,
    listing_id INTEGER,
    sms_status VARCHAR(10) DEFAULT 'none' NOT NULL
        CHECK (sms_status IN ('none', 'preview', 'pending', 'sending', 'sent', 'failed')),
    created_at DATETIME NOT NULL,
    read_at DATETIME,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (listing_id) REFERENCES listings (id) ON DELETE SET NULL
);

-- Üyelerin ilanlar hakkındaki şikâyetleri; ilan sahibi kimin şikâyet ettiğini görmez
CREATE TABLE IF NOT EXISTS complaints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    listing_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    reason VARCHAR(20) NOT NULL,
    detail VARCHAR(500),
    status VARCHAR(10) DEFAULT 'open' NOT NULL CHECK (status IN ('open', 'dismissed')),
    created_at DATETIME NOT NULL,
    CONSTRAINT uq_complaint_listing_user UNIQUE (listing_id, user_id),
    FOREIGN KEY (listing_id) REFERENCES listings (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

-- Eşleşen iki kişinin bir ilan hakkındaki yazışması; yönetici yalnızca şikâyet edilirse açabilir
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    listing_id INTEGER NOT NULL,
    creator_id INTEGER NOT NULL,
    partner_id INTEGER NOT NULL,
    closed_by_id INTEGER,
    reported_by_id INTEGER,
    report_reason VARCHAR(20),
    report_status VARCHAR(10) DEFAULT 'none' NOT NULL
        CHECK (report_status IN ('none', 'open', 'upheld', 'dismissed')),
    created_at DATETIME NOT NULL,
    CONSTRAINT uq_conversation_people UNIQUE (listing_id, creator_id, partner_id),
    FOREIGN KEY (listing_id) REFERENCES listings (id) ON DELETE CASCADE,
    FOREIGN KEY (creator_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (partner_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (closed_by_id) REFERENCES users (id) ON DELETE SET NULL,
    FOREIGN KEY (reported_by_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    sender_id INTEGER NOT NULL,
    body VARCHAR(500) NOT NULL,
    created_at DATETIME NOT NULL,
    read_at DATETIME,
    FOREIGN KEY (conversation_id) REFERENCES conversations (id) ON DELETE CASCADE,
    FOREIGN KEY (sender_id) REFERENCES users (id) ON DELETE CASCADE
);

-- Denetime takılan mesajlar; kişisel bilgi içeriyorsa body boştur
CREATE TABLE IF NOT EXISTS blocked_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    sender_id INTEGER NOT NULL,
    kind VARCHAR(10) NOT NULL,
    body VARCHAR(500),
    created_at DATETIME NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES conversations (id) ON DELETE CASCADE,
    FOREIGN KEY (sender_id) REFERENCES users (id) ON DELETE CASCADE
);

-- Sunucuda iptal edilebilen oturumlar (yalnızca belirtecin özeti tutulur)
CREATE TABLE IF NOT EXISTS user_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token_hash VARCHAR(64) UNIQUE NOT NULL,
    user_id INTEGER NOT NULL,
    created_at DATETIME NOT NULL,
    last_seen_at DATETIME NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_user_sessions_user_id ON user_sessions (user_id);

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
    match_confirmed_at DATETIME,
    match_requested_at DATETIME,
    declined_donor_ids TEXT,
    fulfilled_by_id INTEGER REFERENCES listings (id) ON DELETE SET NULL,
    dismissed_donation_ids TEXT,
    offered_need_ids TEXT,
    offered_at DATETIME,
    device VARCHAR(40),
    specs TEXT,
    max_weight_kg INTEGER,
    delivery_method VARCHAR(10) DEFAULT 'cargo' NOT NULL CHECK (delivery_method IN ('cargo', 'hand')),
    cargo_company VARCHAR(60),
    cargo_code VARCHAR(64),
    cargo_code_at DATETIME,
    matched_donor_id INTEGER,
    FOREIGN KEY (created_by) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (matched_donor_id) REFERENCES users (id) ON DELETE SET NULL
);

-- Alıcısı gizli paketler (adres burada tutulmaz; kod yalnızca kargo ekranında açılır)
CREATE TABLE IF NOT EXISTS shipments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    listing_id INTEGER UNIQUE NOT NULL,
    code VARCHAR(16) UNIQUE NOT NULL,
    source VARCHAR(10) NOT NULL CHECK (source IN ('donor', 'shop')),
    status VARCHAR(12) DEFAULT 'created' NOT NULL CHECK (
        status IN ('created', 'paid', 'in_transit', 'arrived', 'delivered')
    ),
    item VARCHAR(255),
    price_kurus INTEGER,
    payment_ref VARCHAR(64),
    created_at DATETIME NOT NULL,
    paid_at DATETIME,
    picked_up_at DATETIME,
    arrived_at DATETIME,
    FOREIGN KEY (listing_id) REFERENCES listings (id) ON DELETE CASCADE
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

-- Otomatik Belge Tanıma ve Tutarlılık Başvuruları
CREATE TABLE IF NOT EXISTS verification_applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    listing_id INTEGER,
    consent_record_id INTEGER NOT NULL,
    identity_document_status VARCHAR(32) DEFAULT 'not_submitted' NOT NULL,
    disability_report_status VARCHAR(32) DEFAULT 'not_submitted' NOT NULL,
    document_classification_status VARCHAR(32) DEFAULT 'pending' NOT NULL,
    document_consistency_status VARCHAR(32) DEFAULT 'pending' NOT NULL CHECK (
        document_consistency_status IN ('pending', 'MATCH', 'MISMATCH', 'INCOMPLETE', 'UNREADABLE', 'MANUAL_REVIEW')
    ),
    official_verification_status VARCHAR(32) DEFAULT 'pending_manual_review' NOT NULL CHECK (
        official_verification_status IN ('pending_manual_review', 'verified', 'unverified', 'insufficient_document')
    ),
    donation_eligibility_status VARCHAR(32) DEFAULT 'not_eligible' NOT NULL CHECK (
        donation_eligibility_status IN ('not_eligible', 'pending_manual_review', 'eligible', 'rejected', 'insufficient_document')
    ),
    verification_channel VARCHAR(16) DEFAULT 'upload' NOT NULL,
    report_reference_encrypted TEXT,
    consistency_summary_json TEXT,
    user_message VARCHAR(500),
    verification_submitted_at DATETIME NOT NULL,
    verification_reviewed_at DATETIME,
    verification_reviewer_id INTEGER,
    review_method VARCHAR(100),
    review_reference_note VARCHAR(500),
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (listing_id) REFERENCES listings (id) ON DELETE SET NULL,
    FOREIGN KEY (consent_record_id) REFERENCES consent_records (id) ON DELETE RESTRICT,
    FOREIGN KEY (verification_reviewer_id) REFERENCES users (id) ON DELETE SET NULL
);

-- Şifreli Yüklenen Belgeler (Kimlik Ön/Arka ve Sağlık Raporu)
CREATE TABLE IF NOT EXISTS uploaded_documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    slot VARCHAR(32) NOT NULL CHECK (slot IN ('id_front', 'id_back', 'disability_report')),
    file_sha256 VARCHAR(64) NOT NULL,
    mime_type VARCHAR(64) NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    page_count INTEGER DEFAULT 1 NOT NULL,
    storage_filename VARCHAR(128),
    predicted_class VARCHAR(32) NOT NULL CHECK (
        predicted_class IN ('TC_ID_FRONT', 'TC_ID_BACK', 'DISABILITY_REPORT', 'PASSPORT', 'DRIVER_LICENSE', 'OTHER_DOCUMENT', 'UNKNOWN', 'UNREADABLE')
    ),
    classification_confidence REAL DEFAULT 0.0 NOT NULL,
    confidence_tier VARCHAR(16) DEFAULT 'low' NOT NULL CHECK (confidence_tier IN ('high', 'medium', 'low')),
    quality_score REAL DEFAULT 0.0 NOT NULL,
    ocr_confidence REAL DEFAULT 0.0 NOT NULL,
    ocr_engine_name VARCHAR(64),
    extracted_fields_encrypted TEXT,
    extracted_summary_json TEXT,
    processing_status VARCHAR(32) DEFAULT 'processed' NOT NULL,
    uploaded_at DATETIME NOT NULL,
    retention_expires_at DATETIME,
    file_deleted_at DATETIME,
    FOREIGN KEY (application_id) REFERENCES verification_applications (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_uploaded_documents_file_sha256 ON uploaded_documents (file_sha256);

-- Sık aranan sütunlar (PostgreSQL yabancı anahtarlara kendiliğinden dizin eklemez)
CREATE INDEX IF NOT EXISTS ix_users_verification_reviewer_id ON users (verification_reviewer_id);
CREATE INDEX IF NOT EXISTS ix_notifications_created_at ON notifications (created_at);
CREATE INDEX IF NOT EXISTS ix_notifications_user_id ON notifications (user_id);
CREATE INDEX IF NOT EXISTS ix_complaints_user_id ON complaints (user_id);
CREATE INDEX IF NOT EXISTS ix_conversations_creator_id ON conversations (creator_id);
CREATE INDEX IF NOT EXISTS ix_conversations_partner_id ON conversations (partner_id);
CREATE INDEX IF NOT EXISTS ix_messages_conversation_id ON messages (conversation_id);
CREATE INDEX IF NOT EXISTS ix_messages_created_at ON messages (created_at);
CREATE INDEX IF NOT EXISTS ix_blocked_messages_conversation_id ON blocked_messages (conversation_id);
CREATE INDEX IF NOT EXISTS ix_blocked_messages_created_at ON blocked_messages (created_at);
CREATE INDEX IF NOT EXISTS ix_consent_records_user_id ON consent_records (user_id);
CREATE INDEX IF NOT EXISTS ix_listings_created_by ON listings (created_by);
CREATE INDEX IF NOT EXISTS ix_listings_fulfilled_by_id ON listings (fulfilled_by_id);
CREATE INDEX IF NOT EXISTS ix_listings_matched_donor_id ON listings (matched_donor_id);
CREATE INDEX IF NOT EXISTS ix_listings_status_type ON listings (status, listing_type);
CREATE INDEX IF NOT EXISTS ix_health_reports_consent_record_id ON health_reports (consent_record_id);
CREATE INDEX IF NOT EXISTS ix_health_reports_listing_id ON health_reports (listing_id);
CREATE INDEX IF NOT EXISTS ix_health_reports_user_id ON health_reports (user_id);
CREATE INDEX IF NOT EXISTS ix_verification_applications_consent_record_id ON verification_applications (consent_record_id);
CREATE INDEX IF NOT EXISTS ix_verification_applications_listing_id ON verification_applications (listing_id);
CREATE INDEX IF NOT EXISTS ix_verification_applications_user_id ON verification_applications (user_id);
CREATE INDEX IF NOT EXISTS ix_verification_applications_verification_reviewer_id ON verification_applications (verification_reviewer_id);
CREATE INDEX IF NOT EXISTS ix_audit_logs_actor_user_id ON audit_logs (actor_user_id);
CREATE INDEX IF NOT EXISTS ix_audit_logs_created_at ON audit_logs (created_at);
CREATE INDEX IF NOT EXISTS ix_audit_logs_listing_id ON audit_logs (listing_id);
CREATE INDEX IF NOT EXISTS ix_audit_logs_report_id ON audit_logs (report_id);
CREATE INDEX IF NOT EXISTS ix_manual_verification_records_admin_user_id ON manual_verification_records (admin_user_id);
CREATE INDEX IF NOT EXISTS ix_manual_verification_records_report_id ON manual_verification_records (report_id);
CREATE INDEX IF NOT EXISTS ix_uploaded_documents_application_id ON uploaded_documents (application_id);
CREATE INDEX IF NOT EXISTS ix_uploaded_documents_user_id ON uploaded_documents (user_id);
