# Hafiflik ve hız için render.yaml ve cryptography==51.0.1 ile uyumlu Python 3.11 slim imajı
FROM python:3.11-slim

# Yerel OCR (Tesseract + Türkçe dil verisi) ve OpenCV sistem bağımlılıkları
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-tur libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Çalışma dizinini sabitle
WORKDIR /app

# Katman önbellekleme (layer caching) avantajı için önce bağımlılıkları kurun
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Kalan tüm kaynak kodları container içine aktar
COPY . .

# Google Cloud Run dinamik port yönetimi
ENV PORT=8080
EXPOSE 8080

# Sıfır ortamda veritabanı tablolarını hazırlayıp Gunicorn ile uygulamayı ayağa kaldır
# Süresi dolan rapor verileri saatte bir silinir; şifreli dosyalar bu servisin diskinde olduğu için
# temizlik ayrı bir cron servisinde değil burada çalışmalıdır.
CMD sh -c "python build.py && { (while true; do python purge_expired_reports.py; sleep 3600; done) & flask --app app:create_app send-sms --watch & exec gunicorn --bind :$PORT --workers 1 --threads 8 --timeout 0 'app:create_app()'; }"
