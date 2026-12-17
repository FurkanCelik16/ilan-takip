#!/usr/bin/env python3
"""Kaynak sitelere erişim testi (yalnız standart kütüphane).

Aynı script hem yerelde hem GitHub Actions'ta çalışır; iki çıktıyı karşılaştırarak
yurt dışı IP engeli ya da bot koruması olup olmadığını görürüz.

Kullanım: python scripts/check_access.py
"""
from __future__ import annotations

import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.request

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

HEDEFLER = [
    ("Resmî Gazete ana sayfa", "https://www.resmigazete.gov.tr/"),
    ("Resmî Gazete günlük PDF", "https://www.resmigazete.gov.tr/eskiler/2026/12/20261209.pdf"),
    ("Resmî Gazete ilan PDF", "https://www.resmigazete.gov.tr/ilanlar/eskiilanlar/2026/11/20261126-4-10.pdf"),
    ("Resmî Gazete gün fihristi (htm)", "https://www.resmigazete.gov.tr/eskiler/2026/12/20261216.htm"),
    ("Resmî Gazete Çeşitli İlanlar (htm)", "https://www.resmigazete.gov.tr/ilanlar/eskiilanlar/2026/12/20261216-4.htm"),
    ("Resmî Gazete fihrist (http)", "http://www.resmigazete.gov.tr/eskiler/2026/12/20261216.htm"),
    ("Resmî Gazete yeni ilan PDF", "https://www.resmigazete.gov.tr/ilanlar/eskiilanlar/2026/12/20261216-4-15.pdf"),
    ("Kariyer Kapısı ana sayfa", "https://kariyerkapisi.gov.tr/"),
    ("Kariyer Kapısı ilan detay", "https://kariyerkapisi.gov.tr/IlanDetay?i=5f3773b0-4c3d-403d-9194-f5878d185959"),
    ("İŞKUR ana sayfa", "https://www.iskur.gov.tr/"),
    ("İŞKUR ilan PDF", "https://www.iskur.gov.tr/medya/ztvpneu2/isper-13112026.pdf"),
    ("İŞKUR e-Şube ilan", "https://esube.iskur.gov.tr/Istihdam/AcikIsIlanDetay.aspx?uiID=00009876733"),
    # Kariyer Kapısı sayfaları içeriği bu API'den JS ile çeker
    ("Kariyer Kapısı API: ilan listesi", "https://api.kariyerkapisi.gov.tr/api/ilan/GetIseAlimPage",
     {"krM_ID": 0, "searchText": "", "il": "0", "ilanTuru": "0"}),
    ("Kariyer Kapısı API: ilan detay", "https://api.kariyerkapisi.gov.tr/api/ilan/GetIlanPreviewPublic",
     {"ilanGuid": "5f3773b0-4c3d-403d-9194-f5878d185959"}),
]

# Yalnız gerçek engel/meydan okuma sayfalarına özgü ifadeler. "bot", "captcha",
# "cloudflare" gibi genel kelimeler normal sayfalarda da geçtiği için kullanılmıyor
# (border-bottom, arama formundaki reCAPTCHA, cdnjs.cloudflare.com).
ENGEL_IZLERI = [
    "cf-chl", "just a moment...", "attention required", "access denied",
    "request rejected", "the requested url was rejected", "incapsula incident",
    "erişim engellendi", "erişiminiz engellenmiştir",
]


def kontrol(ad: str, url: str, govde_json: dict | None = None) -> dict:
    headers = {"User-Agent": UA, "Accept-Language": "tr-TR,tr;q=0.9"}
    data = None
    if govde_json is not None:  # JSON POST (API uç noktaları)
        data = json.dumps(govde_json).encode()
        headers.update({"Content-Type": "application/json", "Origin": "https://kariyerkapisi.gov.tr"})
    req = urllib.request.Request(url, data=data, headers=headers)
    t0 = time.time()
    sonuc = {"ad": ad, "url": url}
    try:
        with urllib.request.urlopen(req, timeout=30, context=ssl.create_default_context()) as r:
            govde = r.read(2_000_000)
            sonuc.update(
                durum=r.status,
                son_url=r.geturl(),
                tur=r.headers.get("Content-Type", ""),
                sunucu=r.headers.get("Server", ""),
                boyut=len(govde),
            )
    except urllib.error.HTTPError as e:
        govde = e.read(200_000)
        sonuc.update(durum=e.code, son_url=url, tur=e.headers.get("Content-Type", ""),
                     sunucu=e.headers.get("Server", ""), boyut=len(govde))
    except Exception as e:  # zaman aşımı, TLS, DNS, bağlantı reddi
        sonuc.update(durum="HATA", hata=f"{type(e).__name__}: {e}"[:160])
        govde = b""
    sonuc["sure_sn"] = round(time.time() - t0, 2)

    metin = govde[:200_000].decode("utf-8", "ignore")
    m = re.search(r"<title[^>]*>(.*?)</title>", metin, re.S | re.I)
    sonuc["baslik"] = re.sub(r"\s+", " ", m.group(1)).strip()[:80] if m else ""
    if govde[:4] == b"%PDF":
        sonuc["baslik"] = "(PDF)"
    kucuk = metin.casefold()
    sonuc["engel_izi"] = [z for z in ENGEL_IZLERI if z in kucuk and not govde.startswith(b"%PDF")]
    return sonuc


def konum() -> str:
    try:
        with urllib.request.urlopen("https://ipinfo.io/json", timeout=10) as r:
            j = json.load(r)
        return f"{j.get('country')} / {j.get('org', '')}"
    except Exception as e:
        return f"bilinmiyor ({type(e).__name__})"


def main() -> int:
    print(f"Çıkış IP'si: {konum()}\n")
    basarili = 0
    for ad, url, *govde in HEDEFLER:
        s = kontrol(ad, url, *govde)
        ok = s["durum"] == 200 and s.get("boyut", 0) > 500 and not s["engel_izi"]
        basarili += ok
        print(f"{'✓' if ok else '✗'} {ad}")
        print(f"    durum={s['durum']} süre={s['sure_sn']}s boyut={s.get('boyut', 0)} "
              f"tür={s.get('tur', '')[:30]} sunucu={s.get('sunucu', '')}")
        if s.get("son_url") and s["son_url"] != url:
            print(f"    yönlendi: {s['son_url']}")
        if s.get("baslik"):
            print(f"    başlık: {s['baslik']}")
        if s.get("hata"):
            print(f"    hata: {s['hata']}")
        if s["engel_izi"]:
            print(f"    engel izi: {s['engel_izi']}")
    print(f"\nSONUÇ: {basarili}/{len(HEDEFLER)} erişilebilir")
    return 0


if __name__ == "__main__":
    sys.exit(main())
