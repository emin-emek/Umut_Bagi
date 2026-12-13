# Hafiflik ve hız için render.yaml ve cryptography==48.0.0 ile uyumlu Python 3.11 slim imajı
FROM python:3.11-slim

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
CMD sh -c "python build.py && exec gunicorn --bind :$PORT --workers 1 --threads 8 --timeout 0 'app:create_app()'"
