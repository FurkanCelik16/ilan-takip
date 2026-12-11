#!/usr/bin/env python3
"""Kariyer Kapısı (kariyerkapisi.gov.tr) aktif kamu ilanlarını tarar.

Sitenin sayfaları ilanları JS ile şu API'den yükler (anahtarsız, herkese açık):
  POST https://api.kariyerkapisi.gov.tr/api/ilan/GetIseAlimPage            -> aktif ilan listesi
  POST https://api.kariyerkapisi.gov.tr/api/ilan/GetIlanPreviewPublic      -> ilan metni
  POST https://api.kariyerkapisi.gov.tr/api/altilan/GetAltIlanInfoByIlanIdPublic -> kalemler

NOT: API yurt dışı IP'lerden (GitHub Actions) bağlantı zaman aşımı veriyor; bu yüzden
Türkiye'deki bir makinede (Mac, launchd) çalıştırılır. Çıktı: data/raw/kariyer_kapisi/<guid>.json
Ayrıştırma (kategori, havuz, KPSS vb.) GitHub Actions'taki pipeline'da yapılır.

Kullanım (repo kökünden):
    python -m scripts.scrapers.kariyer_kapisi --dry-run   # yalnız rapor
    python -m scripts.scrapers.kariyer_kapisi             # yeni ilgili ilanları kaydet
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .ag import istek_json

API = "https://api.kariyerkapisi.gov.tr/api"
SITE = "https://kariyerkapisi.gov.tr"
HEADERS = {"Origin": SITE, "Referer": SITE + "/isealim"}
ROOT = Path(__file__).resolve().parents[2]
CIKTI = ROOT / "data" / "raw" / "kariyer_kapisi"


# ---------------------------------------------------------------- metin yardımcıları
def tr_kucuk(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def bbcode_temizle(s: str) -> str:
    s = re.sub(r"\[\*\]", "\n• ", s or "")
    s = re.sub(r"\[/?[a-zA-Z]+(?:=[^\]]*)?\]", "", s)
    s = s.replace("\xa0", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n\n", s)
    return s.strip()


# ---------------------------------------------------------------- ön filtre
# Bilgisayar Mühendisliği (ve adı geçen yakın programlar) açıkça sayılmış mı?
BM_ACIK = re.compile(
    r"bilgisayar\s+(?:bilimleri\s+|bilimi\s+(?:ve\s+)?|ve\s+(?:yazılım|enformatik|bilişim)\s+)?mühendisliğ"
    r"|kontrol\s+ve\s+bilgisayar\s+mühendisliğ|yazılım\s+mühendisliğ"
    # "Bilgisayar, Adli Bilişim, Yazılım ve Yapay Zekâ Mühendisliği" gibi listeler
    r"|bilgisayar\s*(?:,|ve)\s[^.;:]{0,80}?mühendislik(?:ler)?(?:i|leri)?\b"
)
# Bilgisayar Müh. adı geçmese de başvurulabilir olabilir (LLM/insan teyidi gerekir)
GENIS = re.compile(
    r"(?:tüm|bütün|herhangi\s+bir)\s+(?:lisans|dört\s+yıllık|mühendislik|fakülte)"
    r"|mühendislik\s+fakülte|tüm\s+mühendislik|bilişim\s+sistemleri|bilgi\s+işlem"
    r"|yazılım|programcı|çözümleyici|siber|yapay\s+zek|veri\s+bilim|bilişim\s+personeli"
)
ALT_DUZEY = re.compile(r"ön\s?lisans|ortaöğretim|lise\s+(?:ve\s+dengi|mezun)")
# İlanlar lisansı çoğu zaman "lisans" demeden anlatıyor: "...fakültelerinden / bölümlerinden mezun"
LISANS_IZI = re.compile(r"(?<!ön )(?<!ön)lisans|fakülte|mühendisliğ|dört\s+yıllık|yükseköğretim\s+kurumlarının")


def on_filtre(metin: str) -> tuple[str, str]:
    """('eslesti' | 'belirsiz' | 'elendi', neden)"""
    t = tr_kucuk(metin)
    m = BM_ACIK.search(t)
    if m:
        return "eslesti", f"'{m.group(0)[:50]}' geçiyor"
    if ALT_DUZEY.search(t) and not LISANS_IZI.search(t):
        return "elendi", "yalnız ön lisans / ortaöğretim"
    m = GENIS.search(t)
    if m:
        return "belirsiz", f"'{m.group(0)}' geçiyor, Bilgisayar Müh. adı yok"
    return "elendi", "bilgisayar/bilişim ile ilgili bölüm yok"


# ---------------------------------------------------------------- API
def ilan_listesi() -> list[dict]:
    veri = istek_json(f"{API}/ilan/GetIseAlimPage", headers=HEADERS,
                      json_govde={"krM_ID": 0, "searchText": "", "il": "0", "ilanTuru": "0"})
    return veri.get("searchIlan") or []


def ilan_detay(guid: str) -> tuple[dict, list[dict]]:
    govde = {"ilanGuid": guid}
    onizleme = istek_json(f"{API}/ilan/GetIlanPreviewPublic", headers=HEADERS, json_govde=govde) or {}
    time.sleep(0.4)
    kalemler = istek_json(f"{API}/altilan/GetAltIlanInfoByIlanIdPublic", headers=HEADERS, json_govde=govde) or []
    return onizleme, kalemler


def ilani_isle(ozet: dict) -> dict:
    guid = ozet["guid"]
    onizleme, alt = ilan_detay(guid)
    ana_metin = bbcode_temizle(onizleme.get("ilanMetni", ""))

    kalemler = []
    for a in alt:
        metin = bbcode_temizle(a.get("ilanMetni", ""))
        bakilan = f"{a.get('unvan', '')}\n{a.get('ilanBaslik', '')}\n{metin}"
        if len(metin) < 200:  # kalemde şart yazmıyorsa ilanın ana metnine bak
            bakilan += "\n" + ana_metin
        sonuc, neden = on_filtre(bakilan)
        kalemler.append({
            "unvan": (a.get("unvan") or "").strip(),
            "baslik": (a.get("ilanBaslik") or "").strip(),
            "metin": metin,
            "kontenjan": [{"il": (k.get("il") or "").strip(), "adet": k.get("kontenjan")}
                          for k in a.get("kontenjanList") or []],
            "degerlendirme": [d.get("asamaAdi") for d in a.get("degerlemeAsamaList") or []],
            "on_filtre": sonuc,
            "neden": neden,
        })
    if not alt:  # kalemsiz ilan (ör. dış başvuru linkli): ana metni tek kalem say
        if ana_metin:
            sonuc, neden = on_filtre(ana_metin)
        else:
            sonuc, neden = "metin_yok", "ilan metni Kariyer Kapısı'nda yok, dış başvuru linki"
        kalemler.append({"unvan": "", "baslik": ozet.get("ilanBaslik", ""), "metin": "",
                         "kontenjan": [], "degerlendirme": [], "on_filtre": sonuc,
                         "neden": neden + " (kalem yok, ana metin)"})

    sonuclar = {k["on_filtre"] for k in kalemler}
    genel = next((d for d in ("eslesti", "belirsiz", "metin_yok") if d in sonuclar), "elendi")
    return {
        "kaynak": "kariyer_kapisi",
        "kaynak_id": guid,
        "url": f"{SITE}/IlanDetay?i={guid}",
        "basvuru_linki": ozet.get("basvuruLinki") or onizleme.get("basvuruLinki") or None,
        "ilan_no": onizleme.get("ilN_NO"),
        "kurum": (ozet.get("kurumAdi") or "").strip(),
        "birim": (ozet.get("birimAdi") or "").strip(),
        "baslik": (ozet.get("ilanBaslik") or "").strip(),
        "ilan_turu": ozet.get("ilanTuru"),
        "basvuru_baslangic": ozet.get("basTarih"),
        "basvuru_bitis": ozet.get("bitTarih"),
        "yayim_tarihi": ozet.get("onayDate"),
        "ana_metin": ana_metin,
        "on_filtre": genel,
        "kalemler": [k for k in kalemler if k["on_filtre"] != "elendi"] if genel != "elendi" else kalemler,
        "elenen_kalem_sayisi": sum(k["on_filtre"] == "elendi" for k in kalemler),
        "cekildi": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


# ---------------------------------------------------------------- ana akış
def calistir(dry_run: bool, yenile: bool) -> list[dict]:
    liste = ilan_listesi()
    print(f"Kariyer Kapısı: {len(liste)} aktif ilan")
    CIKTI.mkdir(parents=True, exist_ok=True)
    sonuc = []
    for ozet in liste:
        hedef = CIKTI / f"{ozet['guid']}.json"
        if hedef.exists() and not yenile and not dry_run:
            continue  # daha önce kaydedildi
        try:
            kayit = ilani_isle(ozet)
        except Exception as e:  # tek ilan hatası taramayı durdurmasın
            print(f"  ! {ozet.get('kurumAdi')}: {e}", file=sys.stderr)
            continue
        sonuc.append(kayit)
        if not dry_run and kayit["on_filtre"] in ("eslesti", "belirsiz"):
            hedef.write_text(json.dumps(kayit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        time.sleep(0.4)
    return sonuc


def rapor(kayitlar: list[dict]) -> None:
    isaret = {"eslesti": "✓", "belirsiz": "?", "metin_yok": "…", "elendi": "✗"}
    for durum in ("eslesti", "belirsiz", "metin_yok", "elendi"):
        grup = [k for k in kayitlar if k["on_filtre"] == durum]
        print(f"\n{isaret[durum]} {durum.upper()} ({len(grup)})")
        for k in sorted(grup, key=lambda x: x["basvuru_bitis"] or ""):
            print(f"  {k['basvuru_bitis'][:10]}  {k['kurum'][:40]:<40} {k['baslik'][len(k['kurum']):][:60].strip(' -')}")
            if durum in ("eslesti", "belirsiz"):
                for kl in k["kalemler"]:
                    adet = sum(int(x["adet"] or 0) for x in kl["kontenjan"])
                    print(f"      {isaret[kl['on_filtre']]} {kl['unvan'][:35]:<35} adet={adet:<3} {kl['neden']}")
            else:
                print(f"      ({k['kalemler'][0]['neden'] if k['kalemler'] else 'kalem yok'})")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="dosya yazma, yalnız rapor ver")
    ap.add_argument("--yenile", action="store_true", help="kayıtlı ilanları da yeniden çek")
    a = ap.parse_args()
    kayitlar = calistir(a.dry_run, a.yenile)
    rapor(kayitlar)
    yeni = [k for k in kayitlar if k["on_filtre"] in ("eslesti", "belirsiz")]
    print(f"\n{'[dry-run] ' if a.dry_run else ''}İlgili: {len(yeni)} ilan"
          + ("" if a.dry_run else f" → {CIKTI.relative_to(ROOT)}/"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
