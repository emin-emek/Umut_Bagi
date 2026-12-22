import hashlib
import io
import json
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, Optional

from cryptography.fernet import InvalidToken
from flask import current_app
from PIL import Image, ImageFile
from pypdf import PdfReader
from werkzeug.exceptions import RequestEntityTooLarge

from app.services.report_service import get_fernet

# Decompression bomb koruması
Image.MAX_IMAGE_PIXELS = 40_000_000
ImageFile.LOAD_TRUNCATED_IMAGES = False

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
ALLOWED_MIMES_BY_EXT = {
    ".jpg": {"image/jpeg", "image/jpg"},
    ".jpeg": {"image/jpeg", "image/jpg"},
    ".png": {"image/png"},
    ".pdf": {"application/pdf"},
}

DEFAULT_MAX_IMAGE_BYTES = 10 * 1024 * 1024
DEFAULT_MAX_PDF_BYTES = 20 * 1024 * 1024
DEFAULT_MAX_PDF_PAGES = 10

_TC_LOG_RE = re.compile(r"\b[1-9]\d{10}\b")
_PHONE_LOG_RE = re.compile(r"\b(?:\+?90|0)?\s*5\d{2}[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}\b")


@dataclass
class ValidatedUpload:
    raw_bytes: bytes
    filename: str
    extension: str
    mime_type: str
    file_size_bytes: int
    file_sha256: str
    page_count: int
    is_pdf: bool


def sanitize_log_text(text: Optional[str]) -> str:
    """Log veya audit kayıtlarına T.C. kimlik no veya telefon numarası yazılmasını engeller."""
    if not text:
        return ""
    cleaned = _TC_LOG_RE.sub("[TC_MASKED]", str(text))
    cleaned = _PHONE_LOG_RE.sub("[PHONE_MASKED]", cleaned)
    return cleaned[:500]


def get_document_limits() -> Dict[str, int]:
    """Yapılandırılabilir dosya boyut ve sayfa limitlerini döndürür."""
    try:
        cfg = current_app.config
    except RuntimeError:
        cfg = {}
    return {
        "max_image_bytes": int(cfg.get("DOC_MAX_IMAGE_BYTES", DEFAULT_MAX_IMAGE_BYTES)),
        "max_pdf_bytes": int(cfg.get("DOC_MAX_PDF_BYTES", DEFAULT_MAX_PDF_BYTES)),
        "max_pdf_pages": int(cfg.get("DOC_MAX_PDF_PAGES", DEFAULT_MAX_PDF_PAGES)),
    }


def _matches_magic_bytes(raw_bytes: bytes, ext: str) -> bool:
    if not raw_bytes:
        return False
    if ext in (".jpg", ".jpeg"):
        return raw_bytes.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return raw_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".pdf":
        return raw_bytes.startswith(b"%PDF-")
    return False


def _canonical_mime(ext: str) -> str:
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext == ".png":
        return "image/png"
    return "application/pdf"


def validate_document_upload(file_storage) -> ValidatedUpload:
    """
    Yüklenen belgeyi uzantı, MIME tipi, magic bytes, boyut limiti ve yapısal bütünlük
    (Pillow / pypdf) açısından backend tarafında doğrular.
    """
    if not file_storage or not file_storage.filename:
        raise ValueError("Lütfen yüklenecek belge dosyasını seçin.")

    filename = os.path.basename(file_storage.filename.strip())
    _, ext = os.path.splitext(filename.lower())
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(
            "Desteklenmeyen dosya formatı. Yalnızca JPEG, JPG, PNG veya PDF dosyaları yüklenebilir."
        )

    mimetype = (file_storage.mimetype or "").strip().lower()
    content_type = (file_storage.content_type or "").split(";")[0].strip().lower()
    allowed_mimes = ALLOWED_MIMES_BY_EXT[ext]
    if mimetype not in allowed_mimes or (content_type and content_type not in allowed_mimes):
        raise ValueError(
            "Dosya MIME tipi uzantı ile uyuşmuyor veya desteklenmiyor."
        )

    limits = get_document_limits()
    is_pdf = ext == ".pdf"
    max_bytes = limits["max_pdf_bytes"] if is_pdf else limits["max_image_bytes"]

    file_storage.stream.seek(0)
    raw_bytes = file_storage.stream.read(max_bytes + 1)
    if len(raw_bytes) == 0:
        raise ValueError("Yüklenen dosya boş olamaz.")
    if len(raw_bytes) > max_bytes:
        limit_mb = max(1, round(max_bytes / (1024 * 1024)))
        kind_label = "PDF" if is_pdf else "Görsel"
        raise RequestEntityTooLarge(
            f"{kind_label} dosyası en fazla {limit_mb} MB olabilir."
        )

    if not _matches_magic_bytes(raw_bytes, ext):
        raise ValueError(
            "Dosya içeriği bildirilen format ile uyuşmuyor veya bozuk."
        )

    page_count = 1
    if is_pdf:
        try:
            reader = PdfReader(io.BytesIO(raw_bytes))
            if reader.is_encrypted:
                raise ValueError("Şifre korumalı PDF belgeleri işlenememektedir.")
            page_count = len(reader.pages)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("PDF dosyası bozuk veya okunamıyor.") from exc

        if page_count < 1:
            raise ValueError("PDF dosyası en az 1 sayfa içermelidir.")
        if page_count > limits["max_pdf_pages"]:
            raise ValueError(
                f"PDF dosyası en fazla {limits['max_pdf_pages']} sayfa olabilir "
                f"(yüklenen: {page_count} sayfa)."
            )
    else:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                img.verify()
            with Image.open(io.BytesIO(raw_bytes)) as img2:
                img2.load()
                if img2.width < 16 or img2.height < 16:
                    raise ValueError("Görsel boyutları okunabilirlik için çok küçük.")
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Görsel dosyası bozuk veya geçerli bir görüntü değil.") from exc

    file_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    return ValidatedUpload(
        raw_bytes=raw_bytes,
        filename=filename,
        extension=ext,
        mime_type=_canonical_mime(ext),
        file_size_bytes=len(raw_bytes),
        file_sha256=file_sha256,
        page_count=page_count,
        is_pdf=is_pdf,
    )


def encrypt_extracted_fields(payload: Dict[str, Any]) -> str:
    """Çıkarılan hassas OCR alanlarını veritabanında saklamak için Fernet ile şifreler."""
    serialized = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return get_fernet().encrypt(serialized).decode("utf-8")


def decrypt_extracted_fields(token: Optional[str]) -> Optional[Dict[str, Any]]:
    """Veritabanındaki şifreli OCR alanlarını bellek içinde çözer."""
    if not token:
        return None
    try:
        raw = get_fernet().decrypt(token.encode("utf-8"))
        return json.loads(raw.decode("utf-8"))
    except (InvalidToken, ValueError, TypeError):
        return None
