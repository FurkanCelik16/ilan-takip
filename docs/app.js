"use strict";

const VERI_YOLU = "data/ilanlar.json";

const KATEGORILER = {
  deneyimsiz: { ad: "Yeni mezun", alt: "Deneyim istemeyen", renk: "text-emerald-700" },
  deneyimli: { ad: "Deneyim isteyen", alt: "SBP dahil", renk: "text-amber-700" },
  yl_akademik: { ad: "Yüksek lisans / akademik", alt: "YL / doktora şartlı", renk: "text-violet-700" },
};

const DURUMLAR = {
  acik: { ad: "Açık", sinif: "rozet-acik", sira: 1 },
  songun: { ad: "Son gün", sinif: "rozet-songun", sira: 0 },
  yakinda: { ad: "Yakında", sinif: "rozet-yakinda", sira: 2 },
  belirsiz: { ad: "Belirsiz", sinif: "rozet-belirsiz", sira: 3 },
  kapandi: { ad: "Kapandı", sinif: "rozet-kapandi", sira: 4 },
};

const HAVUZ = {
  sadece_bm: "Sadece Bilgisayar Müh.",
  ortak_havuz: "Ortak havuz",
  teyit_gerekli: "Bölüm teyit edilmeli",
};

const durum = {
  ara: "",
  durum: "acik",
  havuz: "hepsi",
  kategori: "hepsi",
  puan: null,
  kpsssiz: false,
  sirala: "yayim",
};

let ILANLAR = [];

// ---------------------------------------------------------------- yardımcılar
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

const kucult = (s) => String(s ?? "").toLocaleLowerCase("tr");

/** Türkiye saatine göre bugünün tarihi (YYYY-MM-DD). */
function bugunTR() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Istanbul" }).format(new Date());
}

function tarihYaz(iso) {
  if (!iso) return "—";
  const [y, m, d] = iso.split("-");
  return `${d}.${m}.${y}`;
}

function gunFarki(a, b) {
  return Math.round((Date.parse(b) - Date.parse(a)) / 86400000);
}

function basvuruDurumu(ilan, bugun) {
  const { basvuru_baslangic: bas, basvuru_bitis: bit } = ilan;
  if (!bit) return "belirsiz";
  if (bugun > bit) return "kapandi";
  if (bugun === bit) return "songun";
  if (bas && bugun < bas) return "yakinda";
  return "acik";
}

/** Girilen puanla başvurulabilir mi? */
function puanUygun(ilan, puan) {
  if (!ilan.kpss_sarti_var) return true;
  if (ilan.kpss_puani_min == null) return true; // şart var ama alt sınır belirtilmemiş
  return puan >= ilan.kpss_puani_min;
}

// ---------------------------------------------------------------- süzme
function suz({ kategoriHaric = false } = {}) {
  const q = kucult(durum.ara).trim();
  return ILANLAR.filter((i) => {
    if (durum.durum === "acik" && !["acik", "songun", "yakinda"].includes(i._durum)) return false;
    if (durum.durum === "kapandi" && i._durum !== "kapandi") return false;
    if (durum.havuz !== "hepsi" && i.havuz_tipi !== durum.havuz) return false;
    if (!kategoriHaric && durum.kategori !== "hepsi" && i.ana_kategori !== durum.kategori) return false;
    if (durum.kpsssiz && i.kpss_sarti_var) return false;
    if (durum.puan != null && !puanUygun(i, durum.puan)) return false;
    if (q && !i._aranan.includes(q)) return false;
    return true;
  });
}

function sirala(liste) {
  const s = durum.sirala;
  return [...liste].sort((a, b) => {
    if (s === "adet") return (b.adet ?? -1) - (a.adet ?? -1);
    if (s === "bitis") {
      // Önce süresi devam edenler (en yakın son gün başta), sonra kapananlar
      const ak = a._durum === "kapandi", bk = b._durum === "kapandi";
      if (ak !== bk) return ak ? 1 : -1;
      const x = a.basvuru_bitis ?? "9999", y = b.basvuru_bitis ?? "9999";
      return ak ? y.localeCompare(x) : x.localeCompare(y);
    }
    return (b.yayim_tarihi ?? "").localeCompare(a.yayim_tarihi ?? "");
  });
}

