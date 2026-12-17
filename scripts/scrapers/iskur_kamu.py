#!/usr/bin/env python3
"""İŞKUR "Kurum Dışı Kamu İşçi Alım" ve "Kamu Memur Alım" ilanlarını tarar.

Sayfa yapısı (2026-12-17'de incelendi):
  https://www.iskur.gov.tr/ilanlar/<liste>/                 -> il açılır listesi, ilanı olan iller "(n)" ile
  https://www.iskur.gov.tr/ilanlar/<liste>/?idId=<slug>&il=<Ad> -> o ilin tablosu:
      <tr class="clickable-row" data-file-url="/medya/<kod>/<dosya>.pdf"> son tarih | kurum | PDF
Her ilan bir PDF'tir; çoğu taranmış görüntüdür. Metin önce PDF'ten çıkarılır, çıkmazsa
OCR (tesseract + pdftoppm, Actions'ta apt ile kurulur) yapılır, sonra ön filtreden geçer.
Yalnız ilgili görünenler data/raw/iskur/<kod>.json olarak kaydedilir; pipeline bunları
PDF'in kendisiyle birlikte Gemini'ye gönderir.

Bakılıp elenen ilanlar data/raw/iskur/_gorulen.json'da tutulur, her gün yeniden indirilmez.

Kullanım (repo kökünden):
    python -m scripts.scrapers.iskur_kamu --dry-run   # yalnız rapor
    python -m scripts.scrapers.iskur_kamu             # yeni ilgili ilanları kaydet
"""
from __future__ import annotations

import argparse
import html
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .ag import istek
from .filtre import on_filtre

SITE = "https://www.iskur.gov.tr"
LISTELER = {
    "kurumdisi-kamu-isci-alim-ilanlari": "Kurum dışı kamu işçi alımı",
    "kamu-memur-alim-ilanlari": "Kamu memur alımı",
}
ROOT = Path(__file__).resolve().parents[2]
CIKTI = ROOT / "data" / "raw" / "iskur"
GORULEN = CIKTI / "_gorulen.json"
OCR_SAYFA = 10          # uzun ilanlarda ilk N sayfa yeterli (ilan formu baştadır)
MIN_METIN = 200         # sayfa başına bundan kısa metin "taranmış" sayılır
# (Resmî Gazete'nin "resim" ilanlarında her sayfada yalnız gazete başlığı metin olarak durur)

SATIR = re.compile(r'<tr class="clickable-row"(.*?)</tr>', re.S)
IL_SECENEK = re.compile(r'<option value="([^"]+)" data-id="([^"]+)"[^>]*>\s*[^<(]*\((\d+)\)')


