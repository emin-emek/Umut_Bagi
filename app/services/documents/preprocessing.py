import io
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageOps


# 220 DPI'da A3 sayfa yaklaşık 9,4 megapikseldir
MAX_PDF_PAGE_PIXELS = 12_000_000


@dataclass
class QualityAssessment:
    width: int
    height: int
    blur_variance: float
    brightness: float
    contrast: float
    quality_score: float
    is_readable: bool
    issues: List[str] = field(default_factory=list)


@dataclass
class VisualFeatures:
    aspect_ratio: float
    is_card_ratio: bool
    is_a4_ratio: bool
    white_bg_ratio: float
    color_saturation_mean: float
    edge_density: float
    horizontal_line_score: float
    text_band_density: float
    bottom_band_density: float
    has_document_layout: bool
    perspective_corrected: bool
    deskew_angle: float


@dataclass
class PreprocessedPage:
    page_index: int
    original_rgb: np.ndarray
    aligned_rgb: np.ndarray
    enhanced_gray: np.ndarray
    binarized: np.ndarray
    quality: QualityAssessment
    visual: VisualFeatures
    embedded_text: str = ""


def _order_quad_points(pts: np.ndarray) -> np.ndarray:
    rect = np.zeros((4, 2), dtype="float32")
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]
    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]
    return rect


def _correct_perspective(rgb: np.ndarray) -> Tuple[np.ndarray, bool]:
    """
    Belge etrafında belirgin bir 4 köşeli dış sınır (arka plan içinde kağıt/kart) tespit edilirse
    perspektif bozulmasını düzeltir; tam kadrajlı temiz belgeleri kırpmamak için muhafazakâr davranır.
    """
    h, w = rgb.shape[:2]
    if min(h, w) < 200:
        return rgb, False

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blurred, 50, 150)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)

    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return rgb, False

    img_area = float(h * w)
    contours = sorted(contours, key=cv2.contourArea, reverse=True)[:5]

    for cnt in contours:
        area = cv2.contourArea(cnt)
        # Belge tüm görüntünün %30-%92'sini kaplıyorsa perspektif düzeltmesi uygula
        if area < img_area * 0.30 or area > img_area * 0.92:
            continue
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.02 * peri, True)
        if len(approx) != 4 or not cv2.isContourConvex(approx):
            continue

        pts = approx.reshape(4, 2).astype("float32")
        rect = _order_quad_points(pts)
        tl, tr, br, bl = rect

        width_top = np.linalg.norm(tr - tl)
        width_bottom = np.linalg.norm(br - bl)
        height_left = np.linalg.norm(bl - tl)
        height_right = np.linalg.norm(br - tr)

        max_w = int(round(max(width_top, width_bottom)))
        max_h = int(round(max(height_left, height_right)))
        if max_w < 200 or max_h < 150:
            continue

        # Yalnızca belirgin eğiklik veya yamukluk varsa warp uygula
        skew_x = abs(width_top - width_bottom) / max(1.0, max(width_top, width_bottom))
        skew_y = abs(height_left - height_right) / max(1.0, max(height_left, height_right))
        tilt = abs(tr[1] - tl[1]) / max(1.0, width_top)
        if skew_x < 0.04 and skew_y < 0.04 and tilt < 0.03:
            return rgb, False

        dst = np.array(
            [[0, 0], [max_w - 1, 0], [max_w - 1, max_h - 1], [0, max_h - 1]],
            dtype="float32",
        )
        matrix = cv2.getPerspectiveTransform(rect, dst)
        warped = cv2.warpPerspective(
            rgb,
            matrix,
            (max_w, max_h),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_REPLICATE,
        )
        return warped, True

    return rgb, False


def _estimate_deskew_angle(gray: np.ndarray) -> float:
    """Metin satırlarının küçük eğiklik açısını ([-15, +15] derece) tahmin eder."""
    h, w = gray.shape[:2]
    if min(h, w) < 150:
        return 0.0

    # Küçük ölçekli örnek üzerinden Hough çizgi açıları
    scale = min(1.0, 900.0 / max(h, w))
    resized = cv2.resize(gray, (int(w * scale), int(h * scale))) if scale < 1.0 else gray
    edges = cv2.Canny(resized, 60, 160)
    lines = cv2.HoughLinesP(
        edges,
        rho=1,
        theta=np.pi / 180.0,
        threshold=max(40, int(resized.shape[1] * 0.12)),
        minLineLength=max(30, int(resized.shape[1] * 0.12)),
        maxLineGap=15,
    )
    if lines is None or len(lines) < 3:
        return 0.0

    angles = []
    for line in np.asarray(lines).reshape(-1, 4):
        x1, y1, x2, y2 = line
        dx = float(x2 - x1)
        dy = float(y2 - y1)
        if abs(dx) < 1e-3:
            continue
        angle = math.degrees(math.atan2(dy, dx))
        if -15.0 <= angle <= 15.0:
            angles.append(angle)

    if len(angles) < 3:
        return 0.0

    median_angle = float(np.median(angles))
    # Çok küçük gürültü açılarında döndürme yapma
    if abs(median_angle) < 1.0 or abs(median_angle) > 15.0:
        return 0.0
    return median_angle


