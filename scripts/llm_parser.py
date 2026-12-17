"""Ham ilanı Gemini ile site şemasına dönüştürür (Structured Output, Pydantic şema).

GEMINI_API_KEY ortam değişkeninden okunur. Model GEMINI_MODEL ile seçilebilir;
verilmezse ya da hesapta yoksa erişilebilen en yeni kararlı "flash" modeli seçilir.
PDF ilanlar Part.from_bytes ile doğrudan (multimodal) gönderilebilir.
"""
from __future__ import annotations

import os
import re
import sys
import time
from typing import Literal, Optional

from pydantic import BaseModel, Field

VARSAYILAN_MODEL = "gemini-2.5-flash"

ALT_KATEGORILER = (
    "Bakanlıklar, kamu kurumları ve KİT’ler",
    "Uzman yardımcısı, denetçi ve müfettiş alımları",
    "Kalkınma ajansları",
    "Kamu bankaları ve TCMB",
    "Jandarma, askerî alımlar ve güvenlik",
    "Belediye, bağlı kuruluş ve iştirakler",
    "Diğer kamu ve Ar-Ge alımları",
    "Yerel alımlar • mezuniyet teyidi gerekenler",
    "Sözleşmeli Bilişim Personeli (SBP)",
    "Devlet üniversitelerinde akademik alımlar",
)


class IlanCikti(BaseModel):
    ilgili_mi: bool = Field(description="Bilgisayar Mühendisliği lisans mezunu en az bir kadroya başvurabiliyor mu")
    ilgisizlik_nedeni: Optional[str] = Field(None, description="ilgili_mi false ise tek cümle neden")
    ana_kategori: Literal["deneyimsiz", "deneyimli", "yl_akademik"]
    alt_kategori: Literal[ALT_KATEGORILER]  # type: ignore[valid-type]
    kurum: str = Field(description="Başvuruyu alan kurum/birimin okunur adı, büyük harf değil")
    gorev_yeri: str = Field(description="'İl / İlçe'; birden çok ise 'İstanbul (2), İzmir (1)'; yoksa boş")
    unvan: str = Field(description="Yalnız ilgili kadrolar; birden çoksa numaralı satırlar")
    ilgili_kadro_numaralari: list[int] = Field(default_factory=list,
                                               description="Bilgisayar Müh. mezununun başvurabileceği kadroların [n] numaraları")
    adet: Optional[int] = Field(None, description="İlgili kadroların toplam kontenjanı; açıkça yazmıyorsa null")
    adet_belirsiz: bool
    havuz_tipi: Literal["sadece_bm", "ortak_havuz", "teyit_gerekli"]
    mezuniyet_detay: str = Field(description="İlgili kadronun kabul ettiği bölümler, kısaca")
    yayim_tarihi: Optional[str] = Field(None, description="YYYY-MM-DD")
    basvuru_baslangic: Optional[str] = Field(None, description="YYYY-MM-DD")
    basvuru_bitis: Optional[str] = Field(None, description="YYYY-MM-DD")
    kpss_sarti_var: bool
    kpss_puani_min: Optional[int] = None
    kpss_turu: Optional[str] = Field(None, description="Örn. 'P3', 'P1/P2', 'A grubu'")
    dil_sarti: Optional[str] = Field(None, description="Örn. 'İngilizce YDS/e-YDS ≥70'; yoksa null")
    sartlar_ozet: str = Field(description="En fazla 3 kısa cümle")