def temiz(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def pdf_url(yol: str) -> str:
    """Sitedeki yol HTML varlıklı ve Türkçe karakterli; Word'deki linklerle aynı biçime getir."""
    return SITE + urllib.parse.quote(html.unescape(yol).split("#")[0])


def medya_kodu(url: str) -> str:
    m = re.search(r"/medya/([a-z0-9]+)/", url)
    return m.group(1) if m else re.sub(r"\W+", "-", url)[-40:]


# ---------------------------------------------------------------- liste
def ilanlari_listele() -> list[dict]:
    ilanlar: dict[str, dict] = {}
    for liste, liste_adi in LISTELER.items():
        ana = istek(f"{SITE}/ilanlar/{liste}/").decode("utf-8", "replace")
        iller = [(html.unescape(ad), slug) for ad, slug, n in IL_SECENEK.findall(ana) if int(n) > 0]
        for il, slug in iller:
            q = urllib.parse.urlencode({"idId": slug, "il": il})
            s = istek(f"{SITE}/ilanlar/{liste}/?{q}").decode("utf-8", "replace")
            for satir in SATIR.findall(s):
                yol = re.search(r'data-file-url="([^"]*)"', satir)
                hucre = [temiz(h) for h in re.findall(r"<td.*?</td>", satir, re.S)]
                if not yol or not yol.group(1) or len(hucre) < 2:
                    continue
                url = pdf_url(yol.group(1))
                tarih = re.match(r"(\d\d)\.(\d\d)\.(\d{4})(?:\s+(\d\d:\d\d))?", hucre[0])
                kayit = ilanlar.setdefault(url, {
                    "url": url,
                    "kaynak_id": medya_kodu(url),
                    "kurum": hucre[1],
                    "liste": liste_adi,
                    "iller": [],
                    "basvuru_bitis": f"{tarih[3]}-{tarih[2]}-{tarih[1]}" if tarih else None,
                    "bitis_saati": tarih[4] if tarih else None,
                })
                if il not in kayit["iller"]:
                    kayit["iller"].append(il)
            time.sleep(0.3)
    return list(ilanlar.values())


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


# ---------------------------------------------------------------- ana akış
def bugun() -> str:
    return datetime.now(timezone(timedelta(hours=3))).date().isoformat()


def ham_kayit(k: dict) -> dict:
    return {
        "kaynak": "iskur",
        "kaynak_id": k["kaynak_id"],
        "url": k["url"],
        "pdf_url": k["url"],
        "kurum": k["kurum"],
        "baslik": f"{k['kurum']} - {k['liste']}",
        "ilan_turu": k["liste"],
        "iller": k["iller"],
        "basvuru_baslangic": None,
        "basvuru_bitis": k["basvuru_bitis"],
        "bitis_saati": k["bitis_saati"],
        "yayim_tarihi": None,
        "ilk_gorulme": bugun(),
        "on_filtre": k["on_filtre"],
        "neden": k["neden"],
        "metin_kaynagi": k["metin_kaynagi"],
        "metin": k["metin"],
        "cekildi": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def calistir(dry_run: bool, yenile: bool, limit: int | None) -> list[dict]:
    ocr = ocr_var()
    liste = ilanlari_listele()
    gorulen: dict = json.loads(GORULEN.read_text()) if GORULEN.exists() else {}
    # Süresi bir aydan uzun süre önce dolanları unut (dosya büyümesin)
    sinir = (date.fromisoformat(bugun()) - timedelta(days=30)).isoformat()
    gorulen = {k: v for k, v in gorulen.items() if (v.get("bitis") or "9999") >= sinir}

    yeni = [o for o in liste if yenile or (o["kaynak_id"] not in gorulen
                                           and not (CIKTI / f"{o['kaynak_id']}.json").exists())]
    print(f"İŞKUR: {len(liste)} ilan, {len(yeni)} tanesi yeni | OCR {'var' if ocr else 'YOK'}")
    if limit:
        yeni = yeni[:limit]
    sonuc = []
    for o in yeni:
        try:
            k = ilani_incele(o, ocr)
        except Exception as e:
            print(f"  ! {o['kurum']}: {e}", file=sys.stderr)
            continue
        sonuc.append(k)
        if dry_run:
            continue
        if k["on_filtre"] in ("eslesti", "belirsiz"):
            CIKTI.mkdir(parents=True, exist_ok=True)
            (CIKTI / f"{k['kaynak_id']}.json").write_text(
                json.dumps(ham_kayit(k), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        elif k["on_filtre"] != "taranmis":  # OCR'siz ortamda bakılamayanlar sonraki koşuya kalsın
            gorulen[k["kaynak_id"]] = {"durum": k["on_filtre"], "kurum": k["kurum"][:60],
                                      "bitis": k["basvuru_bitis"], "bakildi": bugun()}
        time.sleep(0.3)
    if not dry_run:
        CIKTI.mkdir(parents=True, exist_ok=True)
        GORULEN.write_text(json.dumps(dict(sorted(gorulen.items())), ensure_ascii=False, indent=1) + "\n",
                           encoding="utf-8")
    return sonuc


def rapor(kayitlar: list[dict]) -> None:
    isaret = {"eslesti": "✓", "belirsiz": "?", "taranmis": "…", "metin_yok": "…", "pdf_degil": "!", "elendi": "✗"}
    for durum in isaret:
        grup = [k for k in kayitlar if k["on_filtre"] == durum]
        if not grup:
            continue
        print(f"\n{isaret[durum]} {durum.upper()} ({len(grup)})")
        for k in sorted(grup, key=lambda x: x["basvuru_bitis"] or ""):
            dosya = urllib.parse.unquote(k["url"].rsplit("/", 1)[-1])[:30]
            print(f"  {k['basvuru_bitis']}  {k['kurum'][:38]:<38} {dosya:<30} [{k['metin_kaynagi']}] {k['neden'][:50]}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="dosya yazma, yalnız rapor ver")
    ap.add_argument("--yenile", action="store_true", help="daha önce bakılanları da yeniden incele")
    ap.add_argument("--limit", type=int, help="en fazla N yeni ilan incele")
    a = ap.parse_args()
    kayitlar = calistir(a.dry_run, a.yenile, a.limit)
    rapor(kayitlar)
    ilgili = [k for k in kayitlar if k["on_filtre"] in ("eslesti", "belirsiz")]
    print(f"\n{'[dry-run] ' if a.dry_run else ''}İlgili: {len(ilgili)} / incelenen {len(kayitlar)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