def _rotate_image(rgb: np.ndarray, angle: float) -> np.ndarray:
    h, w = rgb.shape[:2]
    center = (w / 2.0, h / 2.0)
    matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    return cv2.warpAffine(
        rgb,
        matrix,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )


def assess_image_quality(rgb: np.ndarray) -> QualityAssessment:
    """Çözünürlük, netlik (Laplacian varyansı), parlaklık ve kontrast ölçer."""
    h, w = rgb.shape[:2]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    # Netlik ölçümünü sabit referans boyuta normalize et (farklı DPI etkisini dengeler)
    ref_scale = min(1.0, 1000.0 / max(h, w))
    eval_gray = cv2.resize(gray, (max(1, int(w * ref_scale)), max(1, int(h * ref_scale))))
    blur_var = float(cv2.Laplacian(eval_gray, cv2.CV_64F).var())
    brightness = float(np.mean(gray))
    contrast = float(np.std(gray))

    issues: List[str] = []
    score = 1.0

    if w < 300 or h < 180 or (w * h) < 70_000:
        issues.append("low_resolution")
        score -= 0.45

    if blur_var < 28.0:
        issues.append("severely_blurred")
        score -= 0.55
    elif blur_var < 65.0:
        issues.append("moderately_blurred")
        score -= 0.22

    dark_ink_ratio = float(np.mean(gray < 140))

    if brightness < 35.0:
        issues.append("too_dark")
        score -= 0.45
    elif brightness > 249.0 and (contrast < 16.0 or dark_ink_ratio < 0.0015):
        issues.append("overexposed")
        score -= 0.45

    if contrast < 14.0:
        issues.append("low_contrast")
        score -= 0.45
    elif contrast < 24.0 and dark_ink_ratio < 0.005:
        issues.append("mild_low_contrast")
        score -= 0.15

    quality_score = max(0.0, min(1.0, score))
    fatal_issues = {"low_resolution", "severely_blurred", "too_dark", "overexposed", "low_contrast"}
    is_readable = not any(i in fatal_issues for i in issues) and quality_score >= 0.45

    return QualityAssessment(
        width=w,
        height=h,
        blur_variance=round(blur_var, 2),
        brightness=round(brightness, 2),
        contrast=round(contrast, 2),
        quality_score=round(quality_score, 4),
        is_readable=is_readable,
        issues=issues,
    )


def extract_visual_features(
    rgb: np.ndarray,
    perspective_corrected: bool = False,
    deskew_angle: float = 0.0,
) -> VisualFeatures:
    """Belge geometrisi, arka plan homojenliği, metin bandı ve MRZ bölgesi görsel özelliklerini çıkarır."""
    h, w = rgb.shape[:2]
    aspect_ratio = float(w) / max(1.0, float(h))
    is_card_ratio = 1.32 <= aspect_ratio <= 1.85
    is_a4_ratio = 0.58 <= aspect_ratio <= 0.88

    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    # Açık renkli/kağıt benzeri arka plan oranı
    white_mask = (hsv[:, :, 1] < 55) & (hsv[:, :, 2] > 175)
    white_bg_ratio = float(np.mean(white_mask))
    color_sat_mean = float(np.mean(hsv[:, :, 1])) / 255.0

    # Kenar ve metin bandı yoğunluğu
    edges = cv2.Canny(gray, 50, 150)
    edge_density = float(np.mean(edges > 0))

    # Yatay metin/çizgi şeritleri analizi
    row_activity = np.mean(edges > 0, axis=1)
    text_band_density = float(np.mean(row_activity > 0.02))
    # Yatay çizgi (tablo/ayırıcı) oranı
    horizontal_line_score = float(np.mean(row_activity > 0.12))

    # Alt %28 şeritteki yoğunluk (MRZ veya imza/onay satırı sinyali)
    bottom_start = int(h * 0.72)
    bottom_edges = edges[bottom_start:, :]
    bottom_band_density = float(np.mean(bottom_edges > 0)) if bottom_edges.size else 0.0

    # Belge benzeri görsel yerleşim kontrolü (rastgele fotoğraf/boş görüntü ayrımı)
    has_document_layout = bool(
        (white_bg_ratio >= 0.32 and text_band_density >= 0.12)
        or (white_bg_ratio >= 0.25 and edge_density >= 0.015 and color_sat_mean < 0.38)
        or (is_card_ratio and white_bg_ratio >= 0.22 and text_band_density >= 0.15)
    )

    return VisualFeatures(
        aspect_ratio=round(aspect_ratio, 4),
        is_card_ratio=is_card_ratio,
        is_a4_ratio=is_a4_ratio,
        white_bg_ratio=round(white_bg_ratio, 4),
        color_saturation_mean=round(color_sat_mean, 4),
        edge_density=round(edge_density, 4),
        horizontal_line_score=round(horizontal_line_score, 4),
        text_band_density=round(text_band_density, 4),
        bottom_band_density=round(bottom_band_density, 4),
        has_document_layout=has_document_layout,
        perspective_corrected=perspective_corrected,
        deskew_angle=round(deskew_angle, 2),
    )


