#!/usr/bin/env python3
"""Ham ilanları işleyip ilanlar.json'u günceller.

Akış: data/raw/<kaynak>/*.json → (URL ile hızlı tekrar kontrolü) → Gemini ayrıştırma
→ tekrar kontrolü (dedup) → yeni ilan ekle ya da mevcut kayda kaynak linki ekle.
İşlenen ham kayıtlar data/islenen.json'da tutulur; bir kez işlenen tekrar Gemini'ye gitmez.

Kariyer Kapısı ham kayıtları Mac'te üretilir (bkz. scripts/mac/). İŞKUR ham kayıtlarını
ve Resmî Gazete ham kayıtlarını Actions, pipeline'dan hemen önce scripts.scrapers.iskur_kamu
ve scripts.scrapers.resmi_gazete ile üretir; bu ilanlar PDF'in kendisiyle Gemini'ye gider.

Kullanım (repo kökünden):
    python -m scripts.update_pipeline --dry-run          # hiçbir dosyaya yazmaz
    python -m scripts.update_pipeline                     # ilanlar.json + web kopyasını günceller
    python -m scripts.update_pipeline --dry-run --limit 3
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import dedup
from .llm_parser import GeminiAyristirici, IlanCikti, iskur_istem_metni, kk_istem_metni, rg_istem_metni
from .scrapers.ag import istek
from .ortak import (HAM, ISLENEN, ROOT, VERI, WEB_KOPYA, alt_kategori_adi, bugun, ilan_id,
                    oku_json, vakif_universitesi, yaz_json)

ISTEM_METNI = {"kariyer_kapisi": kk_istem_metni, "iskur": iskur_istem_metni, "resmi_gazete": rg_istem_metni}
ETIKET = {"kariyer_kapisi": "Kariyer Kapısı", "iskur": "İŞKUR", "resmi_gazete": "Resmî Gazete"}


def ham_kayitlar() -> list[tuple[str, Path, dict]]:
    out = []
    for yol in sorted(HAM.glob("*/[!_]*.json")):  # _gorulen.json gibi yardımcı dosyalar hariç
        ham = oku_json(yol, None)
        if ham and ham.get("on_filtre") in ("eslesti", "belirsiz"):
            out.append((f"{ham['kaynak']}:{ham['kaynak_id']}", yol, ham))
    return out


def kaynaklar(ham: dict) -> list[dict]:
    k = [{"etiket": ETIKET.get(ham["kaynak"], ham["kaynak"]), "url": ham["url"]}]
    if ham.get("basvuru_linki") and ham["basvuru_linki"] != ham["url"]:
        k.append({"etiket": "Başvuru sayfası", "url": ham["basvuru_linki"]})
    return k


def ham_ozeti(ham: dict) -> dict:
    """Gemini'den önce tekrar kontrolü için ham veriden asgari kayıt."""
    t = lambda s: (s or "")[:10] or None
    return {"kurum": ham["kurum"], "unvan": ham["baslik"], "kaynaklar": kaynaklar(ham),
            "yayim_tarihi": t(ham.get("yayim_tarihi")), "basvuru_baslangic": t(ham.get("basvuru_baslangic")),
            "basvuru_bitis": t(ham.get("basvuru_bitis"))}


def kayit_olustur(ham: dict, c: IlanCikti, ilanlar: list[dict]) -> dict:
    # Kaynaktan yapılandırılmış gelen alanlar LLM'e değil ham veriye dayanır
    t = lambda s: (s or "")[:10] or None
    yayim = t(ham.get("yayim_tarihi")) or c.yayim_tarihi or t(ham.get("ilk_gorulme"))
    bas = t(ham.get("basvuru_baslangic")) or c.basvuru_baslangic
    bit = t(ham.get("basvuru_bitis")) or c.basvuru_bitis
    adet = c.adet if not c.adet_belirsiz else None
    # Kontenjan kaynakta kalem bazında yapılandırılmışsa toplamı Gemini'ye bırakma
    kalemler = ham.get("kalemler") or []
    secilen = [kalemler[n - 1] for n in c.ilgili_kadro_numaralari if 1 <= n <= len(kalemler)]
    if secilen and all(k.get("kontenjan") for k in secilen):
        adet = sum(int(x["adet"] or 0) for k in secilen for x in k["kontenjan"]) or adet
    return {
        "id": "",  # aşağıda atanır
        "ana_kategori": c.ana_kategori,
        "alt_kategori": alt_kategori_adi(c.ana_kategori, c.alt_kategori, ilanlar),
        "kurum": c.kurum.strip(),
        "gorev_yeri": c.gorev_yeri.strip(),
        "unvan": c.unvan.strip(),
        "adet": adet,
        "adet_belirsiz": adet is None,
        "havuz_tipi": c.havuz_tipi,
        "mezuniyet_detay": c.mezuniyet_detay.strip(),
        "yayim_tarihi": yayim,
        "basvuru_baslangic": bas,
        "basvuru_bitis": bit,
        "kpss_sarti_var": c.kpss_sarti_var,
        "kpss_puani_min": c.kpss_puani_min if c.kpss_sarti_var else None,
        "kpss_turu": c.kpss_turu,
        "dil_sarti": c.dil_sarti,
        "sartlar_ozet": c.sartlar_ozet.strip(),
        "kaynaklar": kaynaklar(ham),
        "otomatik": True,
        "eklenme_tarihi": bugun(),
    }


