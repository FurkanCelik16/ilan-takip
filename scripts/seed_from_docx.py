#!/usr/bin/env python3
"""Word dosyasındaki ilan tablolarını JSON veritabanına aktarır (Faz 1, tek seferlik).

Kullanım:
    python scripts/seed_from_docx.py [source/ilanlar.docx]

Çıktı: data/ilanlar.json ve web'in okuduğu docs/data/ilanlar.json (aynı içerik).
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

import docx
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DOCX = ROOT / "source" / "ilanlar.docx"
OUTPUTS = [ROOT / "data" / "ilanlar.json", ROOT / "docs" / "data" / "ilanlar.json"]

ANA_KATEGORI = {"1": "deneyimsiz", "2": "deneyimli", "3": "yl_akademik"}

ILLER = """Adana Adıyaman Afyonkarahisar Ağrı Aksaray Amasya Ankara Antalya Ardahan Artvin Aydın
Balıkesir Bartın Batman Bayburt Bilecik Bingöl Bitlis Bolu Burdur Bursa Çanakkale Çankırı Çorum
Denizli Diyarbakır Düzce Edirne Elazığ Erzincan Erzurum Eskişehir Gaziantep Giresun Gümüşhane
Hakkari Hatay Iğdır Isparta İstanbul İzmir Kahramanmaraş Karabük Karaman Kars Kastamonu Kayseri
Kırıkkale Kırklareli Kırşehir Kilis Kocaeli Konya Kütahya Malatya Manisa Mardin Mersin Muğla Muş
Nevşehir Niğde Ordu Osmaniye Rize Sakarya Samsun Siirt Sinop Sivas Şanlıurfa Şırnak Tekirdağ Tokat
Trabzon Tunceli Uşak Van Yalova Yozgat Zonguldak""".split()
YER_ONEKLERI = ("Türkiye geneli", "Görev yeri", "Kara, Deniz")

ITEM_RE = re.compile(r"^(\d+)\.\s")
TARIH_RE = re.compile(r"(\d{2})\.(\d{2})\.(\d{2})")


# ---------------------------------------------------------------- yardımcılar
def join_lines(lines: list[str]) -> str:
    """Görsel olarak kaydırılmış satırları birleştirir; numaralı kalemleri ayrı satırda tutar."""
    items: list[str] = []
    for line in (l.strip() for l in lines):
        if not line:
            continue
        if not items or ITEM_RE.match(line):
            items.append(line)
        else:
            items[-1] += " " + line
    return "\n".join(items)


def split_items(lines: list[str]) -> list[list[str]]:
    """Numaralı kalemlere ("1. ...", "2. ...") göre satırları gruplar."""
    groups: list[list[str]] = []
    for line in (l.strip() for l in lines):
        if not line:
            continue
        if not groups or ITEM_RE.match(line):
            groups.append([ITEM_RE.sub("", line)])
        else:
            groups[-1].append(line)
    return groups


def parse_date(s: str) -> str | None:
    m = TARIH_RE.search(s)
    if not m:
        return None
    d, mo, y = (int(x) for x in m.groups())
    return date(2000 + y, mo, d).isoformat()


TR_MAP = str.maketrans("çğıöşüÇĞİÖŞÜâîûÂÎÛ", "cgiosuCGIOSUaiuAIU")


def slug(s: str, maxlen: int = 40) -> str:
    s = s.translate(TR_MAP)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:maxlen].rstrip("-")


def is_location(text: str) -> bool:
    t = text.strip()
    return t.startswith(YER_ONEKLERI) or any(
        re.match(rf"{re.escape(il)}(\b|[ /(,])", t) for il in ILLER
    )


# ---------------------------------------------------------------- hücre ayrıştırıcıları
def parse_kurum(cell) -> tuple[str, str]:
    paras = [p.text.strip() for p in cell.paragraphs if p.text.strip()]
    split = len(paras)
    for i in range(1, len(paras)):
        if is_location(paras[i]):
            split = i
            break
    kurum = " ".join(paras[:split])
    yer = " ".join(paras[split:])
    return re.sub(r"\s+", " ", kurum), re.sub(r"\s+", " ", yer)


def parse_havuz(cell, alt_kategori: str) -> tuple[str, str]:
    lines = [p.text for p in cell.paragraphs]
    detay = join_lines(lines)
    tipler = set()
    for grp in split_items(lines):
        head = grp[0].casefold()
        if head.startswith("sadece bilgisayar"):
            tipler.add("sadece_bm")
        elif head.startswith(("ortak havuz", "tüm lisans")):
            tipler.add("ortak_havuz")
        else:  # "Bölüm listesi yok", "Unvan Bilgisayar Mühendisi · bölüm ..."
            tipler.add("teyit_gerekli")
    if "teyidi gerekenler" in alt_kategori.casefold() or "teyit_gerekli" in tipler:
        tip = "teyit_gerekli"
    elif tipler == {"sadece_bm"}:
        tip = "sadece_bm"
    else:
        tip = "ortak_havuz"
    return tip, detay


def parse_tarihler(cell) -> tuple[str | None, str | None, str | None]:
    ps = [p.text.strip() for p in cell.paragraphs]
    yayim = parse_date(ps[0]) if ps else None
    bas = bit = None
    if len(ps) > 1:
        dates = [parse_date(x) for x in ps[1].split("-")]
        dates = [x for x in dates if x]
        if len(dates) >= 2:
            bas, bit = dates[0], dates[1]
        elif len(dates) == 1:
            bas = dates[0]
            # "Tarih teyidi yok" ise bitiş bilinmiyor; aksi halde tek günlük başvuru
            durum = ps[-1].casefold()
            bit = None if "teyid" in durum else dates[0]
    return yayim, bas, bit


DIL_RE = re.compile(
    r"(?:İngilizce|Almanca|Fransızca|Rusça|Çince|Arapça|(?:e-)?YDS|YÖKDİL|yabancı dil)[^.;]*",
    re.IGNORECASE,
)
# "≥75" gibi KPSS eşiği; önünde YDS/dil geçen eşikler hariç
KPSS_ESIK_RE = re.compile(r"(?<!YDS )(?<!dil )≥\s*(\d+)")


def parse_kpss(cell) -> dict:
    lines = [p.text for p in cell.paragraphs]
    ozet = join_lines(lines)
    groups = split_items(lines)

    zorunlu: list[bool] = []
    esikler: list[int] = []
    turler: list[str] = []
    dil: list[str] = []
    for grp in groups:
        head = " ".join(grp[:2])  # KPSS satırı bazen ikinci satıra kayıyor
        first = grp[0]
        fl = first.casefold()
        if re.search(r"kpss (şartı )?yok", fl):
            zorunlu.append(False)
        elif "puan yoksa" in head.casefold() or "puanı yoksa" in head.casefold():
            # SBP: puanı olmayanın puanı 70 sayılır → eşik değil, sıralama ölçütü
            zorunlu.append(False)
            for t in re.findall(r"P\d+", first):
                turler.append(t)
        else:
            zorunlu.append(True)
            # KPSS kısmı birkaç satıra kayabiliyor: dil/YDS ya da ilk cümle sonuna kadar al
            kpss_kismi = first if "≥" in first else re.split(
                r"YDS|YÖKDİL|İngilizce|\.\s", " ".join(grp))[0]
            m = KPSS_ESIK_RE.search(kpss_kismi)
            if m:
                esikler.append(int(m.group(1)))
            for t in re.findall(r"P\d+", kpss_kismi):
                turler.append(t)
            if "a grubu" in fl:
                turler.append("A grubu")
        m = re.search(r"dil\s*≥?\s*(\d+)", first)
        if m:
            dil.append(f"Yabancı dil ≥{m.group(1)}")
        for s in DIL_RE.finditer(" ".join(grp[1:])):
            dil.append(s.group(0).strip())

    def uniq(xs):
        return list(dict.fromkeys(xs))

    return {
        "kpss_sarti_var": bool(zorunlu) and all(zorunlu),
        "kpss_puani_min": min(esikler) if esikler else None,
        "kpss_turu": "/".join(uniq(turler)) or None,
        "dil_sarti": "; ".join(uniq(dil)) or None,
        "sartlar_ozet": ozet,
    }


def parse_kaynaklar(cell, rels) -> list[dict]:
    out = []
    for h in cell._tc.iter(qn("w:hyperlink")):
        etiket = "".join(t.text or "" for t in h.iter(qn("w:t")))
        etiket = etiket.replace("🔗", "").strip()
        rid = h.get(qn("r:id"))
        url = rels[rid].target_ref if rid and rid in rels else ""
        out.append({"etiket": etiket, "url": url})
    return out


# ---------------------------------------------------------------- ana akış
def iter_body(d):
    for el in d.element.body.iterchildren():
        tag = el.tag.split("}")[1]
        if tag == "p":
            yield Paragraph(el, d)
        elif tag == "tbl":
            yield Table(el, d)


BASLIK_SAYI_RE = re.compile(r"\((\d+) İlan · (\d+) Kontenjan(?: \+ (\d+) belirsiz)?\)")


def main(path: Path) -> int:
    d = docx.Document(str(path))
    rels = d.part.rels
    ilanlar: list[dict] = []
    beklenen: dict[str, tuple[int, int, int]] = {}  # alt kategori başlığındaki sayılar
    ana = alt = None
    seen_ids: set[str] = set()

    for block in iter_body(d):
        if isinstance(block, Paragraph):
            style = block.style.name
            text = block.text.strip()
            if style == "Heading 1":
                m = re.match(r"(\d)\.", text)
                ana = ANA_KATEGORI.get(m.group(1)) if m else None  # GENEL ÖZET → None
            elif style == "Heading 2":
                m = BASLIK_SAYI_RE.search(text)
                alt = BASLIK_SAYI_RE.sub("", text).strip()
                if m:
                    beklenen[f"{ana}|{alt}"] = tuple(int(x or 0) for x in m.groups())
            continue

        # Yalnızca 7 sütunlu ilan tabloları; başlık bantları ve GENEL ÖZET atlanır
        if ana is None or len(block.columns) != 7:
            continue
        for row in block.rows[1:]:
            cells = row.cells
            first = cells[0].text.strip()
            if first.upper().startswith(("ALT TOPLAM", "BÖLÜM TOPLAMI", "GENEL")):
                continue
            kurum, yer = parse_kurum(cells[0])
            unvan = join_lines([p.text for p in cells[1].paragraphs])
            adet_txt = cells[2].text.strip()
            adet = int(adet_txt) if adet_txt.isdigit() else None
            havuz, mezuniyet = parse_havuz(cells[3], alt)
            yayim, bas, bit = parse_tarihler(cells[4])
            kpss = parse_kpss(cells[5])

            base = f"{yayim or 'tarihsiz'}-{slug(kurum, 30)}-{slug(unvan, 40)}"
            ilan_id, n = base, 2
            while ilan_id in seen_ids:
                ilan_id, n = f"{base}-{n}", n + 1
            seen_ids.add(ilan_id)

            ilanlar.append(
                {
                    "id": ilan_id,
                    "ana_kategori": ana,
                    "alt_kategori": alt,
                    "kurum": kurum,
                    "gorev_yeri": yer,
                    "unvan": unvan,
                    "adet": adet,
                    "adet_belirsiz": adet is None,
                    "havuz_tipi": havuz,
                    "mezuniyet_detay": mezuniyet,
                    "yayim_tarihi": yayim,
                    "basvuru_baslangic": bas,
                    "basvuru_bitis": bit,
                    **{k: kpss[k] for k in ("kpss_sarti_var", "kpss_puani_min", "kpss_turu", "dil_sarti")},
                    "sartlar_ozet": kpss["sartlar_ozet"],
                    "kaynaklar": parse_kaynaklar(cells[6], rels),
                }
            )

    payload = {
        "guncelleme": date.today().isoformat(),
        "kaynak": path.name,
        "ilanlar": ilanlar,
    }
    for out in OUTPUTS:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return report(ilanlar, beklenen)


def report(ilanlar: list[dict], beklenen: dict) -> int:
    ok = True
    print(f"\n=== Doğrulama raporu ({len(ilanlar)} ilan) ===")
    hedef = {"deneyimsiz": (44, 522, 1), "deneyimli": (39, 198, 1), "yl_akademik": (33, 55, 0)}
    print(f"{'kategori':<14}{'ilan':>6}{'kontenjan':>11}{'belirsiz':>10}   Word")
    tot = [0, 0, 0]
    for k, (h_n, h_k, h_b) in hedef.items():
        rows = [i for i in ilanlar if i["ana_kategori"] == k]
        n, kont, bel = len(rows), sum(i["adet"] or 0 for i in rows), sum(i["adet_belirsiz"] for i in rows)
        tot = [tot[0] + n, tot[1] + kont, tot[2] + bel]
        esit = (n, kont, bel) == (h_n, h_k, h_b)
        ok &= esit
        print(f"{k:<14}{n:>6}{kont:>11}{bel:>10}   {h_n}/{h_k}/{h_b} {'✓' if esit else '✗'}")
    esit = tuple(tot) == (116, 775, 2)
    ok &= esit
    print(f"{'TOPLAM':<14}{tot[0]:>6}{tot[1]:>11}{tot[2]:>10}   116/775/2 {'✓' if esit else '✗'}")

    # Alt kategori başlıklarındaki sayılarla karşılaştır
    hatali = []
    for key, (n, kont, bel) in beklenen.items():
        ana, alt = key.split("|", 1)
        rows = [i for i in ilanlar if i["ana_kategori"] == ana and i["alt_kategori"] == alt]
        got = (len(rows), sum(i["adet"] or 0 for i in rows), sum(i["adet_belirsiz"] for i in rows))
        if got != (n, kont, bel):
            hatali.append(f"{alt}: {got} != {(n, kont, bel)}")
    print(f"Alt kategori başlıklarıyla eşleşme: {len(beklenen) - len(hatali)}/{len(beklenen)}")
    for h in hatali:
        print("   ✗", h)
    ok &= not hatali

    urlsiz = [i for i in ilanlar if not i["kaynaklar"] or any(not k["url"] for k in i["kaynaklar"])]
    nlink = sum(len(i["kaynaklar"]) for i in ilanlar)
    print(f"Kaynak linki: {nlink} link; URL'si boş kalan ilan: {len(urlsiz)}")
    for i in urlsiz:
        print("   ✗", i["kurum"], "|", i["unvan"][:40])

    eksik_tarih = [i for i in ilanlar if not i["yayim_tarihi"] or not i["basvuru_bitis"]]
    print(f"Yayım ya da son başvuru tarihi boş: {len(eksik_tarih)}")
    for i in eksik_tarih:
        print("   -", i["kurum"], "|", i["unvan"][:40], i["yayim_tarihi"], i["basvuru_bitis"])
    yersiz = [i["kurum"] for i in ilanlar if not i["gorev_yeri"]]
    print(f"Görev yeri boş: {len(yersiz)} {yersiz}")
    from collections import Counter
    print("Havuz tipi:", dict(Counter(i["havuz_tipi"] for i in ilanlar)))
    print("KPSS şartı var:", sum(i["kpss_sarti_var"] for i in ilanlar),
          "| alt sınırı belli:", sum(i["kpss_puani_min"] is not None for i in ilanlar))
    print("SONUÇ:", "TÜM KONTROLLER GEÇTİ" if ok else "UYUŞMAZLIK VAR")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DOCX))
