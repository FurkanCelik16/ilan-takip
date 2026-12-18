"""Pipeline modüllerinin ortak yardımcıları."""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
VERI = ROOT / "data" / "ilanlar.json"
WEB_KOPYA = ROOT / "docs" / "data" / "ilanlar.json"
HAM = ROOT / "data" / "raw"
ISLENEN = ROOT / "data" / "islenen.json"

ANA_NO = {"deneyimsiz": 1, "deneyimli": 2, "yl_akademik": 3}
TR = ZoneInfo("Europe/Istanbul")


def bugun() -> str:
    return datetime.now(TR).date().isoformat()


def tr_kucuk(s: str) -> str:
    return (s or "").replace("I", "ı").replace("İ", "i").lower()


_TR_MAP = str.maketrans("çğıöşüÇĞİÖŞÜâîûÂÎÛ", "cgiosuCGIOSUaiuAIU")


def slug(s: str, maxlen: int = 40) -> str:
    s = (s or "").translate(_TR_MAP)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:maxlen].rstrip("-")


def ilan_id(ilan: dict, mevcut: set[str]) -> str:
    base = f"{ilan.get('yayim_tarihi') or 'tarihsiz'}-{slug(ilan['kurum'], 30)}-{slug(ilan['unvan'], 40)}"
    aday, n = base, 2
    while aday in mevcut:
        aday, n = f"{base}-{n}", n + 1
    return aday


def oku_json(yol: Path, varsayilan):
    return json.loads(yol.read_text(encoding="utf-8")) if yol.exists() else varsayilan


def yaz_json(yol: Path, veri) -> None:
    yol.parent.mkdir(parents=True, exist_ok=True)
    yol.write_text(json.dumps(veri, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def alt_kategori_tabani(ad: str) -> str:
    """'1.2. Uzman yardımcısı ...' -> 'Uzman yardımcısı ...'"""
    return re.sub(r"^\d+\.\d+\.\s*", "", ad).strip()


def alt_kategori_adi(ana: str, taban: str, ilanlar: list[dict]) -> str:
    """Var olan numaralı alt kategori adını bulur; yoksa ana kategoride sıradaki numarayı verir."""
    mevcut = {i["alt_kategori"] for i in ilanlar if i["ana_kategori"] == ana}
    for ad in mevcut:
        if alt_kategori_tabani(ad) == taban:
            return ad
    no = ANA_NO[ana]
    sira = max((int(m.group(1)) for ad in mevcut if (m := re.match(rf"{no}\.(\d+)\.", ad))), default=0) + 1
    return f"{no}.{sira}. {taban}"


_VAKIF: list[tuple[str, str]] | None = None


def vakif_universitesi(kurum: str) -> str | None:
    """Kurum adı YÖK'ün vakıf üniversiteleri listesindeyse listedeki adını döndürür."""
    global _VAKIF
    if _VAKIF is None:
        liste = oku_json(ROOT / "data" / "vakif_universiteleri.json", {}).get("universiteler", [])
        _VAKIF = sorted(((tr_kucuk(a), a) for a in liste), key=lambda x: len(x[0]), reverse=True)
    ad = " ".join(tr_kucuk(kurum).split())
    return next((asil for kucuk, asil in _VAKIF if kucuk in ad), None)