def calistir(dry_run: bool, limit: int | None, sadece: str | None, yeniden: bool = False) -> dict:
    veri = oku_json(VERI, {"ilanlar": []})
    ilanlar: list[dict] = veri["ilanlar"]
    islenen: dict = oku_json(ISLENEN, {})
    rapor = {"eklendi": [], "birlestirildi": [], "ilgisiz": [], "celiski": [], "hata": [], "atlandi": 0}

    bekleyen = [(a, y, h) for a, y, h in ham_kayitlar()
                if (sadece is None or sadece in a) and (yeniden or islenen.get(a, {}).get("durum") in (None, "hata"))]
    rapor["atlandi"] = len(ham_kayitlar()) - len(bekleyen)
    if limit:
        bekleyen = bekleyen[:limit]
    print(f"İşlenecek ham ilan: {len(bekleyen)} (daha önce işlenmiş: {rapor['atlandi']})")

    ayristirici = None
    for anahtar, yol, ham in bekleyen:
        kalan = ham["baslik"][len(ham["kurum"]):].strip(" -:")
        etiket = f"{ham['kurum'][:40]} | {kalan[:50] if len(kalan) > 5 else ham['kaynak_id']}"
        # 1) Aynı link zaten kayıtlıysa Gemini'ye hiç gitme (--yeniden ile test ederken atla)
        if not yeniden and (mevcut := dedup.url_ile_bul(ham["url"], ilanlar)):
            dedup.kaynak_ekle(mevcut, kaynaklar(ham))
            islenen[anahtar] = {"durum": "birlestirildi", "ilan_id": mevcut["id"], "tarih": bugun(), "yol": "url"}
            rapor["birlestirildi"].append((etiket, mevcut["id"], "aynı link"))
            print(f"= {etiket}\n    zaten var (aynı link): {mevcut['id']}")
            continue
        # 2) Ham veriyle (kurum/birim + son gün + başlık) mevcut kayıtta var mı? Varsa Gemini'ye gitme
        if not yeniden and (mevcut := dedup.kopyasini_bul(ham_ozeti(ham), ilanlar, (ham.get("birim", ""),))):
            n = dedup.kaynak_ekle(mevcut, kaynaklar(ham))
            islenen[anahtar] = {"durum": "birlestirildi", "ilan_id": mevcut["id"], "tarih": bugun(), "yol": "ham-dedup"}
            rapor["birlestirildi"].append((etiket, mevcut["id"], f"{n} link eklendi"))
            print(f"= {etiket}\n    mevcut kayıtla aynı (ham veri): {mevcut['id']} ({n} link eklendi)")
            continue
        # 3) Vakıf üniversiteleri kamu alımı değil (YÖK listesi); Gemini'ye gitme
        if vakif := vakif_universitesi(ham["kurum"]):
            neden = f"vakıf üniversitesi ({vakif}, YÖK listesi)"
            islenen[anahtar] = {"durum": "ilgisiz", "neden": neden, "tarih": bugun()}
            rapor["ilgisiz"].append((etiket, neden))
            print(f"✗ {etiket}\n    ilgisiz: {neden}")
            continue
        try:
            ayristirici = ayristirici or GeminiAyristirici()
            pdf = istek(ham["pdf_url"], zaman_asimi=60) if ham.get("pdf_url") else None
            if pdf and not pdf.startswith(b"%PDF"):
                pdf = None
            cikti = ayristirici.ayristir(ISTEM_METNI[ham["kaynak"]](ham), pdf=pdf)
        except Exception as e:
            islenen[anahtar] = {"durum": "hata", "hata": str(e)[:300], "tarih": bugun()}
            rapor["hata"].append((etiket, str(e)[:200]))
            print(f"! {etiket}\n    HATA: {str(e)[:200]}")
            continue

        if not cikti.ilgili_mi and ham.get("on_filtre") == "eslesti":
            # Metinde Bilgisayar Müh. açıkça geçiyor ama Gemini ilgisiz dedi: sessizce düşürme
            islenen[anahtar] = {"durum": "celiski", "neden": cikti.ilgisizlik_nedeni, "tarih": bugun()}
            rapor["celiski"].append((etiket, cikti.ilgisizlik_nedeni, ham["url"]))
            print(f"? {etiket}\n    ÇELİŞKİ (elle bakılmalı): {cikti.ilgisizlik_nedeni}")
            continue
        if not cikti.ilgili_mi:
            islenen[anahtar] = {"durum": "ilgisiz", "neden": cikti.ilgisizlik_nedeni, "tarih": bugun()}
            rapor["ilgisiz"].append((etiket, cikti.ilgisizlik_nedeni))
            print(f"✗ {etiket}\n    ilgisiz: {cikti.ilgisizlik_nedeni}")
            continue

        kayit = kayit_olustur(ham, cikti, ilanlar)
        if mevcut := dedup.kopyasini_bul(kayit, ilanlar, (ham.get("kurum", ""), ham.get("birim", ""))):
            n = dedup.kaynak_ekle(mevcut, kayit["kaynaklar"])
            islenen[anahtar] = {"durum": "birlestirildi", "ilan_id": mevcut["id"], "tarih": bugun(), "yol": "dedup"}
            rapor["birlestirildi"].append((etiket, mevcut["id"], f"{n} link eklendi"))
            print(f"= {etiket}\n    mevcut kayıtla aynı: {mevcut['id']} ({n} link eklendi)")
            continue

        kayit["id"] = ilan_id(kayit, {i["id"] for i in ilanlar})
        ilanlar.append(kayit)
        islenen[anahtar] = {"durum": "eklendi", "ilan_id": kayit["id"], "tarih": bugun()}
        rapor["eklendi"].append(kayit)
        print(f"+ {etiket}\n    {kayit['ana_kategori']} | {kayit['alt_kategori']} | adet={kayit['adet']} "
              f"| {kayit['havuz_tipi']} | KPSS {'≥' + str(kayit['kpss_puani_min']) if kayit['kpss_puani_min'] else ('var' if kayit['kpss_sarti_var'] else 'yok')} "
              f"| son gün {kayit['basvuru_bitis']}\n    {kayit['unvan'].replace(chr(10), ' / ')}")

    if ayristirici:
        print(f"\nModel: {ayristirici.model}")
    if not dry_run:
        veri["guncelleme"] = bugun()
        yaz_json(VERI, veri)
        yaz_json(WEB_KOPYA, veri)
        yaz_json(ISLENEN, dict(sorted(islenen.items())))
    return rapor


