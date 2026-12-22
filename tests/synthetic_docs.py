"""
Sentetik ve tamamen anonimleştirilmiş (gerçek kişilere ait olmayan) test belgeleri üreteci.
8 belge sınıfı ile ışık, açı, bulanıklık, çözünürlük ve PDF varyasyonları üretir.
"""
import io
import os
import random
from typing import Optional, Tuple

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def generate_valid_tc(seed_9_digits: str) -> str:
    """9 haneli tohumdan algoritmik olarak geçerli (sentetik) 11 haneli T.C. numarası üretir."""
    assert len(seed_9_digits) == 9 and seed_9_digits.isdigit() and seed_9_digits[0] != "0"
    nums = [int(c) for c in seed_9_digits]
    odd_sum = nums[0] + nums[2] + nums[4] + nums[6] + nums[8]
    even_sum = nums[1] + nums[3] + nums[5] + nums[7]
    d10 = ((odd_sum * 7) - even_sum) % 10
    d11 = (sum(nums) + d10) % 10
    return f"{seed_9_digits}{d10}{d11}"


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = (
        [
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\calibrib.ttf",
            r"C:\Windows\Fonts\segoeuib.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            r"C:\Windows\Fonts\arial.ttf",
            r"C:\Windows\Fonts\calibri.ttf",
            r"C:\Windows\Fonts\segoeui.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for path in candidates:
        if os.path.isfile(path):
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def _to_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _to_jpeg_bytes(img: Image.Image, quality: int = 88) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def apply_variation(
    img: Image.Image,
    rotate_deg: float = 0.0,
    brightness: float = 1.0,
    blur_radius: float = 0.0,
    scale: float = 1.0,
    add_noise: float = 0.0,
) -> Image.Image:
    out = img.convert("RGB")
    if scale != 1.0:
        new_w = max(32, int(round(out.width * scale)))
        new_h = max(32, int(round(out.height * scale)))
        out = out.resize((new_w, new_h), Image.Resampling.BICUBIC)
    if abs(rotate_deg) > 0.01:
        out = out.rotate(rotate_deg, expand=True, fillcolor=(238, 240, 243))
    if brightness != 1.0 or add_noise > 0:
        arr = np.array(out, dtype=np.float32) * brightness
        if add_noise > 0:
            rng = np.random.default_rng(42)
            arr += rng.normal(0.0, add_noise, arr.shape)
        arr = np.clip(arr, 0, 255).astype(np.uint8)
        out = Image.fromarray(arr)
    if blur_radius > 0:
        out = out.filter(ImageFilter.GaussianBlur(radius=blur_radius))
    return out


def make_tc_id_front_image(
    tc_no: str,
    first_name: str = "AYŞE",
    surname: str = "DEMİR",
    birth_date: str = "14.05.1992",
    serial_no: str = "A12B34567",
) -> Image.Image:
    # Standart kimlik kartı oranı (~1.586): 1110 x 700
    img = Image.new("RGB", (1110, 700), (242, 246, 250))
    draw = ImageDraw.Draw(img)
    draw.rectangle([12, 12, 1098, 688], outline=(60, 100, 145), width=4)
    draw.rectangle([16, 16, 1094, 118], fill=(215, 229, 245))

    f_title = _load_font(30, bold=True)
    f_sub = _load_font(20, bold=False)
    f_label = _load_font(22, bold=True)
    f_val = _load_font(30, bold=True)

    draw.text((40, 28), "TÜRKİYE CUMHURİYETİ KİMLİK KARTI", fill=(15, 35, 70), font=f_title)
    draw.text((40, 72), "REPUBLIC OF TURKEY IDENTITY CARD", fill=(50, 70, 100), font=f_sub)

    # Sentetik fotoğraf çerçevesi (sol tarafta)
    draw.rectangle([45, 165, 310, 520], fill=(220, 226, 232), outline=(120, 130, 145), width=2)
    draw.ellipse([115, 215, 240, 340], fill=(175, 185, 198))
    draw.rectangle([90, 355, 265, 500], fill=(155, 168, 182))

    # Alanlar
    x = 360
    draw.text((x, 150), f"T.C. Kimlik No: {tc_no}", fill=(10, 10, 10), font=f_val)
    draw.text((x, 225), "Soyadı / Surname", fill=(70, 80, 95), font=f_label)
    draw.text((x, 258), surname, fill=(10, 10, 10), font=f_val)
    draw.text((x, 325), "Adı / Given Name", fill=(70, 80, 95), font=f_label)
    draw.text((x, 358), first_name, fill=(10, 10, 10), font=f_val)
    draw.text((x, 425), "Doğum Tarihi / Date of Birth", fill=(70, 80, 95), font=f_label)
    draw.text((x, 458), birth_date, fill=(10, 10, 10), font=f_val)
    draw.text((x, 535), f"Seri No: {serial_no}   Uyruğu: T.C./TUR", fill=(30, 40, 55), font=f_label)
    draw.text((x, 585), "Son Geçerlilik: 14.05.2032", fill=(30, 40, 55), font=f_label)
    return img


def make_tc_id_back_image(
    tc_no: str,
    first_name: str = "AYSE",
    surname: str = "DEMIR",
    birth_yymmdd: str = "920514",
    mother_name: str = "FATMA",
    father_name: str = "AHMET",
) -> Image.Image:
    img = Image.new("RGB", (1110, 700), (242, 246, 250))
    draw = ImageDraw.Draw(img)
    draw.rectangle([12, 12, 1098, 688], outline=(60, 100, 145), width=4)

    f_label = _load_font(22, bold=True)
    f_val = _load_font(28, bold=True)
    f_mrz = _load_font(26, bold=True)

    # Çip simgesi
    draw.rectangle([55, 70, 210, 195], fill=(212, 185, 110), outline=(140, 115, 60), width=3)

    x = 270
    draw.text((x, 65), f"Anne Adı / Mother: {mother_name}", fill=(15, 20, 30), font=f_val)
    draw.text((x, 140), f"Baba Adı / Father: {father_name}", fill=(15, 20, 30), font=f_val)
    draw.text((x, 220), "Veren Makam / Issued By", fill=(70, 80, 95), font=f_label)
    draw.text((x, 255), "T.C. İÇİŞLERİ BAKANLIĞI", fill=(15, 20, 30), font=f_val)
    draw.text((x, 300), "NÜFUS VE VATANDAŞLIK İŞLERİ", fill=(35, 45, 60), font=f_label)

    # Alt MRZ bandı (3 satırlı TD1 formatı)
    draw.rectangle([30, 460, 1080, 665], fill=(252, 252, 252), outline=(190, 200, 210), width=2)
    mrz1 = f"I<TURA12B345670{tc_no}<<<"
    mrz2 = f"{birth_yymmdd}4F3205148TUR<<<<<<<<<<<6"
    mrz3 = f"{surname}<<{first_name}<<<<<<<<<<<<<<"
    draw.text((55, 485), mrz1, fill=(0, 0, 0), font=f_mrz)
    draw.text((55, 540), mrz2, fill=(0, 0, 0), font=f_mrz)
    draw.text((55, 595), mrz3, fill=(0, 0, 0), font=f_mrz)
    return img


def make_disability_report_image(
    tc_no: str,
    full_name: str = "AYŞE DEMİR",
    birth_date: str = "14.05.1992",
    report_date: str = "18.03.2025",
    report_number: str = "ER-2025-88412",
    disability_rate: Optional[str] = "%60",
    validity_period: Optional[str] = "Sürekli",
) -> Image.Image:
    # A4 dikey oranı: 1240 x 1754
    img = Image.new("RGB", (1240, 1754), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([45, 45, 1195, 1705], outline=(40, 55, 80), width=3)

    f_hdr = _load_font(32, bold=True)
    f_sub = _load_font(26, bold=True)
    f_body = _load_font(26, bold=False)
    f_bold = _load_font(26, bold=True)

    draw.text((220, 85), "T.C. SAĞLIK BAKANLIĞI", fill=(10, 25, 55), font=f_hdr)
    draw.text((140, 135), "ENGELLİ SAĞLIK KURULU RAPORU", fill=(10, 25, 55), font=f_hdr)
    draw.text((120, 185), "ERİŞKİNLER İÇİN ENGELLİLİK DEĞERLENDİRMESİ", fill=(45, 55, 70), font=f_sub)
    draw.line([(70, 240), (1170, 240)], fill=(40, 55, 80), width=3)

    y = 285
    rows = [
        ("Hastane Adı:", "Örnek Eğitim ve Araştırma Hastanesi"),
        ("T.C. Kimlik No:", tc_no),
        ("Adı Soyadı:", full_name),
        ("Doğum Tarihi:", birth_date),
        ("Rapor Numarası:", report_number),
        ("Rapor Tarihi:", report_date),
    ]
    if disability_rate is not None:
        rows.append(("Engel Oranı:", disability_rate))
    if validity_period is not None:
        rows.append(("Geçerlilik Süresi:", validity_period))

    for label, val in rows:
        draw.text((90, y), label, fill=(30, 40, 55), font=f_bold)
        draw.text((410, y), val, fill=(0, 0, 0), font=f_body)
        draw.line([(80, y + 48), (1160, y + 48)], fill=(215, 220, 228), width=1)
        y += 72

    y += 40
    draw.text((90, y), "Sağlık Kurulu Kararı:", fill=(20, 30, 45), font=f_bold)
    draw.text(
        (90, y + 48),
        "Başvuran kişinin engellilik değerlendirmesi kurul tarafından tamamlanmıştır.",
        fill=(25, 25, 25),
        font=f_body,
    )
    draw.text((90, y + 100), "Bağımlılık Değerlendirmesi: Kısmi Bağımlı", fill=(25, 25, 25), font=f_body)
    draw.text((90, 1540), "e-Rapor Doğrulama Sistemi — Başhekim Onayı", fill=(40, 50, 65), font=f_bold)
    return img


def make_passport_image(
    surname: str = "YILMAZ",
    first_name: str = "MEHMET",
    passport_no: str = "U12345678",
) -> Image.Image:
    img = Image.new("RGB", (1120, 780), (245, 243, 238))
    draw = ImageDraw.Draw(img)
    draw.rectangle([16, 16, 1104, 764], outline=(110, 40, 50), width=4)
    f_hdr = _load_font(30, bold=True)
    f_body = _load_font(26, bold=True)
    f_mrz = _load_font(25, bold=True)

    draw.text((50, 40), "TÜRKİYE CUMHURİYETİ   PASAPORT / PASSPORT", fill=(100, 25, 35), font=f_hdr)
    draw.text((50, 130), f"Ülke Kodu / Country Code: TUR    Pasaport No / Passport No: {passport_no}", fill=(15, 15, 15), font=f_body)
    draw.text((50, 200), f"Soyadı / Surname: {surname}", fill=(15, 15, 15), font=f_body)
    draw.text((50, 260), f"Adı / Given Name: {first_name}", fill=(15, 15, 15), font=f_body)
    draw.text((50, 320), "Uyruğu / Nationality: T.C. / TUR", fill=(15, 15, 15), font=f_body)
    draw.text((50, 380), "Veriliş Tarihi / Date of Issue: 10.02.2022", fill=(15, 15, 15), font=f_body)
    draw.text((50, 440), "Geçerlilik Tarihi / Date of Expiry: 10.02.2032", fill=(15, 15, 15), font=f_body)

    draw.rectangle([30, 560, 1090, 730], fill=(255, 255, 255), outline=(180, 180, 180), width=2)
    draw.text((45, 590), f"P<TUR{surname}<<{first_name}<<<<<<<<<<<<<<<<<<<<<", fill=(0, 0, 0), font=f_mrz)
    draw.text((45, 650), f"{passport_no}1TUR8804123M3202107<<<<<<<<<<<<<<04", fill=(0, 0, 0), font=f_mrz)
    return img


def make_driver_license_image(
    surname: str = "KAYA",
    first_name: str = "CAN",
    tc_no: Optional[str] = None,
) -> Image.Image:
    tc = tc_no or generate_valid_tc("345678912")
    img = Image.new("RGB", (1110, 700), (248, 240, 244))
    draw = ImageDraw.Draw(img)
    draw.rectangle([14, 14, 1096, 686], outline=(150, 70, 110), width=4)
    f_hdr = _load_font(30, bold=True)
    f_body = _load_font(25, bold=True)

    draw.text((45, 35), "TÜRKİYE CUMHURİYETİ SÜRÜCÜ BELGESİ", fill=(120, 30, 70), font=f_hdr)
    draw.text((45, 80), "DRIVING LICENCE", fill=(120, 30, 70), font=f_body)
    draw.text((340, 150), f"1. {surname}", fill=(10, 10, 10), font=f_body)
    draw.text((340, 200), f"2. {first_name}", fill=(10, 10, 10), font=f_body)
    draw.text((340, 250), "3. 05.08.1990 ANKARA", fill=(10, 10, 10), font=f_body)
    draw.text((340, 305), "4a. 12.06.2020   4b. 12.06.2030", fill=(10, 10, 10), font=f_body)
    draw.text((340, 355), "4c. ÇANKAYA NÜFUS MÜDÜRLÜĞÜ", fill=(10, 10, 10), font=f_body)
    draw.text((340, 405), f"4d. {tc}", fill=(10, 10, 10), font=f_body)
    draw.text((340, 470), "9. Sürücü Sınıfları: B, B1, M, F", fill=(10, 10, 10), font=f_body)
    return img


def make_other_document_image(kind: str = "invoice") -> Image.Image:
    img = Image.new("RGB", (1200, 1600), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 40, 1160, 1560], outline=(80, 80, 80), width=2)
    f_hdr = _load_font(34, bold=True)
    f_body = _load_font(26, bold=False)

    if kind == "invoice":
        lines = [
            "ELEKTRİK FATURA VE ÖDEME MAKBUZU",
            "Tarih: 15.11.2025",
            "Belge No: FTR-2025-994102",
            "Abone Adresi: Örnek Mah. Çiçek Sok. No:12 Ankara",
            "Sayın Müşterimiz, dönem tüketim bedeli aşağıdadır.",
            "Tüketim Bedeli: 420,00 TL",
            "KDV Tutarı: 84,00 TL",
            "Toplam Tutar: 504,00 TL",
            "Vergi Dairesi: Çankaya Vergi Müdürlüğü",
            "Ödeme Onay ve Barkod Bilgisi Mevcuttur.",
        ]
    elif kind == "student":
        lines = [
            "ÖRNEK ÜNİVERSİTESİ ÖĞRENCİ İŞLERİ MÜDÜRLÜĞÜ",
            "ÖĞRENCİ BELGESİ VE TRANSKRİPT EVRAKI",
            "Tarih: 02.10.2025",
            "Belge No: OGR-2025-44512",
            "Fakülte: Mühendislik Fakültesi",
            "Bölüm: Bilgisayar Mühendisliği",
            "Kayıt Durumu: Aktif Öğrenci",
            "İmza ve Onay: Öğrenci İşleri Daire Başkanlığı",
        ]
    else:
        lines = [
            "TİCARİ HİZMET SÖZLEŞMESİ",
            "Tarih: 20.09.2025",
            "Belge No: SZL-2025-1102",
            "Taraflar işbu sözleşme maddelerini karşılıklı kabul eder.",
            "Adres: Örnek Cad. No:5 İzmir",
            "Toplam Tutar: 12.500 TL + KDV",
            "İmza ve Onay Alanı",
        ]

    draw.text((85, 100), lines[0], fill=(15, 15, 15), font=f_hdr)
    y = 200
    for line in lines[1:]:
        draw.text((85, y), line, fill=(25, 25, 25), font=f_body)
        y += 85
    return img


def make_unknown_photo_image(variant: int = 0) -> Image.Image:
    """Belge olmayan rastgele sahne / renkli doğa / soyut görsel üretir."""
    w, h = 900, 650
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    if variant % 3 == 0:
        # Manzara benzeri gökyüzü + çimen gradyanı
        for y in range(h):
            if y < h // 2:
                arr[y, :] = [55, 140 + int(60 * y / (h // 2)), 230]
            else:
                arr[y, :] = [40, 145, 55]
        cv2.circle(arr, (700, 130), 65, (255, 220, 60), -1)
        pts = np.array([[100, 325], [320, 140], [540, 325]], np.int32)
        cv2.fillPoly(arr, [pts], (110, 95, 85))
    elif variant % 3 == 1:
        # Renkli geometrik obje sahnesi
        arr[:] = [35, 50, 90]
        cv2.circle(arr, (300, 320), 160, (220, 90, 40), -1)
        cv2.circle(arr, (580, 360), 130, (40, 180, 170), -1)
        cv2.rectangle(arr, (180, 80), (460, 210), (240, 200, 50), -1)
    else:
        # Düşük yapılı rastgele renkli doku
        rng = np.random.default_rng(100 + variant)
        small = rng.integers(30, 220, size=(32, 44, 3), dtype=np.uint8)
        arr = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
    return Image.fromarray(arr)


def make_unreadable_document_image(base_doc: Image.Image, mode: str = "blur") -> Image.Image:
    """Belge olduğu seçilebilen ancak okunamayacak derecede bozulmuş görsel üretir."""
    if mode == "blur":
        return apply_variation(base_doc, blur_radius=12.0)
    if mode == "low_res":
        tiny = base_doc.resize((160, 110), Image.Resampling.BILINEAR)
        return tiny
    if mode == "dark":
        return apply_variation(base_doc, brightness=0.10, blur_radius=4.0)
    return apply_variation(base_doc, blur_radius=10.0)


def image_to_pdf_bytes(images, add_text_layer: Optional[str] = None) -> bytes:
    """Bir veya birden fazla PIL görselini (isteğe bağlı metin katmanıyla) PDF baytına çevirir."""
    doc = pymupdf.open()
    for idx, img in enumerate(images):
        png_bytes = _to_png_bytes(img)
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=png_bytes)
        if add_text_layer and idx == 0:
            page.insert_text((36, 36), add_text_layer, fontsize=1, color=(1, 1, 1))
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def make_png_bytes(img: Image.Image) -> bytes:
    return _to_png_bytes(img)


def make_jpeg_bytes(img: Image.Image, quality: int = 88) -> bytes:
    return _to_jpeg_bytes(img, quality=quality)