// ---------------------------------------------------------------- çizim
function kartlariCiz() {
  const liste = suz({ kategoriHaric: true });
  const ozet = (xs) => ({
    ilan: xs.length,
    kontenjan: xs.reduce((t, i) => t + (i.adet ?? 0), 0),
    belirsiz: xs.filter((i) => i.adet_belirsiz).length,
  });
  const kart = (anahtar, baslik, alt, renk, o) => `
    <button class="kart" data-kategori="${anahtar}" aria-pressed="${durum.kategori === anahtar}">
      <div class="text-xs font-semibold uppercase tracking-wide ${renk}">${esc(baslik)}</div>
      <div class="mt-1 text-2xl font-bold text-slate-900">${o.kontenjan.toLocaleString("tr-TR")}
        <span class="text-sm font-medium text-slate-500">kontenjan</span></div>
      <div class="text-xs text-slate-500 mt-0.5">${o.ilan} ilan${o.belirsiz ? ` · ${o.belirsiz} ilanda adet belirtilmemiş` : ""}${alt ? ` · ${esc(alt)}` : ""}</div>
    </button>`;

  $("#kartlar").innerHTML =
    kart("hepsi", "Genel toplam", "", "text-slate-600", ozet(liste)) +
    Object.entries(KATEGORILER)
      .map(([k, v]) => kart(k, v.ad, v.alt, v.renk, ozet(liste.filter((i) => i.ana_kategori === k))))
      .join("");
}

function rozet(i) {
  const d = DURUMLAR[i._durum];
  let ek = "";
  if (i._durum === "acik" && i.basvuru_bitis) {
    const kalan = gunFarki(BUGUN, i.basvuru_bitis);
    ek = `<div class="text-[11px] text-slate-500 mt-1">${kalan} gün kaldı</div>`;
  } else if (i._durum === "yakinda") {
    ek = `<div class="text-[11px] text-slate-500 mt-1">${tarihYaz(i.basvuru_baslangic)}'de açılır</div>`;
  }
  return `<span class="rozet ${d.sinif}">${d.ad}</span>${ek}`;
}

function kpssMetni(i) {
  if (!i.kpss_sarti_var) return `<span class="etiket">KPSS şartı yok</span>`;
  const p = i.kpss_puani_min != null ? ` ≥${i.kpss_puani_min}` : "";
  return `<span class="etiket">KPSS ${esc(i.kpss_turu ?? "")}${p}</span>`;
}

function kaynaklar(i) {
  return i.kaynaklar
    .map((k) => `<a href="${esc(k.url)}" target="_blank" rel="noopener noreferrer"
        class="inline-block text-blue-700 hover:underline whitespace-nowrap">${esc(k.etiket)} ↗</a>`)
    .join("<br>");
}

function detay(i) {
  return `<details class="mt-1">
      <summary class="cursor-pointer text-xs text-slate-500 hover:text-slate-800">Şartlar ve mezuniyet</summary>
      <div class="mt-1.5 text-xs text-slate-600 space-y-1.5">
        <p class="cok-satir">${esc(i.sartlar_ozet)}</p>
        <p class="cok-satir"><b>Mezuniyet:</b> ${esc(i.mezuniyet_detay)}</p>
        ${i.dil_sarti ? `<p><b>Dil:</b> ${esc(i.dil_sarti)}</p>` : ""}
      </div>
    </details>`;
}

/** Son 7 günde otomatik eklenen ilanlar "Yeni" rozeti alır. */
function yeniRozeti(i) {
  if (!i.otomatik || !i.eklenme_tarihi || gunFarki(i.eklenme_tarihi, BUGUN) > 7) return "";
  return ` <span class="rozet rozet-yeni" title="${tarihYaz(i.eklenme_tarihi)} tarihinde otomatik eklendi. Bilgileri ilan metninden kontrol edin.">Yeni</span>`;
}

function kurumHucre(i) {
  return `<div class="font-semibold text-slate-900">${esc(i.kurum)}${yeniRozeti(i)}</div>
    ${i.gorev_yeri ? `<div class="text-xs text-slate-500">${esc(i.gorev_yeri)}</div>` : ""}
    <div class="text-[11px] text-slate-400 mt-0.5">${esc(i.alt_kategori)}</div>`;
}

function adetMetni(i) {
  return i.adet_belirsiz ? `<span title="İlanda adet belirtilmemiş">—</span>` : i.adet;
}

