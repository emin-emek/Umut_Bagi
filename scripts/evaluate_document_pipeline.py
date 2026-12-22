"""
Otomatik Belge Tanıma ve Yerel OCR Değerlendirme Betiği.

Tamamen sentetik ve anonimleştirilmiş görseller/PDF'ler üzerinde:
  - Belge Sınıflandırma: Accuracy, Precision, Recall, F1-score, Confusion Matrix
  - OCR: Character Error Rate (CER), Word Error Rate (WER),
         T.C. Kimlik No, Tarih ve İsim çıkarma başarı oranları
gerçek olarak ölçülür ve raporlanır.
"""
import json
import os
import sys
import time
from typing import Dict, List, Tuple

from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.services.documents.classifier import (
    DOCUMENT_CLASSES,
    HybridDocumentClassifier,
    normalize_for_matching,
)
from app.services.documents.consistency import levenshtein_distance
from app.services.documents.extractors import extract_fields_for_class
from app.services.documents.ocr_engine import PaddleOCREngine, TesseractOCREngine
from app.services.documents.preprocessing import load_and_preprocess_document
from tests.synthetic_docs import (
    apply_variation,
    generate_valid_tc,
    image_to_pdf_bytes,
    make_disability_report_image,
    make_driver_license_image,
    make_jpeg_bytes,
    make_other_document_image,
    make_passport_image,
    make_png_bytes,
    make_tc_id_back_image,
    make_tc_id_front_image,
    make_unknown_photo_image,
    make_unreadable_document_image,
)


def compute_cer(reference: str, hypothesis: str) -> float:
    ref = normalize_for_matching(reference)
    hyp = normalize_for_matching(hypothesis)
    if not ref:
        return 0.0
    return levenshtein_distance(ref, hyp) / max(1, len(ref))


def compute_wer(reference: str, hypothesis: str) -> float:
    ref_words = normalize_for_matching(reference).split()
    hyp_words = normalize_for_matching(hypothesis).split()
    if not ref_words:
        return 0.0
    # Kelime düzeyinde Levenshtein
    prev = list(range(len(hyp_words) + 1))
    for i, rw in enumerate(ref_words, start=1):
        curr = [i]
        for j, hw in enumerate(hyp_words, start=1):
            cost = 0 if rw == hw else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1] / max(1, len(ref_words))