KURALLAR = """Sen Türk kamu personel ilanlarını yapılandırılmış veriye dönüştüren bir asistansın.
Hedef kişi: Bilgisayar Mühendisliği LİSANS mezunu. Yalnız verilen metne dayan, bilgi uydurma.

1. ilgili_mi: Bilgisayar Mühendisliği lisans mezunu ilandaki hiçbir kadroya başvuramıyorsa false.
   Ön lisans / ortaöğretim kadroları ve yalnız başka bölümleri sayan kadrolar ilgisizdir.
   "Tüm lisans programları", "herhangi bir lisans", "mühendislik fakültelerinin tüm bölümleri" gibi
   ifadeler başvurulabilir sayılır (true). Unvan, adet ve şartlara YALNIZ ilgili kadroları kat:
   büro, destek, şoför, tekniker, temizlik gibi Bilgisayar Müh. mezununu ilgilendirmeyen kadroları
   unvana ve adede ekleme. Kadro başlığındaki "ön filtre" notu, metinde nerede Bilgisayar Müh.
   geçtiğini gösterir; bölüm listesini dikkatle oku.
2. adet: Yalnız ilgili kadroların toplam kontenjanı. Kontenjan listesinde ya da metinde açıkça
   yazmıyorsa tahmin etme: adet null, adet_belirsiz true.
3. ana_kategori: Zorunlu mesleki deneyim (en az X yıl) isteniyorsa ya da Sözleşmeli Bilişim Personeli
   (SBP) alımıysa "deneyimli". Tezli yüksek lisans / doktora mezuniyeti ya da öğrenciliği şartsa,
   araştırma görevlisi ve öğretim görevlisi alımları dahil, "yl_akademik". Aksi halde (0 yıl deneyim)
   "deneyimsiz". İlgili kadrolar farklı kategorilere düşüyorsa en az şart isteyeni seç.
4. havuz_tipi: İlgili kadro yalnız Bilgisayar Mühendisliği'ni kabul ediyorsa "sadece_bm".
   Bilgisayar Müh. ile birlikte başka bölümler de sayılıyorsa "ortak_havuz". Bölüm listesi yoksa,
   muğlaksa ya da Bilgisayar Müh. adı geçmeden "ilgili bölümler" deniyorsa "teyit_gerekli".
   "Tüm lisans" / "tüm mühendislikler" ise "ortak_havuz".
5. KPSS: Puan alt sınırı şartsa kpss_sarti_var true, kpss_puani_min sayı, kpss_turu "P3", "P1/P2" gibi.
   "Puanı olmayanların puanı 70 kabul edilir" (SBP) gibi durumlarda kpss_sarti_var false, kpss_puani_min null.
   KPSS yerine ALES, yazılı sınav vb. varsa kpss_sarti_var false ve bunu sartlar_ozet'e yaz.
6. Tarihler YYYY-MM-DD. Metinde yoksa null.
7. Dil: sade, kısa Türkçe. unvan örnekleri: "Mühendis (Bilgisayar), 4/B" ya da birden çok ilgili kadro için
   "1. Çözümleyici, 4/B (3)\\n2. Programcı, 4/B (9)". sartlar_ozet en fazla 3 kısa cümle: deneyim, yaş,
   sınav şekli, son başvuru saati gibi önemli şartlar.
8. kurum: Başvuruyu alan birimin okunur adı (örn. "Doğa Koruma ve Millî Parklar Genel Müdürlüğü",
   "Rekabet Kurumu", "Selçuk Üniversitesi"). Tümü büyük harf yazma.
9. alt_kategori: Listeden en uygun olanı seç. SBP alımları "Sözleşmeli Bilişim Personeli (SBP)";
   üniversite araştırma/öğretim görevlisi alımları "Devlet üniversitelerinde akademik alımlar";
   uzman yardımcısı, denetçi, müfettiş yardımcısı alımları "Uzman yardımcısı, denetçi ve müfettiş alımları".
"""


class GeminiAyristirici:
    def __init__(self, model: str | None = None, bekleme_sn: float = 7.0):
        from google import genai  # pipeline'ın LLM'siz modları için tembel içe aktarma

        anahtar = os.environ.get("GEMINI_API_KEY")
        if not anahtar:
            raise RuntimeError("GEMINI_API_KEY tanımlı değil")
        self.client = genai.Client(api_key=anahtar)
        self.model = self._model_sec(model or os.environ.get("GEMINI_MODEL") or VARSAYILAN_MODEL)
        self.bekleme_sn = bekleme_sn  # ücretsiz katman dakika sınırı için
        self._son = 0.0

    def _model_sec(self, istenen: str) -> str:
        try:
            adlar = [m.name.removeprefix("models/") for m in self.client.models.list()
                     if "generateContent" in (m.supported_actions or [])]
        except Exception as e:
            print(f"Model listesi alınamadı ({e}); {istenen} kullanılıyor", file=sys.stderr)
            return istenen
        if istenen in adlar:
            return istenen
        istenmeyen = re.compile(r"lite|preview|exp|tts|image|live|audio|thinking|embedding|latest")
        flash = [a for a in adlar if a.startswith("gemini-") and "flash" in a and not istenmeyen.search(a)]

        def surum(a: str) -> tuple:
            m = re.match(r"gemini-(\d+)(?:\.(\d+))?", a)
            return (int(m.group(1)), int(m.group(2) or 0)) if m else (0, 0)

        if not flash:
            raise RuntimeError(f"{istenen} yok ve uygun flash model bulunamadı: {adlar[:20]}")
        secilen = max(flash, key=surum)
        print(f"{istenen} bu hesapta yok; {secilen} kullanılıyor", file=sys.stderr)
        return secilen

    def ayristir(self, metin: str, pdf: bytes | None = None, deneme: int = 4) -> IlanCikti:
        from google.genai import types

        parcalar: list = []
        if pdf:
            parcalar.append(types.Part.from_bytes(data=pdf, mime_type="application/pdf"))
        parcalar.append(metin)
        config = types.GenerateContentConfig(
            system_instruction=KURALLAR,
            response_mime_type="application/json",
            response_schema=IlanCikti,
            temperature=0,
        )
        for i in range(deneme):
            bekle = self.bekleme_sn - (time.time() - self._son)
            if bekle > 0:
                time.sleep(bekle)
            self._son = time.time()
            try:
                yanit = self.client.models.generate_content(model=self.model, contents=parcalar, config=config)
                if yanit.parsed is not None:
                    return yanit.parsed
                return IlanCikti.model_validate_json(yanit.text)
            except Exception as e:
                metin_hata = str(e)
                gecici = any(k in metin_hata for k in ("429", "RESOURCE_EXHAUSTED", "503", "500", "UNAVAILABLE", "DEADLINE"))
                if not gecici or i == deneme - 1:
                    raise
                print(f"   Gemini geçici hata, {30 * (i + 1)} sn bekleniyor: {metin_hata[:120]}", file=sys.stderr)
                time.sleep(30 * (i + 1))
        raise RuntimeError("ulaşılamaz")


