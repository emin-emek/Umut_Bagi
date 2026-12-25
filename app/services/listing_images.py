"""İlan görsellerini herkese açık dizine yazmadan önce konum ve cihaz bilgilerinden arındırır."""
import io
import os
import uuid

from flask import current_app
from PIL import Image, ImageOps

EXT_BY_FORMAT = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}
MAX_PIXELS = 40_000_000
MAX_SIDE = 2000


def sanitize_image(raw_bytes):
    """
    Görseli yalnızca piksellerinden yeniden oluşturur: EXIF (GPS dahil), XMP, yorum ve dosyanın sonuna
    eklenmiş veri kopyaya geçmez. Tür dosya adından değil içerikten anlaşılır (bazı uygulamalar JPEG'i .png
    adıyla kaydeder). (baytlar, doğru uzantı) döndürür, geçersiz görselde ValueError verir.
    """
    try:
        with Image.open(io.BytesIO(raw_bytes), formats=list(EXT_BY_FORMAT)) as source:
            image_format = source.format
            if source.width * source.height > MAX_PIXELS:
                raise ValueError("Görsel çözünürlüğü çok yüksek.")
            # Telefon fotoğrafının yönü EXIF'te durur; silinmeden önce piksellere uygulanır
            image = ImageOps.exif_transpose(source)
            has_alpha = image_format != "JPEG" and (
                image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
            )
            image = image.convert("RGBA" if has_alpha else "RGB")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Görsel okunamadı.") from exc

    image.thumbnail((MAX_SIDE, MAX_SIDE))
    clean = Image.new(image.mode, image.size)
    clean.paste(image)
    output = io.BytesIO()
    clean.save(output, format=image_format, **({} if image_format == "PNG" else {"quality": 88}))
    return output.getvalue(), EXT_BY_FORMAT[image_format]


def random_filename(ext):
    """Özgün dosya adı kişisel bilgi içerebildiği için hiç kullanılmaz."""
    return f"{uuid.uuid4().hex}{ext}"


def listing_upload_dir():
    """Kullanıcı yüklemesi ilan görsellerinin kaydedildiği dizini döndürür."""
    configured = current_app.config.get('LISTING_UPLOAD_DIR')
    if configured:
        return os.path.abspath(configured)
    return os.path.abspath(os.path.join(current_app.root_path, 'static', 'uploads', 'listings'))


def delete_uploaded_image(image_url):
    """Yalnızca uploads/listings/ altındaki kullanıcı yüklemesi görselleri güvenli şekilde diskten siler."""
    if not image_url or not isinstance(image_url, str):
        return False
    normalized = image_url.replace('\\', '/').lstrip('/')
    prefix = 'uploads/listings/'
    if not normalized.startswith(prefix):
        return False
    filename = normalized[len(prefix):]
    if not filename or '/' in filename or os.path.basename(filename) != filename:
        return False

    upload_folder = listing_upload_dir()
    target_path = os.path.abspath(os.path.join(upload_folder, filename))
    try:
        if os.path.commonpath([upload_folder, target_path]) != upload_folder:
            return False
    except ValueError:
        return False

    if os.path.isfile(target_path):
        try:
            os.remove(target_path)
            return True
        except OSError:
            return False
    return False