def build_synthetic_dataset() -> List[Dict]:
    """8 sınıf için farklı ışık, açı, format ve kalite varyasyonları içeren sentetik test kümesi."""
    samples: List[Dict] = []

    people = [
        (generate_valid_tc("123456789"), "AYŞE", "DEMİR", "14.05.1992", "920514"),
        (generate_valid_tc("234567891"), "MEHMET", "YILMAZ", "22.11.1985", "851122"),
        (generate_valid_tc("345678912"), "ZEYNEP", "KAYA", "03.07.1998", "980703"),
        (generate_valid_tc("456789123"), "ÖMER", "ÇELİK", "19.01.1979", "790119"),
        (generate_valid_tc("567891234"), "GÜLSÜM", "ŞAHİN", "09.09.1990", "900909"),
    ]

    # 1. TC_ID_FRONT (5 örnek: temiz, hafif eğik, düşük parlaklık, JPEG, hafif gürültü)
    front_vars = [
        {},
        {"rotate_deg": 2.5},
        {"brightness": 0.85},
        {"add_noise": 6.0},
        {"rotate_deg": -2.0, "brightness": 1.05},
    ]
    for idx, ((tc, fn, sn, bd, _), var) in enumerate(zip(people, front_vars)):
        img = apply_variation(make_tc_id_front_image(tc, fn, sn, bd), **var)
        raw = make_jpeg_bytes(img) if idx % 2 else make_png_bytes(img)
        samples.append(
            {
                "id": f"tc_front_{idx}",
                "true_class": "TC_ID_FRONT",
                "raw_bytes": raw,
                "is_pdf": False,
                "expected_tc": tc,
                "expected_name": f"{fn} {sn}",
                "expected_date": bd,
                "ref_text": f"TÜRKİYE CUMHURİYETİ KİMLİK KARTI {tc} {sn} {fn} {bd}",
            }
        )

    # 2. TC_ID_BACK (5 örnek)
    back_vars = [{}, {"rotate_deg": -2.0}, {"brightness": 0.88}, {"add_noise": 5.0}, {}]
    for idx, ((tc, fn, sn, bd, yymmdd), var) in enumerate(zip(people, back_vars)):
        mrz_fn = normalize_for_matching(fn).upper()
        mrz_sn = normalize_for_matching(sn).upper()
        img = apply_variation(make_tc_id_back_image(tc, mrz_fn, mrz_sn, yymmdd), **var)
        raw = make_png_bytes(img)
        samples.append(
            {
                "id": f"tc_back_{idx}",
                "true_class": "TC_ID_BACK",
                "raw_bytes": raw,
                "is_pdf": False,
                "expected_tc": tc,
                "expected_name": f"{mrz_fn} {mrz_sn}",
                "expected_date": bd,
                "ref_text": f"Anne Adı FATMA Baba Adı AHMET T.C. İÇİŞLERİ BAKANLIĞI {tc}",
            }
        )

    # 3. DISABILITY_REPORT (5 örnek: PNG, JPEG, taranmış PDF, hafif eğik)
    for idx, (tc, fn, sn, bd, _) in enumerate(people):
        full_name = f"{fn} {sn}"
        rdate = f"1{idx + 1}.04.2025"
        rno = f"ER-2025-100{idx}"
        img = make_disability_report_image(
            tc_no=tc,
            full_name=full_name,
            birth_date=bd,
            report_date=rdate,
            report_number=rno,
            disability_rate=f"%{45 + idx * 10}",
            validity_period="Sürekli" if idx % 2 == 0 else "2 Yıl",
        )
        if idx == 1:
            img = apply_variation(img, rotate_deg=1.5)
        is_pdf = idx >= 3
        raw = image_to_pdf_bytes([img]) if is_pdf else make_png_bytes(img)
        samples.append(
            {
                "id": f"report_{idx}",
                "true_class": "DISABILITY_REPORT",
                "raw_bytes": raw,
                "is_pdf": is_pdf,
                "expected_tc": tc,
                "expected_name": full_name,
                "expected_date": rdate,
                "ref_text": f"ENGELLİ SAĞLIK KURULU RAPORU {tc} {full_name} {rno} {rdate}",
            }
        )

    # 4. PASSPORT (4 örnek)
    for idx in range(4):
        img = apply_variation(
            make_passport_image(surname=f"ORNEK{idx}", first_name="DENIZ"),
            rotate_deg=(1.5 if idx == 1 else 0.0),
            brightness=(0.9 if idx == 2 else 1.0),
        )
        samples.append(
            {
                "id": f"passport_{idx}",
                "true_class": "PASSPORT",
                "raw_bytes": make_png_bytes(img),
                "is_pdf": False,
            }
        )

    # 5. DRIVER_LICENSE (4 örnek)
    for idx in range(4):
        img = apply_variation(
            make_driver_license_image(surname="ARSLAN", first_name="EMRE"),
            rotate_deg=(-1.5 if idx == 1 else 0.0),
            brightness=(0.9 if idx == 2 else 1.0),
        )
        samples.append(
            {
                "id": f"driver_{idx}",
                "true_class": "DRIVER_LICENSE",
                "raw_bytes": make_png_bytes(img),
                "is_pdf": False,
            }
        )

    # 6. OTHER_DOCUMENT (4 örnek: fatura, öğrenci belgesi, sözleşme)
    for idx, kind in enumerate(["invoice", "student", "contract", "invoice"]):
        img = apply_variation(make_other_document_image(kind=kind), brightness=(0.92 if idx == 3 else 1.0))
        samples.append(
            {
                "id": f"other_{idx}",
                "true_class": "OTHER_DOCUMENT",
                "raw_bytes": make_png_bytes(img),
                "is_pdf": False,
            }
        )

    # 7. UNKNOWN (4 örnek: doğa, geometrik sahne, soyut doku)
    for idx in range(4):
        img = make_unknown_photo_image(variant=idx)
        samples.append(
            {
                "id": f"unknown_{idx}",
                "true_class": "UNKNOWN",
                "raw_bytes": make_jpeg_bytes(img),
                "is_pdf": False,
            }
        )

    # 8. UNREADABLE (4 örnek: aşırı bulanık kimlik, düşük çözünürlüklü kimlik, karanlık/bulanık rapor)
    base_front = make_tc_id_front_image(people[0][0])
    base_rep = make_disability_report_image(people[0][0])
    unreadable_imgs = [
        make_unreadable_document_image(base_front, mode="blur"),
        make_unreadable_document_image(base_front, mode="low_res"),
        make_unreadable_document_image(base_rep, mode="blur"),
        make_unreadable_document_image(base_rep, mode="dark"),
    ]
    for idx, img in enumerate(unreadable_imgs):
        samples.append(
            {
                "id": f"unreadable_{idx}",
                "true_class": "UNREADABLE",
                "raw_bytes": make_png_bytes(img),
                "is_pdf": False,
            }
        )

    return samples