function listeyiCiz() {
  const liste = sirala(suz());
  const toplam = liste.reduce((t, i) => t + (i.adet ?? 0), 0);
  $("#sonuc-ozet").textContent = `${liste.length} ilan · ${toplam.toLocaleString("tr-TR")} kontenjan gösteriliyor`;
  $("#bos").classList.toggle("hidden", liste.length > 0);

  $("#tablo").innerHTML = liste
    .map((i) => `
      <tr class="align-top ${i._durum === "kapandi" ? "kapali" : ""}">
        <td class="px-3 py-3">${rozet(i)}</td>
        <td class="px-3 py-3 min-w-[12rem]">${kurumHucre(i)}</td>
        <td class="px-3 py-3 min-w-[12rem]">
          <div class="cok-satir">${esc(i.unvan)}</div>
          <div class="mt-1"><span class="etiket">${esc(HAVUZ[i.havuz_tipi])}</span></div>
        </td>
        <td class="px-3 py-3 text-right font-semibold tabular-nums">${adetMetni(i)}</td>
        <td class="px-3 py-3 whitespace-nowrap text-xs">
          <div><span class="text-slate-400">İlan:</span> ${tarihYaz(i.yayim_tarihi)}</div>
          <div><span class="text-slate-400">Başlangıç:</span> ${tarihYaz(i.basvuru_baslangic)}</div>
          <div class="font-semibold"><span class="text-slate-400 font-normal">Son gün:</span> ${tarihYaz(i.basvuru_bitis)}</div>
        </td>
        <td class="px-3 py-3 min-w-[14rem]">${kpssMetni(i)}${detay(i)}</td>
        <td class="px-3 py-3 text-xs">${kaynaklar(i)}</td>
      </tr>`)
    .join("");

  $("#liste").innerHTML = liste
    .map((i) => `
      <article class="bg-white rounded-xl border border-slate-200 p-4 ${i._durum === "kapandi" ? "opacity-70" : ""}">
        <div class="flex items-start justify-between gap-3">
          <div>${kurumHucre(i)}</div>
          <div class="text-right shrink-0">${rozet(i)}</div>
        </div>
        <div class="mt-2 text-sm cok-satir">${esc(i.unvan)}</div>
        <div class="mt-2 flex flex-wrap gap-1.5 text-xs">
          <span class="etiket">${i.adet_belirsiz ? "Adet belirtilmemiş" : `${i.adet} kişi`}</span>
          <span class="etiket">${esc(HAVUZ[i.havuz_tipi])}</span>
          ${kpssMetni(i)}
        </div>
        <div class="mt-2 text-xs text-slate-600">
          Son başvuru: <b>${tarihYaz(i.basvuru_bitis)}</b> · İlan: ${tarihYaz(i.yayim_tarihi)}
        </div>
        ${detay(i)}
        <div class="mt-2 text-xs flex flex-wrap gap-x-4 gap-y-1">${kaynaklar(i).replaceAll("<br>", "")}</div>
      </article>`)
    .join("");
}

function segmentleriGuncelle() {
  $$(".segment").forEach((seg) => {
    const ad = seg.dataset.filtre;
    seg.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.deger === durum[ad])));
  });
}

function ciz() {
  segmentleriGuncelle();
  kartlariCiz();
  listeyiCiz();
}

// ---------------------------------------------------------------- olaylar
function baglan() {
  $$(".segment").forEach((seg) =>
    seg.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      durum[seg.dataset.filtre] = b.dataset.deger;
      ciz();
    }),
  );

  $("#kartlar").addEventListener("click", (e) => {
    const k = e.target.closest("[data-kategori]");
    if (!k) return;
    durum.kategori = k.dataset.kategori;
    ciz();
  });

  $("#ara").addEventListener("input", (e) => {
    durum.ara = e.target.value;
    ciz();
  });

  const puanGirdisi = $("#puan");
  const kayitli = localStorage.getItem("kpssPuan");
  if (kayitli) puanGirdisi.value = kayitli;
  const puanOku = () => {
    const v = puanGirdisi.value.replace(",", ".").trim();
    durum.puan = v === "" || isNaN(+v) ? null : +v;
    localStorage.setItem("kpssPuan", v);
  };
  puanOku();
  puanGirdisi.addEventListener("input", () => {
    puanOku();
    ciz();
  });

  $("#kpsssiz").addEventListener("change", (e) => {
    durum.kpsssiz = e.target.checked;
    ciz();
  });

  $("#sirala").addEventListener("change", (e) => {
    durum.sirala = e.target.value;
    ciz();
  });
}

// ---------------------------------------------------------------- başlat
const BUGUN = bugunTR();

async function basla() {
  try {
    const yanit = await fetch(VERI_YOLU, { cache: "no-cache" });
    if (!yanit.ok) throw new Error(`HTTP ${yanit.status}`);
    const veri = await yanit.json();
    ILANLAR = veri.ilanlar.map((i) => ({
      ...i,
      _durum: basvuruDurumu(i, BUGUN),
      _aranan: kucult([i.kurum, i.gorev_yeri, i.unvan].join(" ")),
    }));
    if (veri.guncelleme) $("#guncelleme").textContent = `Son güncelleme: ${tarihYaz(veri.guncelleme)}.`;
  } catch (err) {
    $("#sonuc-ozet").textContent = `İlanlar yüklenemedi (${err.message}).`;
    return;
  }
  baglan();
  ciz();
}

basla();
