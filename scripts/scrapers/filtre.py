"""Tarayıcıların ortak ön filtresi: Bilgisayar Müh. lisans mezunu bu ilana başvurabilir mi?

Kesin karar Gemini'nindir; buradaki amaç bariz ilgisizleri Gemini'ye göndermemek.
"""
from __future__ import annotations

import re


def tr_kucuk(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


# ---------------------------------------------------------------- ön filtre
# Bilgisayar Mühendisliği (ve adı geçen yakın programlar) açıkça sayılmış mı?
BM_ACIK = re.compile(
    # "mühendisliği/mühendisliğinden" ve İŞKUR formlarındaki meslek adı "Bilgisayar Mühendisi"
    r"bilgisayar\s+(?:bilimleri\s+|bilimi\s+(?:ve\s+)?|ve\s+(?:yazılım|enformatik|bilişim)\s+)?mühendis"
    r"|kontrol\s+ve\s+bilgisayar\s+mühendis|yazılım\s+mühendis"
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