def ozet_yaz(rapor: dict, dry_run: bool) -> None:
    satirlar = [
        f"## İlan güncellemesi{' (dry-run, dosya yazılmadı)' if dry_run else ''}",
        f"- Eklendi: **{len(rapor['eklendi'])}**",
        f"- Mevcut kayıtla birleştirildi: {len(rapor['birlestirildi'])}",
        f"- İlgisiz bulundu: {len(rapor['ilgisiz'])}",
        f"- Çelişki, elle bakılmalı: {len(rapor['celiski'])}",
        f"- Hata: {len(rapor['hata'])}",
        f"- Daha önce işlenmiş, atlandı: {rapor['atlandi']}",
        "",
    ]
    if rapor["eklendi"]:
        satirlar += ["| Kategori | Kurum | Unvan | Adet | Son gün |", "|---|---|---|---|---|"]
        satirlar += [f"| {k['ana_kategori']} | {k['kurum']} | {k['unvan'].splitlines()[0]} | {k['adet'] or '—'} | {k['basvuru_bitis']} |"
                     for k in rapor["eklendi"]]
    if rapor["ilgisiz"]:
        satirlar += ["", "**İlgisiz bulunanlar**"] + [f"- {e}: {n}" for e, n in rapor["ilgisiz"]]
    if rapor["celiski"]:
        satirlar += ["", "**Elle bakılmalı** (metinde Bilgisayar Müh. geçiyor, Gemini ilgisiz dedi)"]
        satirlar += [f"- [{e}]({u}): {n}" for e, n, u in rapor["celiski"]]
    if rapor["hata"]:
        satirlar += ["", "**Hatalar**"] + [f"- {e}: {h}" for e, h in rapor["hata"]]
    metin = "\n".join(satirlar) + "\n"
    print("\n" + metin)
    if ozet := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(ozet, "a", encoding="utf-8") as f:
            f.write(metin)


def main() -> int:
    ap = argparse.ArgumentParser(description="Ham ilanları işleyip ilanlar.json'u günceller")
    ap.add_argument("--dry-run", action="store_true", help="hiçbir dosyaya yazma")
    ap.add_argument("--limit", type=int, help="en fazla N ham ilan işle")
    ap.add_argument("--sadece", help="yalnız anahtarında bu metin geçen ham ilanları işle")
    ap.add_argument("--yeniden", action="store_true",
                    help="işlenmiş ilanları da Gemini'den geçir (yalnız --dry-run ile; test için)")
    a = ap.parse_args()
    if a.yeniden and not a.dry_run:
        ap.error("--yeniden yalnız --dry-run ile kullanılabilir")
    os.chdir(ROOT)
    rapor = calistir(a.dry_run, a.limit, a.sadece, a.yeniden)
    ozet_yaz(rapor, a.dry_run)
    return 1 if rapor["hata"] and not (rapor["eklendi"] or rapor["birlestirildi"] or rapor["ilgisiz"] or rapor["celiski"]) else 0


if __name__ == "__main__":
    sys.exit(main())