# ---------------------------------------------------------------- ham kayıt → istem metni
def kk_istem_metni(ham: dict, ana_metin_siniri: int = 40000) -> str:
    """Kariyer Kapısı ham kaydını Gemini'ye gidecek düz metne çevirir."""
    satirlar = [
        "KAYNAK: Kariyer Kapısı",
        f"KURUM: {ham['kurum']}",
        f"BİRİM: {ham.get('birim') or '-'}",
        f"BAŞLIK: {ham['baslik']}",
        f"İLAN TÜRÜ: {ham.get('ilan_turu') or '-'}",
        f"BAŞVURU: {(ham.get('basvuru_baslangic') or '')[:10]} - {(ham.get('basvuru_bitis') or '')[:10]}",
        "",
        "== ÖN FİLTREDEN GEÇEN KADROLAR ==",
    ]
    for n, k in enumerate(ham["kalemler"], 1):
        kont = ", ".join(f"{x['il']}: {x['adet']}" for x in k["kontenjan"]) or "belirtilmemiş"
        satirlar += [
            f"[{n}] Unvan: {k['unvan'] or '-'} | Kontenjan: {kont} | Değerlendirme: {', '.join(k['degerlendirme']) or '-'}"
            f" | Ön filtre: {k.get('on_filtre')} ({k.get('neden', '')})",
            k["metin"] or "(kadro metni yok, ana metne bak)",
            "",
        ]
    ana = ham.get("ana_metin") or ""
    if len(ana) > ana_metin_siniri:
        ana = ana[:ana_metin_siniri] + "\n…(kısaltıldı)"
    satirlar += ["== İLAN METNİ ==", ana]
    return "\n".join(satirlar)


def iskur_istem_metni(ham: dict, metin_siniri: int = 30000) -> str:
    """İŞKUR ham kaydı: asıl kaynak ekteki PDF'tir; çıkarılan/OCR metni yardımcıdır."""
    metin = ham.get("metin") or ""
    if len(metin) > metin_siniri:
        metin = metin[:metin_siniri] + "\n…(kısaltıldı)"
    return "\n".join([
        "KAYNAK: İŞKUR (" + (ham.get("ilan_turu") or "kamu ilanı") + ")",
        f"KURUM (İŞKUR listesindeki ad): {ham['kurum']}",
        f"İL: {', '.join(ham.get('iller') or []) or '-'}",
        f"SON BAŞVURU (İŞKUR listesi): {ham.get('basvuru_bitis') or '-'} {ham.get('bitis_saati') or ''}",
        f"Ön filtre: {ham.get('on_filtre')} ({ham.get('neden', '')})",
        "",
        "İlanın kendisi ekteki PDF'tir; PDF taranmış olabilir, dikkatle oku.",
        "İşçi alımı formlarında meslek adı (örn. 'Bilgisayar Mühendisi') ve öğrenim durumu birlikte değerlendirilir.",
        "",
        f"== PDF'TEN ÇIKARILAN METİN ({ham.get('metin_kaynagi') or '-'}, hatalı olabilir) ==",
        metin or "(metin yok)",
    ])


def rg_istem_metni(ham: dict, metin_siniri: int = 30000) -> str:
    """Resmî Gazete ham kaydı: asıl kaynak ekteki PDF'tir (çoğu görüntü); OCR metni yardımcıdır."""
    metin = ham.get("metin") or ""
    if len(metin) > metin_siniri:
        metin = metin[:metin_siniri] + "\n…(kısaltıldı)"
    return "\n".join([
        "KAYNAK: Resmî Gazete, Çeşitli İlanlar",
        f"GAZETE TARİHİ (yayım tarihi): {ham.get('yayim_tarihi') or '-'}",
        f"İLAN BAŞLIĞI: {ham['baslik']}",
        f"Ön filtre: {ham.get('on_filtre')} ({ham.get('neden', '')})",
        "",
        "İlanın kendisi ekteki PDF'tir; sayfalar görüntü olabilir, dikkatle oku.",
        "Personel alımı değilse (ihale, ruhsat iptali, duyuru vb.) ilgili_mi false.",
        "Vakıf (özel) üniversitesinin alımıysa kamu alımı değildir: ilgili_mi false, nedenine 'vakıf üniversitesi' yaz.",
        "",
        f"== PDF'TEN ÇIKARILAN METİN ({ham.get('metin_kaynagi') or '-'}, hatalı olabilir) ==",
        metin or "(metin yok)",
    ])
