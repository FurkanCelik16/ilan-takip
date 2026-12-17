#!/usr/bin/env python3
"""Resmî Gazete "Çeşitli İlanlar" bölümündeki personel alım ilanlarını tarar.

Sayfa yapısı (2026-12-17'de incelendi, sayfalar Windows-1254):
  https://www.resmigazete.gov.tr/eskiler/YYYY/MM/YYYYMMDD.htm        -> günün fihristi;
      "c - Çeşitli İlânlar" linki main=...ilanlar/eskiilanlar/YYYY/MM/YYYYMMDD-4.htm
  .../YYYYMMDD-4.htm  -> her ilan için <a href="YYYYMMDD-4-N.pdf">Kurum adından:</a>
Her ilan bir PDF'tir; çoğu "resim" ilandır (görüntü), metin OCR ile çıkarılır.
Ön filtreden geçenler data/raw/resmi_gazete/<YYYYMMDD-4-N>.json olarak kaydedilir;
pipeline bunları PDF'in kendisiyle Gemini'ye gönderir. Bakılıp elenenler
data/raw/resmi_gazete/_gorulen.json'da tutulur.

Kullanım (repo kökünden):
    python -m scripts.scrapers.resmi_gazete --dry-run          # son 7 gün, yalnız rapor
    python -m scripts.scrapers.resmi_gazete --gun 14           # son 14 günü tara, kaydet
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .ag import istek
from .pdf import ilani_incele, ocr_var

SITE = "https://www.resmigazete.gov.tr"
ROOT = Path(__file__).resolve().parents[2]
CIKTI = ROOT / "data" / "raw" / "resmi_gazete"
GORULEN = CIKTI / "_gorulen.json"

PDF_LINK = re.compile(r'<a\s[^>]*href="([^"]+\.pdf)"[^>]*>(.*?)</a>', re.S | re.I)
CESITLI = re.compile(r'main=(\S+?ilanlar/eskiilanlar/\S+?\.htm)"[^>]*>(?:(?!</a>).)*?e.itli', re.S | re.I)


def bugun() -> date:
    return datetime.now(timezone(timedelta(hours=3))).date()


def sayfa(url: str, deneme: int = 3) -> str:
    # RG bazı yurt dışı IP'lere geç yanıt veriyor; zaman aşımını uzun tut
    return istek(url, deneme=deneme, zaman_asimi=60).decode("cp1254", "replace")


def temiz(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def kurum_adi(baslik: str) -> str:
    """'Samsun Üniversitesi Rektörlüğünden:' -> 'Samsun Üniversitesi Rektörlüğü'"""
    s = baslik.strip().rstrip(":").strip()
    if re.search(r"n(dan|den)$", s):
        return s[:-4]
    return re.sub(r"(dan|den|tan|ten)$", "", s)


def cesitli_ilanlar_url(gun: date) -> str | None:
    try:
        fihrist = sayfa(f"{SITE}/eskiler/{gun:%Y/%m/%Y%m%d}.htm", deneme=2)
    except Exception as e:
        # Fihrist açılmazsa bilinen adı dene: Çeşitli İlanlar her gün "-4" sayfası
        print(f"  ! {gun}: fihrist alınamadı ({e}); -4 sayfası doğrudan deneniyor", file=sys.stderr)
        return f"{SITE}/ilanlar/eskiilanlar/{gun:%Y/%m/%Y%m%d}-4.htm"
    m = CESITLI.search(fihrist)
    if not m:
        return None  # o gün ilan bölümü yok
    return m.group(1).replace("http://", "https://")


def gunun_ilanlari(gun: date) -> list[dict]:
    url = cesitli_ilanlar_url(gun)
    if not url:
        return []
    try:
        s = sayfa(url)
    except Exception as e:
        print(f"  ! {gun}: Çeşitli İlanlar alınamadı ({e}); sonraki koşuda yeniden denenecek", file=sys.stderr)
        return []
    dizin = url.rsplit("/", 1)[0]
    ilanlar = []
    for href, metin in PDF_LINK.findall(s):
        baslik = temiz(metin)
        if not baslik or href.endswith("filelist.xml"):
            continue
        kimlik = href.rsplit("/", 1)[-1].removesuffix(".pdf")
        ilanlar.append({
            "url": href if href.startswith("http") else f"{dizin}/{href}",
            "kaynak_id": kimlik,
            "baslik": baslik,
            "kurum": kurum_adi(baslik),
            "gazete_tarihi": gun.isoformat(),
        })
    return ilanlar


def ham_kayit(k: dict) -> dict:
    return {
        "kaynak": "resmi_gazete",
        "kaynak_id": k["kaynak_id"],
        "url": k["url"],
        "pdf_url": k["url"],
        "kurum": k["kurum"],
        "baslik": k["baslik"],
        "ilan_turu": "Resmî Gazete Çeşitli İlanlar",
        "basvuru_baslangic": None,
        "basvuru_bitis": None,
        "yayim_tarihi": k["gazete_tarihi"],
        "ilk_gorulme": bugun().isoformat(),
        "on_filtre": k["on_filtre"],
        "neden": k["neden"],
        "metin_kaynagi": k["metin_kaynagi"],
        "metin": k["metin"],
        "cekildi": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def calistir(dry_run: bool, gun_sayisi: int, yenile: bool) -> list[dict]:
    ocr = ocr_var()
    gorulen: dict = json.loads(GORULEN.read_text()) if GORULEN.exists() else {}
    sinir = (bugun() - timedelta(days=max(60, gun_sayisi + 7))).isoformat()
    gorulen = {k: v for k, v in gorulen.items() if v.get("gazete", "9999") >= sinir}

    liste = []
    for n in range(gun_sayisi):
        liste += gunun_ilanlari(bugun() - timedelta(days=n))
        time.sleep(0.3)
    yeni = [o for o in liste if yenile or (o["kaynak_id"] not in gorulen
                                           and not (CIKTI / f"{o['kaynak_id']}.json").exists())]
    print(f"Resmî Gazete: son {gun_sayisi} günde {len(liste)} çeşitli ilan, {len(yeni)} tanesi yeni"
          f" | OCR {'var' if ocr else 'YOK'}")
    sonuc = []
    for o in yeni:
        try:
            k = ilani_incele(o, ocr)
        except Exception as e:
            print(f"  ! {o['baslik']}: {e}", file=sys.stderr)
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
                                      "gazete": k["gazete_tarihi"]}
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
        for k in sorted(grup, key=lambda x: x["kaynak_id"]):
            print(f"  {k['kaynak_id']:<16} {k['kurum'][:55]:<55} [{k['metin_kaynagi']}] {k['neden'][:50]}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="dosya yazma, yalnız rapor ver")
    ap.add_argument("--gun", type=int, default=7, help="kaç günlük gazete taransın (varsayılan 7)")
    ap.add_argument("--yenile", action="store_true", help="daha önce bakılanları da yeniden incele")
    a = ap.parse_args()
    kayitlar = calistir(a.dry_run, a.gun, a.yenile)
    rapor(kayitlar)
    ilgili = [k for k in kayitlar if k["on_filtre"] in ("eslesti", "belirsiz")]
    print(f"\n{'[dry-run] ' if a.dry_run else ''}İlgili: {len(ilgili)} / incelenen {len(kayitlar)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