def enhance_for_ocr(rgb: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """
    OCR öncesi ölçekleme, gri tonlama, gürültü azaltma ve adaptif eşikleme uygular.
    Döndürür: (enhanced_gray, binarized_image)
    """
    h, w = rgb.shape[:2]
    working = rgb
    # Küçük ancak okunabilir belgeleri OCR için yukarı ölçekle
    if 300 <= w < 1200:
        scale = min(2.0, 1400.0 / float(w))
        working = cv2.resize(
            rgb,
            (int(round(w * scale)), int(round(h * scale))),
            interpolation=cv2.INTER_CUBIC,
        )

    gray = cv2.cvtColor(working, cv2.COLOR_RGB2GRAY)

    # Gürültü azaltma (kenarları koruyan bilateral filtre)
    denoised = cv2.bilateralFilter(gray, d=5, sigmaColor=40, sigmaSpace=40)

    # Hafif kontrast iyileştirme (CLAHE)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)

    # Adaptif eşikleme (değişken aydınlatmalı belge fotoğrafları için)
    binarized = cv2.adaptiveThreshold(
        enhanced,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        11,
    )
    return enhanced, binarized


def preprocess_image_rgb(rgb: np.ndarray, page_index: int = 0, embedded_text: str = "") -> PreprocessedPage:
    """Tek bir sayfa/görüntü için tam ön işleme hattını çalıştırır."""
    aligned_rgb, perspective_corrected = _correct_perspective(rgb)
    gray_for_angle = cv2.cvtColor(aligned_rgb, cv2.COLOR_RGB2GRAY)
    deskew_angle = _estimate_deskew_angle(gray_for_angle)
    if abs(deskew_angle) >= 1.0:
        aligned_rgb = _rotate_image(aligned_rgb, deskew_angle)

    quality = assess_image_quality(aligned_rgb)
    visual = extract_visual_features(
        aligned_rgb,
        perspective_corrected=perspective_corrected,
        deskew_angle=deskew_angle,
    )
    enhanced_gray, binarized = enhance_for_ocr(aligned_rgb)

    return PreprocessedPage(
        page_index=page_index,
        original_rgb=rgb,
        aligned_rgb=aligned_rgb,
        enhanced_gray=enhanced_gray,
        binarized=binarized,
        quality=quality,
        visual=visual,
        embedded_text=embedded_text,
    )


def load_and_preprocess_document(
    raw_bytes: bytes,
    is_pdf: bool,
    max_pages: int = 10,
    pdf_dpi: int = 220,
) -> List[PreprocessedPage]:
    """
    Görsel veya PDF baytlarını ön işlenmiş sayfalara dönüştürür.
    PDF'lerde hem gömülü metin katmanını okur hem de yüksek DPI raster görüntü üretir.
    """
    pages: List[PreprocessedPage] = []

    if is_pdf:
        pdf_doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
        try:
            total = min(len(pdf_doc), max_pages)
            zoom = pdf_dpi / 72.0
            for idx in range(total):
                page = pdf_doc[idx]
                embedded = (page.get_text("text") or "").strip()
                # Dev sayfa boyutu bildiren PDF'lerin belleği tüketmesini önle
                page_pixels = max(1.0, page.rect.width * page.rect.height * zoom * zoom)
                page_zoom = zoom * min(1.0, math.sqrt(MAX_PDF_PAGE_PIXELS / page_pixels))
                pix = page.get_pixmap(matrix=pymupdf.Matrix(page_zoom, page_zoom), alpha=False)
                rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                if pix.n == 4:
                    rgb = cv2.cvtColor(rgb, cv2.COLOR_RGBA2RGB)
                pages.append(preprocess_image_rgb(rgb, page_index=idx, embedded_text=embedded))
        finally:
            pdf_doc.close()
    else:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            transposed = ImageOps.exif_transpose(img).convert("RGB")
            rgb = np.array(transposed)
        pages.append(preprocess_image_rgb(rgb, page_index=0, embedded_text=""))

    return pages
