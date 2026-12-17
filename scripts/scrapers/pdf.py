"""İlan PDF'lerinden metin: önce PDF'in kendi metni, sayfalar görüntüyse Türkçe OCR.

OCR için tesseract (+ tur dil paketi) ve pdftoppm (poppler) gerekir; Actions'ta apt ile
kurulur. Yoksa taranmış PDF'ler "taranmis" olarak döner ve sonraki koşuya bırakılır.
"""
from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
from pathlib import Path

from .ag import istek
from .filtre import on_filtre

OCR_SAYFA = 10          # uzun ilanlarda ilk N sayfa yeterli
MIN_METIN = 200         # sayfa başına bundan kısa metin "taranmış" sayılır
# (Resmî Gazete'nin "resim" ilanlarında her sayfada yalnız gazete başlığı metin olarak durur)


# ---------------------------------------------------------------- PDF → metin
def pdf_metni(pdf: bytes) -> tuple[str, int]:
    """(metin, sayfa sayısı)"""
    from pypdf import PdfReader

    try:
        r = PdfReader(io.BytesIO(pdf))
        return "\n".join((p.extract_text() or "") for p in r.pages).strip(), len(r.pages)
    except Exception:
        return "", 1


def ocr_var() -> bool:
    return bool(shutil.which("tesseract") and shutil.which("pdftoppm"))


def ocr_metni(pdf: bytes) -> str:
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        (p / "ilan.pdf").write_bytes(pdf)
        subprocess.run(["pdftoppm", "-r", "200", "-l", str(OCR_SAYFA), "-gray", "-png",
                        str(p / "ilan.pdf"), str(p / "s")], check=True, capture_output=True, timeout=180)
        parcalar = []
        for png in sorted(p.glob("s*.png")):
            r = subprocess.run(["tesseract", str(png), "-", "-l", "tur"],
                               capture_output=True, text=True, timeout=120)
            parcalar.append(r.stdout)
        return "\n".join(parcalar).strip()


def ilani_incele(ozet: dict, ocr: bool) -> dict:
    """ozet["url"]deki PDF'i indirip ön filtreden geçirir; ozet'e sonuç alanlarını ekler."""
    pdf = istek(ozet["url"], zaman_asimi=60)
    if not pdf.startswith(b"%PDF"):
        return {**ozet, "on_filtre": "pdf_degil", "neden": f"PDF yerine {pdf[:40]!r}", "metin": "", "metin_kaynagi": "-"}
    (metin, sayfa), kaynak = pdf_metni(pdf), "pdf"
    if len(metin) < MIN_METIN * min(sayfa, OCR_SAYFA):
        if not ocr:
            return {**ozet, "on_filtre": "taranmis", "neden": "taranmış PDF, OCR yok", "metin": metin, "metin_kaynagi": "-"}
        metin, kaynak = ocr_metni(pdf), "ocr"
    durum, neden = on_filtre(metin) if metin else ("metin_yok", "PDF'ten metin çıkmadı")
    return {**ozet, "on_filtre": durum, "neden": neden, "metin": metin, "metin_kaynagi": kaynak,
            "pdf_boyut": len(pdf)}
