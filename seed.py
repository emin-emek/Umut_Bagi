import os
from app import create_app, db, ensure_schema_columns
from app.models.user import User
from app.models.listing import Listing

app = create_app()
ensure_schema_columns(app)

with app.app_context():

    # Yöneticiler
    u_admin = User.query.filter_by(role='admin').first()
    if not u_admin:
        u_admin = User(name='Sistem Yöneticisi', email='admin@umutbagi.com', role='admin', is_verified=True)
        db.session.add(u_admin)

    # Bağışçılar
    u_donor1 = User.query.filter_by(email='ahmet@test.com').first()
    if not u_donor1:
        u_donor1 = User(name='Ahmet Yılmaz', email='ahmet@test.com', phone='0555 000 00 01', login_phone='0555 000 00 01', role='donor', is_verified=False)
        db.session.add(u_donor1)

    u_donor2 = User.query.filter_by(email='zeynep@test.com').first()
    if not u_donor2:
        u_donor2 = User(name='Zeynep Çelik', email='zeynep@test.com', phone='0555 000 00 02', login_phone='0555 000 00 02', role='donor', is_verified=False)
        db.session.add(u_donor2)

    # İhtiyaç Sahipleri
    u_disabled1 = User.query.filter_by(email='ayse@test.com').first()
    if not u_disabled1:
        u_disabled1 = User(name='Ayşe Demir', email='ayse@test.com', phone='0555 000 00 03', login_phone='0555 000 00 03', address='Örnek Mah. Umut Sok. No: 1, Çankaya/Ankara', role='disabled', is_verified=True,
                         disability_summary='Görme engelli raporu', disability_percentage=80, disability_group='Görme')
        db.session.add(u_disabled1)

    u_disabled2 = User.query.filter_by(email='mehmet@test.com').first()
    if not u_disabled2:
        u_disabled2 = User(name='Mehmet Kaya', email='mehmet@test.com', phone='0555 000 00 04', login_phone='0555 000 00 04', address='Örnek Mah. Umut Sok. No: 1, Çankaya/Ankara', role='disabled', is_verified=False,
                         disability_summary='Ortopedik engelli raporu (Onay Bekliyor)', disability_percentage=60, disability_group='Ortopedik')
        db.session.add(u_disabled2)

    # Örnek hesaplarla giriş yapılabilmesi için parola yalnızca ortam değişkeninden alınır
    seed_password = os.environ.get('SEED_USER_PASSWORD') or ''
    if len(seed_password) >= 8:
        for seeded_user in (u_admin, u_donor1, u_donor2, u_disabled1, u_disabled2):
            if not seeded_user.password_hash:
                seeded_user.set_password(seed_password)
    else:
        print('>>> SEED_USER_PASSWORD (en az 8 karakter) tanımlı değil; örnek hesaplarla parola ile giriş yapılamaz.')

    db.session.commit()

    # İlanları Güncelle veya Ekle
    images_map = {
        'Akülü Tekerlekli Sandalye': 'uploads/tekerlekli_sandalye.jpg',
        'Braille Alfabesi Kitap Seti': 'uploads/braille.png',
        'İşitme Cihazı Pili': 'uploads/battery.png',
        'Konuşan Saat': 'uploads/clock.png'
    }

    metadata_map = {
        'Akülü Tekerlekli Sandalye': {
            'city': 'İstanbul',
            'district': 'Kadıköy',
        },
        'Braille Alfabesi Kitap Seti': {
            'city': 'Ankara',
            'district': 'Çankaya',
            'contact_phone': '05551112233',
            'contact_address': 'Kızılay Mah. Atatürk Bulvarı No: 12, Çankaya/Ankara',
        },
        'İşitme Cihazı Pili': {
            'city': 'İzmir',
            'district': 'Konak',
        },
        'Konuşan Saat': {
            'city': 'Bursa',
            'district': 'Nilüfer',
        },
    }

    if Listing.query.count() < 3:
        l1 = Listing(
            title='Akülü Tekerlekli Sandalye',
            description='İhtiyaç fazlası, temiz kullanılmış akülü tekerlekli sandalye.',
            category='Medikal',
            status='open',
            approval_status='approved',
            listing_type='donation',
            city='İstanbul',
            district='Kadıköy',
            created_by=u_donor1.id,
        )
        l2 = Listing(
            title='Braille Alfabesi Kitap Seti',
            description='Eğitimime devam edebilmek için Braille kitap setine ihtiyacım var.',
            category='Eğitim',
            status='open',
            approval_status='approved',
            listing_type='need',
            city='Ankara',
            district='Çankaya',
            contact_phone='05551112233',
            contact_address='Kızılay Mah. Atatürk Bulvarı No: 12, Çankaya/Ankara',
            created_by=u_disabled1.id,
        )
        l3 = Listing(
            title='İşitme Cihazı Pili',
            description='Kullanmadığım işitme cihazı pillerini bağışlamak istiyorum.',
            category='Medikal',
            status='open',
            approval_status='approved',
            listing_type='donation',
            city='İzmir',
            district='Konak',
            created_by=u_donor2.id,
        )
        l4 = Listing(
            title='Konuşan Saat',
            description='Görme engelliler için konuşan saat bağışı.',
            category='Teknoloji',
            status='matched',
            approval_status='approved',
            listing_type='donation',
            city='Bursa',
            district='Nilüfer',
            created_by=u_donor1.id,
            matched_donor_id=u_disabled1.id,
        )
        db.session.add_all([l1, l2, l3, l4])
        db.session.commit()

    # Mevcut tüm ilanların fotoğraflarını ve eksik konum/iletişim bilgilerini güncelle
    for l in Listing.query.all():
        if l.title in images_map:
            l.image_url = images_map[l.title]
        meta = metadata_map.get(l.title)
        if meta:
            if not l.city:
                l.city = meta.get('city')
            if not l.district:
                l.district = meta.get('district')
            if l.listing_type == 'need':
                if not l.contact_phone and meta.get('contact_phone'):
                    l.contact_phone = meta['contact_phone']
                if not l.contact_address and meta.get('contact_address'):
                    l.contact_address = meta['contact_address']

    db.session.commit()

    print('>>> Örnek veriler (Kullanıcılar ve İlanlar) başarıyla veritabanına eklendi!')