def run_evaluation() -> Dict:
    engine = TesseractOCREngine(language="tur+eng")
    paddle_available = PaddleOCREngine().is_available()
    classifier = HybridDocumentClassifier()
    dataset = build_synthetic_dataset()

    y_true: List[str] = []
    y_pred: List[str] = []
    cer_values: List[float] = []
    wer_values: List[float] = []

    tc_total, tc_hits = 0, 0
    name_total, name_hits = 0, 0
    date_total, date_hits = 0, 0
    misclassified: List[Dict] = []

    t0 = time.perf_counter()
    for sample in dataset:
        pages = load_and_preprocess_document(sample["raw_bytes"], is_pdf=sample["is_pdf"])
        ocr = engine.recognize_pages(pages)
        clf = classifier.classify(pages=pages, ocr_result=ocr, is_pdf=sample["is_pdf"])

        y_true.append(sample["true_class"])
        y_pred.append(clf.predicted_class)
        if clf.predicted_class != sample["true_class"]:
            misclassified.append(
                {
                    "id": sample["id"],
                    "true": sample["true_class"],
                    "pred": clf.predicted_class,
                    "conf": clf.confidence,
                    "reasons": clf.reasons,
                }
            )

        if sample["true_class"] == "DISABILITY_REPORT":  # Kimlik belgelerinden alan çıkarılmaz
            extracted = extract_fields_for_class(sample["true_class"], ocr)
            fields = extracted.get("fields") or {}

            # Alan düzeyi CER/WER (T.C., Ad Soyad ve Tarih birleşik referans vs çıkarılan)
            date_key = "report_date"
            ref_fields_str = f"{sample['expected_tc']} {sample['expected_name']} {sample['expected_date']}"
            got_fields_str = " ".join(
                str((fields.get(k) or {}).get("value") or "")
                for k in ("tc_no", "full_name", date_key)
            ).strip()
            cer_values.append(compute_cer(ref_fields_str, got_fields_str))
            wer_values.append(compute_wer(ref_fields_str, got_fields_str))

            tc_total += 1
            if (fields.get("tc_no") or {}).get("value") == sample["expected_tc"]:
                tc_hits += 1

            name_total += 1
            got_name = normalize_for_matching((fields.get("full_name") or {}).get("value") or "")
            exp_name = normalize_for_matching(sample["expected_name"])
            if got_name == exp_name:
                name_hits += 1

            date_total += 1
            if (fields.get(date_key) or {}).get("value") == sample["expected_date"]:
                date_hits += 1

    elapsed = round(time.perf_counter() - t0, 2)
    labels = list(DOCUMENT_CLASSES)
    cm = confusion_matrix(y_true, y_pred, labels=labels)

    metrics = {
        "engine": engine.name,
        "turkish_data_loaded": engine.has_turkish_data(),
        "paddleocr_installed": paddle_available,
        "sample_count": len(dataset),
        "elapsed_seconds": elapsed,
        "classification": {
            "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
            "macro_precision": round(float(precision_score(y_true, y_pred, average="macro", zero_division=0)), 4),
            "macro_recall": round(float(recall_score(y_true, y_pred, average="macro", zero_division=0)), 4),
            "macro_f1": round(float(f1_score(y_true, y_pred, average="macro", zero_division=0)), 4),
            "labels": labels,
            "confusion_matrix": cm.tolist(),
            "report": classification_report(y_true, y_pred, labels=labels, zero_division=0),
            "misclassified": misclassified,
        },
        "ocr_and_extraction": {
            "mean_cer": round(sum(cer_values) / max(1, len(cer_values)), 4),
            "mean_wer": round(sum(wer_values) / max(1, len(wer_values)), 4),
            "tc_extraction_rate": round(tc_hits / max(1, tc_total), 4),
            "tc_hits": f"{tc_hits}/{tc_total}",
            "name_extraction_rate": round(name_hits / max(1, name_total), 4),
            "name_hits": f"{name_hits}/{name_total}",
            "date_extraction_rate": round(date_hits / max(1, date_total), 4),
            "date_hits": f"{date_hits}/{date_total}",
        },
    }
    return metrics


if __name__ == "__main__":
    results = run_evaluation()
    print("=== UMUT BAĞI BELGE TANIMA & OCR SENTETİK DEĞERLENDİRME ===")
    print(f"Motor: {results['engine']} | Türkçe veri: {results['turkish_data_loaded']} | PaddleOCR kurulu: {results['paddleocr_installed']}")
    print(f"Toplam örnek: {results['sample_count']} | Süre: {results['elapsed_seconds']}s")
    print("\n--- Sınıflandırma Metrikleri ---")
    c = results["classification"]
    print(f"Accuracy: {c['accuracy']} | Macro Precision: {c['macro_precision']} | Macro Recall: {c['macro_recall']} | Macro F1: {c['macro_f1']}")
    print(c["report"])
    if c["misclassified"]:
        print("Hatalı sınıflandırmalar:", json.dumps(c["misclassified"], ensure_ascii=False, indent=2))
    print("\n--- OCR ve Alan Çıkarma Metrikleri ---")
    o = results["ocr_and_extraction"]
    print(json.dumps(o, ensure_ascii=False, indent=2))
