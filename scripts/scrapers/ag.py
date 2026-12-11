"""Tarayıcıların ortak HTTP yardımcıları (yalnız standart kütüphane + isteğe bağlı truststore)."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

try:  # macOS'ta sistem sertifika deposunu kullan (kurumsal ağ / proxy sertifikaları dahil)
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


def istek(url: str, *, json_govde: dict | None = None, headers: dict | None = None,
          deneme: int = 3, zaman_asimi: int = 30) -> bytes:
    """GET ya da JSON POST; geçici hatalarda artan beklemeyle yeniden dener."""
    h = {"User-Agent": UA, "Accept-Language": "tr-TR,tr;q=0.9", **(headers or {})}
    data = None
    if json_govde is not None:
        data = json.dumps(json_govde).encode()
        h.setdefault("Content-Type", "application/json")
    son_hata: Exception | None = None
    for i in range(deneme):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h),
                                        timeout=zaman_asimi) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:
                raise
            son_hata = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            son_hata = e
        time.sleep(2 * (i + 1))
    raise RuntimeError(f"{url} alınamadı: {son_hata}")


def istek_json(url: str, **kw):
    govde = istek(url, **kw)
    return json.loads(govde) if govde.strip() else None
