"""Yeni gelen ilanın mevcut kayıtlarda olup olmadığını bulur.

Sıra:
1. Kaynak URL'si zaten bir kayıtta varsa: aynı ilan.
2. Kurum adı eşleşiyorsa (normalize edilmiş kelime kümesi) ve
   - son başvuru tarihi aynıysa, ya da
   - yayım/başvuru tarihleri 30 gün içindeyse ve unvanlar benziyorsa: aynı ilan.
   Ancak iki kayıt aynı platformdan (ör. iki ayrı Kariyer Kapısı ilan linki) geliyorsa
   bunlar farklı ilanlardır.
"""
from __future__ import annotations

import re
import urllib.parse
from datetime import date
from difflib import SequenceMatcher

from .ortak import tr_kucuk

KURUM_DOLGU = {
    "t", "c", "tc", "ve", "başkanlığı", "başkanlık", "rektörlüğü", "genel", "müdürlüğü",
    "müdürlük", "kurumu", "a", "ş", "aş", "türkiye", "cumhuriyeti",
}
PLATFORM_DESENLERI = {
    "kariyer_kapisi": re.compile(r"kariyerkapisi\.gov\.tr/IlanDetay\?i=([0-9a-f-]{36})", re.I),
    # Aynı kurumun aynı son günlü farklı PDF'leri (örn. her meslek için ayrı form) ayrı ilandır
    "iskur": re.compile(r"iskur\.gov\.tr/medya/([a-z0-9]+)/", re.I),
    "resmi_gazete": re.compile(r"resmigazete\.gov\.tr/ilanlar/eskiilanlar/\d{4}/\d\d/(\d{8}-\d+-\d+)\.pdf", re.I),
}


def kurum_kelimeleri(ad: str) -> set[str]:
    ad = re.sub(r"\(.*?\)", " ", tr_kucuk(ad))
    return {w for w in re.findall(r"\w+", ad) if w not in KURUM_DOLGU and len(w) > 1}


def kurum_esles(a: str, b: str) -> bool:
    x, y = kurum_kelimeleri(a), kurum_kelimeleri(b)
    if not x or not y:
        return False
    if (x <= y or y <= x) and min(len(x), len(y)) >= 2:
        return True
    return len(x & y) / len(x | y) >= 0.6


def _tarih(s: str | None) -> date | None:
    try:
        return date.fromisoformat(s[:10]) if s else None
    except ValueError:
        return None


def tarih_yakin(a: dict, b: dict, gun: int = 30) -> bool:
    for alan in ("yayim_tarihi", "basvuru_baslangic", "basvuru_bitis"):
        x, y = _tarih(a.get(alan)), _tarih(b.get(alan))
        if x and y and abs((x - y).days) <= gun:
            return True
    return False


def unvan_orani(a: str, b: str) -> float:
    n = lambda s: re.sub(r"\W+", " ", tr_kucuk(s)).strip()
    return SequenceMatcher(None, n(a), n(b)).ratio()


def _kelimeler(s: str) -> set[str]:
    return {w for w in re.findall(r"\w+", tr_kucuk(s)) if len(w) > 2 and w not in KURUM_DOLGU}


def unvan_benzer(a: str, b: str) -> bool:
    return unvan_orani(a, b) >= 0.5


def _platform_kimlikleri(ilan: dict) -> dict[str, set[str]]:
    sonuc: dict[str, set[str]] = {}
    for k in ilan.get("kaynaklar", []):
        for ad, desen in PLATFORM_DESENLERI.items():
            if m := desen.search(k.get("url", "")):
                sonuc.setdefault(ad, set()).add(m.group(1).lower())
    return sonuc


def url_anahtari(url: str) -> str:
    """Kodlama farkı (ı / %C4%B1), sayfa çapası (#page=3) ve sondaki / linki farklı göstermesin."""
    u = urllib.parse.unquote(url or "").split("#")[0].rstrip("/")
    return u.replace("http://", "https://").replace("://iskur.gov.tr", "://www.iskur.gov.tr").casefold()


def url_ile_bul(url: str, ilanlar: list[dict]) -> dict | None:
    hedef = url_anahtari(url)
    for i in ilanlar:
        if any(url_anahtari(k.get("url", "")) == hedef for k in i.get("kaynaklar", [])):
            return i
    return None


def kopyasini_bul(yeni: dict, ilanlar: list[dict], ek_kurum_adlari: tuple[str, ...] = ()) -> dict | None:
    for k in yeni.get("kaynaklar", []):
        if bulunan := url_ile_bul(k["url"], ilanlar):
            return bulunan

    yeni_kimlik = _platform_kimlikleri(yeni)
    adlar = (yeni["kurum"], *[a for a in ek_kurum_adlari if a])
    adaylar: list[tuple[float, dict]] = []
    for mevcut in ilanlar:
        if not any(kurum_esles(ad, mevcut["kurum"]) for ad in adlar):
            continue
        # Aynı platformda farklı ilan numarası: kesinlikle farklı ilan
        mevcut_kimlik = _platform_kimlikleri(mevcut)
        if any(p in mevcut_kimlik and not (yeni_kimlik[p] & mevcut_kimlik[p]) for p in yeni_kimlik):
            continue
        oran = unvan_orani(yeni["unvan"], mevcut["unvan"])
        # Uzun/kısa unvanlarda oran düşük kalır; ortak kelime sayısı seçimde daha belirleyici
        puan = len(_kelimeler(yeni["unvan"]) & _kelimeler(mevcut["unvan"])) + oran
        if yeni.get("basvuru_bitis") and yeni["basvuru_bitis"] == mevcut.get("basvuru_bitis"):
            adaylar.append((puan, mevcut))
        elif (tarih_yakin(yeni, mevcut) and oran >= 0.5
              # İki kaydın son günü de biliniyor ve farklıysa aynı kurumun yeni bir alımıdır
              and not (yeni.get("basvuru_bitis") and mevcut.get("basvuru_bitis"))):
            adaylar.append((puan, mevcut))
    # Aynı kurumun aynı gün biten iki ilanı olabilir (örn. Adalet SBP ve Sözleşmeli Mühendis):
    # unvanı en çok benzeyeni seç
    return max(adaylar, key=lambda x: x[0])[1] if adaylar else None


def kaynak_ekle(mevcut: dict, kaynaklar: list[dict]) -> int:
    """Eksik kaynak linklerini ekler; eklenen sayısını döndürür."""
    var = {url_anahtari(k["url"]) for k in mevcut.setdefault("kaynaklar", [])}
    eklenen = 0
    for k in kaynaklar:
        if k["url"] and url_anahtari(k["url"]) not in var:
            mevcut["kaynaklar"].append(k)
            var.add(url_anahtari(k["url"]))
            eklenen += 1
    return eklenen
