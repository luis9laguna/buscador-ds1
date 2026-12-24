/* Frontend limpio y mobile-first — Buscador Inmobiliario DS1 */

const state = {
  comunasCatalog: [],
  comunasInDb: [],
  filterComunas: [],
  selectedComunas: [
    "conchali", "quinta-normal", "la-florida", "san-miguel", "penalolen",
    "recoleta", "independencia", "renca", "quilicura", "maipu",
    "santiago", "macul", "nunoa", "la-reina",
  ],
  benchmarks: [],
  ufClp: 41614,
  financeConfig: null,
  scoreConfig: null,
  editingComunaWeights: {},
  cloudMode: false,
  items: [],
  visibleLimit: 30,
  compareIds: [],
  pollTimer: null,
  toastTimer: null,
  activeModalPropId: null,
};

const $ = (id) => document.getElementById(id);

function syncBodyScrollLock() {
  const anyOpen = Array.from(document.querySelectorAll(".modal")).some((m) => !m.classList.contains("hidden"));
  document.documentElement.classList.toggle("modal-open", anyOpen);
  document.body.classList.toggle("modal-open", anyOpen);
}

function openModal(id) {
  $(id).classList.remove("hidden");
  syncBodyScrollLock();
}

function closeModal(id) {
  $(id).classList.add("hidden");
  syncBodyScrollLock();
}

function fmtCLP(val) {
  if (val === null || val === undefined || isNaN(val)) return "—";
  const n = Math.round(Number(val));
  return (n < 0 ? "-" : "") + "$" + Math.abs(n).toLocaleString("es-CL");
}

function fmtK(val) {
  if (val === null || val === undefined || isNaN(val)) return "—";
  const n = Math.round(Number(val));
  if (Math.abs(n) >= 1000000) return (n < 0 ? "-" : "") + "$" + (Math.abs(n) / 1e6).toFixed(1) + "M";
  if (Math.abs(n) >= 1000) return (n < 0 ? "-" : "") + "$" + Math.round(Math.abs(n) / 1000) + "k";
  return fmtCLP(n);
}

function fmtUF(val, decimals = 0) {
  if (val === null || val === undefined || isNaN(val)) return "—";
  return "UF " + Number(val).toLocaleString("es-CL", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
}

function fmtDate(iso) {
  if (!iso) return "—";
  try { return new Date(iso).toLocaleString("es-CL", { dateStyle: "short", timeStyle: "short" }); }
  catch { return iso; }
}

function escHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function showToast(message, actionLabel = null, onAction = null) {
  const box = $("toastBox");
  if (!box) return;
  if (state.toastTimer) clearTimeout(state.toastTimer);
  box.innerHTML = `<span>${escHtml(message)}</span>`;
  if (actionLabel && onAction) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = actionLabel;
    btn.addEventListener("click", () => {
      box.classList.add("hidden");
      onAction();
    });
    box.appendChild(btn);
  }
  box.classList.remove("hidden");
  state.toastTimer = setTimeout(() => box.classList.add("hidden"), 4800);
}

/* ---------- SIMULADOR DS1 ---------- */
function applyFinanceConfigToUI(cfg) {
  if (!cfg) return;
  state.financeConfig = cfg;
  $("finSavingsUf").value = cfg.savings_uf ?? 200;
  $("finSubsidyMode").value = cfg.subsidy_mode ?? "auto";
  $("finRateUsed").value = cfg.rate_used_pct ?? 5.0;
  $("finNewDiscount").value = cfg.new_rate_discount_pct ?? 1.0;
  $("finYears").value = String(cfg.loan_years ?? 30);
  $("finMaxDivDepto").value = cfg.max_dividend_depto_clp ?? 400000;
  $("finIdealDivDepto").value = cfg.ideal_dividend_depto_clp ?? 350000;
  $("finMaxDivCasa").value = cfg.max_dividend_casa_clp ?? 470000;
  $("finMinPriceUf").value = cfg.min_price_uf ?? 1400;
  $("finL7MaxM").value = cfg.l7_max_distance_m ?? 800;
  $("finAllow2dT2").checked = cfg.allow_2d_under_t2 !== false;
  $("finExcludeBlocks").checked = cfg.exclude_blocks !== false;
  $("finParkingStrict").checked = cfg.require_parking_strict !== false;
}

function readFinanceConfigFromUI() {
  return {
    savings_uf: Number($("finSavingsUf").value) || 200,
    subsidy_mode: $("finSubsidyMode").value || "auto",
    t3_subsidy_uf: 250,
    t4_subsidy_uf: 400,
    rate_used_pct: Number($("finRateUsed").value) || 5.0,
    new_rate_discount_pct: Number($("finNewDiscount").value) || 1.0,
    loan_years: Number($("finYears").value) || 30,
    include_insurance: false,
    max_dividend_depto_clp: Number($("finMaxDivDepto").value) || 400000,
    ideal_dividend_depto_clp: Number($("finIdealDivDepto").value) || 350000,
    max_dividend_casa_clp: Number($("finMaxDivCasa").value) || 470000,
    min_price_uf: Number($("finMinPriceUf").value) || 1400,
    l7_max_distance_m: Number($("finL7MaxM").value) || 800,
    maipu_require_metro: false,
    allow_2d_under_t2: $("finAllow2dT2").checked,
    exclude_blocks: $("finExcludeBlocks").checked,
    require_parking_strict: $("finParkingStrict").checked,
  };
}

async function saveAndRecalculateFinance() {
  const resp = await fetch("/api/finance-config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(readFinanceConfigFromUI()),
  });
  if (resp.ok) {
    state.financeConfig = await resp.json();
    closeModal("financeModal");
    await loadProperties();
    showToast("✅ Plan DS1 recalculado");
  }
}

/* ---------- AJUSTE Y DESGLOSE DE PUNTAJE ---------- */
function getComunaNameBySlug(slug) {
  const f = state.comunasCatalog.find((c) => c.slug === slug);
  if (f) return f.name;
  const f2 = state.comunasInDb.find((c) => c.slug === slug);
  return f2 ? f2.name : slug;
}

function renderScoreItemsHtml(p, showHeader = true) {
  const items = p.score_items || [];
  if (!items.length) return "";
  const raw = p.score_raw ?? p.opportunity_score;
  const max = p.score_max ?? 100;
  const normNote = max !== 100 ? ` → ${p.opportunity_score}/100` : "";

  const rowsHtml = items.map((it) => {
    const ratio = it.max_pts > 0 ? it.pts / it.max_pts : 0;
    const pct = Math.max(0, Math.min(100, Math.round(ratio * 100)));
    const cls = ratio >= 0.72 ? "s-good" : ratio >= 0.35 ? "s-mid" : "s-low";
    return `
      <div class="score-row">
        <div class="score-row-top">
          <div class="score-row-label"><strong>${escHtml(it.label)}:</strong> <span>${escHtml(it.detail)}</span></div>
          <div class="score-row-pts ${cls}">${it.pts}/${it.max_pts} pts</div>
        </div>
        <div class="score-bar-bg"><div class="score-bar-fill ${cls}" style="width:${pct}%"></div></div>
      </div>`;
  }).join("");

  return `
    <div class="score-breakdown-box">
      ${showHeader ? `<div class="score-breakdown-head"><strong>⭐ Desglose de puntaje</strong><strong>${raw}/${max} pts${normNote}</strong></div>` : ""}
      ${rowsHtml}
    </div>`;
}

function applyScoreConfigToUI(scfg) {
  if (!scfg) return;
  state.scoreConfig = scfg;
  $("scBedrooms").value = scfg.w_bedrooms ?? 21;
  $("scParking").value = scfg.w_parking ?? 16;
  $("scMetro").value = scfg.w_metro ?? 19;
  $("scTypeGgcc").value = scfg.w_type_ggcc ?? 11;
  $("scSurface").value = scfg.w_surface ?? 6;
  $("scPrice").value = scfg.w_price ?? 17;
  state.editingComunaWeights = { ...(scfg.comuna_weights || { conchali: 10, "quinta-normal": 6, "la-florida": 3 }) };
  renderScoreComunasEditor();
  updateScoreLiveTotal();
}

function renderScoreComunasEditor() {
  const listEl = $("scoreComunasList");
  if (!listEl) return;
  const entries = Object.entries(state.editingComunaWeights).sort((a, b) => Number(b[1]) - Number(a[1]));
  if (!entries.length) {
    listEl.innerHTML = `<p class="muted">Sin comunas con bono extra (todas 0 pts).</p>`;
  } else {
    listEl.innerHTML = entries.map(([slug, pts]) => `
      <div class="score-comuna-row" data-slug="${escHtml(slug)}">
        <strong>${escHtml(getComunaNameBySlug(slug))}</strong>
        <div class="score-comuna-row-right">
          <input type="number" class="input score-cfg-input sc-comuna-pts" data-slug="${escHtml(slug)}" min="0" max="50" value="${Number(pts)}" />
          <span class="muted">pts</span>
          <button type="button" class="btn-icon sc-comuna-del" data-slug="${escHtml(slug)}" title="Quitar">✕</button>
        </div>
      </div>`).join("");

    listEl.querySelectorAll(".sc-comuna-pts").forEach((inp) => {
      inp.addEventListener("input", () => {
        const s = inp.dataset.slug;
        const val = Math.max(0, Math.min(50, Math.round(Number(inp.value) || 0)));
        state.editingComunaWeights[s] = val;
        updateScoreLiveTotal();
      });
    });
    listEl.querySelectorAll(".sc-comuna-del").forEach((btn) => {
      btn.addEventListener("click", () => {
        delete state.editingComunaWeights[btn.dataset.slug];
        renderScoreComunasEditor();
        updateScoreLiveTotal();
      });
    });
  }

  // Rellenar selector de comunas disponibles que aún no están en la lista
  const sel = $("scNewComunaSelect");
  if (sel) {
    const pool = (state.comunasInDb.length ? state.comunasInDb : state.comunasCatalog)
      .filter((c) => c.slug !== "estacion-central" && !(c.slug in state.editingComunaWeights))
      .sort((a, b) => a.name.localeCompare(b.name, "es"));
    sel.innerHTML = pool.length
      ? pool.map((c) => `<option value="${escHtml(c.slug)}">${escHtml(c.name)}</option>`).join("")
      : `<option value="">Todas agregadas</option>`;
  }
}

function updateScoreLiveTotal() {
  const num = (id) => Math.max(0, Math.min(50, Math.round(Number($(id).value) || 0)));
  const comVals = Object.values(state.editingComunaWeights).map((v) => Math.max(0, Math.round(Number(v) || 0)));
  const maxCom = comVals.length ? Math.max(...comVals) : 0;
  const total = num("scBedrooms") + num("scParking") + num("scMetro") + num("scTypeGgcc") + num("scSurface") + num("scPrice") + maxCom;

  $("scComunaMaxLabel").textContent = `${maxCom} pts`;
  const badge = $("scoreTotalBadge");
  badge.textContent = `${total} pts`;
  badge.classList.toggle("non-100", total !== 100);
  $("scoreTotalHint").textContent = total === 100
    ? "Suma exacta de 100 pts: cada bloque aporta sus puntos directos sin reescalar."
    : `Suma ${total} pts: la nota final de cada tarjeta se normalizará automáticamente sobre 100.`;
}

function readScoreConfigFromUI() {
  const num = (id) => Math.max(0, Math.min(50, Math.round(Number($(id).value) || 0)));
  const cleanComunas = {};
  for (const [slug, val] of Object.entries(state.editingComunaWeights)) {
    const v = Math.max(0, Math.min(50, Math.round(Number(val) || 0)));
    if (v > 0) cleanComunas[slug] = v;
  }
  return {
    w_bedrooms: num("scBedrooms"),
    w_parking: num("scParking"),
    w_metro: num("scMetro"),
    w_type_ggcc: num("scTypeGgcc"),
    w_surface: num("scSurface"),
    w_price: num("scPrice"),
    comuna_weights: cleanComunas,
  };
}

function openScoreConfigModal() {
  applyScoreConfigToUI(state.scoreConfig || {
    w_bedrooms: 21, w_parking: 16, w_metro: 19, w_type_ggcc: 11, w_surface: 6, w_price: 17,
    comuna_weights: { conchali: 10, "quinta-normal": 6, "la-florida": 3 },
  });
  openModal("scoreConfigModal");
}

async function saveScoreConfig() {
  const resp = await fetch("/api/score-config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(readScoreConfigFromUI()),
  });
  if (resp.ok) {
    state.scoreConfig = await resp.json();
    closeModal("scoreConfigModal");
    await loadProperties();
    showToast("🏆 Puntajes guardados y recalculados");
  }
}

async function resetScoreConfig() {
  const resp = await fetch("/api/score-config/reset", { method: "POST" });
  if (resp.ok) {
    const cfg = await resp.json();
    applyScoreConfigToUI(cfg);
    await loadProperties();
    showToast("↺ Puntajes restaurados por defecto");
  }
}

window.openScoreDetailModal = function (id) {
  const p = state.items.find((x) => x.id === id);
  if (!p) return;
  state.activeModalPropId = id;
  const raw = p.score_raw ?? p.opportunity_score;
  const max = p.score_max ?? 100;
  $("scoreDetailTitle").textContent = max === 100
    ? `⭐ Puntaje: ${p.opportunity_score}/100 pts`
    : `⭐ Puntaje: ${p.opportunity_score}/100 (${raw}/${max} pts)`;
  $("scoreDetailSubtitle").textContent = `${p.comuna} · ${fmtUF(p.price_uf, 0)} · ${p.title}`;
  $("scoreDetailBody").innerHTML = renderScoreItemsHtml(p, false);
  openModal("scoreDetailModal");
};

/* ---------- COMUNAS ---------- */
function renderSelectedComunas() {
  const wrap = $("selectedComunas");
  wrap.innerHTML = "";
  for (const slug of state.selectedComunas) {
    const found = state.comunasCatalog.find((c) => c.slug === slug);
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.innerHTML = `${escHtml(found ? found.name : slug)} <button type="button">×</button>`;
    chip.querySelector("button").addEventListener("click", () => {
      state.selectedComunas = state.selectedComunas.filter((s) => s !== slug);
      renderSelectedComunas();
    });
    wrap.appendChild(chip);
  }
}

function addComuna(inputVal) {
  const raw = (inputVal || "").trim();
  if (!raw) return;
  const low = raw.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const found = state.comunasCatalog.find(
    (c) => c.slug === low || c.name.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "") === low
  );
  const slug = found ? found.slug : low.replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  if (slug && !state.selectedComunas.includes(slug)) {
    state.selectedComunas.push(slug);
    renderSelectedComunas();
  }
}

function renderFilterComunaChips() {
  const wrap = $("filterComunaChips");
  if (!wrap) return;
  const excl = new Set(["estacion-central"]);
  const priority = { "conchali": 1, "quinta-normal": 2, "la-florida": 3 };
  const visible = state.comunasInDb
    .filter((c) => !excl.has(c.slug))
    .sort((a, b) => {
      const pa = priority[a.slug] || 99;
      const pb = priority[b.slug] || 99;
      if (pa !== pb) return pa - pb;
      return a.name.localeCompare(b.name, "es");
    });

  const allActive = state.filterComunas.length === 0;
  let html = `<button type="button" class="comuna-filter-pill ${allActive ? "active" : ""}" data-slug="">Todas</button>`;
  html += visible
    .map((c) => {
      const act = state.filterComunas.includes(c.slug);
      return `<button type="button" class="comuna-filter-pill ${act ? "active" : ""}" data-slug="${escHtml(c.slug)}">${escHtml(c.name)}</button>`;
    })
    .join("");
  wrap.innerHTML = html;

  wrap.querySelectorAll(".comuna-filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      const slug = btn.dataset.slug;
      if (!slug) state.filterComunas = [];
      else if (state.filterComunas.includes(slug)) state.filterComunas = state.filterComunas.filter((s) => s !== slug);
      else state.filterComunas.push(slug);
      renderFilterComunaChips();
      loadProperties();
    });
  });
}

function updateActiveFiltersBadge() {
  let count = 0;
  if ($("fOperation").value !== "venta") count++;
  if ($("fTramo").value !== "todos") count++;
  if ($("fType").value !== "todos") count++;
  if ($("fCondition").value !== "todas") count++;
  if ($("fMetro").value !== "todas") count++;
  if ($("fPortal").value !== "todos") count++;
  if ($("fStatus") && $("fStatus").value) count++;
  ["fMinUf", "fMaxUf", "fMaxDiv", "fMinBeds", "fMinBaths", "fMinSurface", "fSearch"].forEach((id) => {
    if ($(id).value.trim()) count++;
  });
  ["fAuctions", "fFavs", "fDrops", "fAcceptsDs1"].forEach((id) => {
    if ($(id) && $(id).checked) count++;
  });

  const badge = $("activeFiltersBadge");
  if (count > 0) {
    badge.textContent = count;
    badge.classList.remove("hidden");
  } else {
    badge.classList.add("hidden");
  }

  $("btnQuickPlan").classList.toggle("active", $("fMeetsPlan").checked);
  $("btnQuickFavs").classList.toggle("fav-on", $("fFavs").checked);
}

/* ---------- API ---------- */
async function loadMeta(refreshUf = false) {
  const resp = await fetch(`/api/meta?refresh_uf=${refreshUf ? "true" : "false"}`);
  const data = await resp.json();
  state.ufClp = data.uf.value;
  state.comunasCatalog = data.comunas || [];
  state.benchmarks = data.rent_benchmarks || [];
  state.cloudMode = !!data.cloud_mode;
  applyFinanceConfigToUI(data.finance_config);
  applyScoreConfigToUI(data.score_config);

  $("ufValue").textContent = fmtCLP(data.uf.value);
  $("comunasDatalist").innerHTML = state.comunasCatalog.map((c) => `<option value="${escHtml(c.name)}"></option>`).join("");

  const st = data.stats || {};
  state.comunasInDb = st.comunas_in_db || [];
  $("hiddenCount").textContent = st.hidden || 0;
  $("menuFavCount").textContent = st.favorites || 0;
  $("dbStatsInline").textContent = `${st.ventas || 0} ventas · ${st.arriendos || 0} arriendos`;

  renderFilterComunaChips();
  renderSelectedComunas();

  if (data.auth_enabled) $("btnLogout").classList.remove("hidden");
  // En modo web/nube ocultar "Actualizar ofertas" del menú principal si no se usa Playwright
  if (state.cloudMode || !data.playwright_available) {
    $("menuScrape").classList.add("hidden");
    $("chkPI").checked = false;
    $("chkPI").disabled = true;
    $("piCloudNote").textContent = "(solo PC)";
    $("localBrowserOpts").classList.add("hidden");
  }

  updateScrapeUI(data.scrape);
  if (data.scrape && data.scrape.running) startPolling();
}

function buildFilterQuery() {
  const q = new URLSearchParams();
  q.set("operation", $("fOperation").value);
  q.set("condition", $("fCondition").value);
  q.set("property_type", $("fType").value);
  q.set("portal", $("fPortal").value);
  q.set("sort_by", $("fSort").value);
  q.set("metro_proximity", $("fMetro").value);
  q.set("subsidy_tramo", $("fTramo").value);
  q.set("deduplicate", $("fDedupe").checked ? "true" : "false");
  if (state.filterComunas.length) q.set("comuna_slugs", state.filterComunas.join(","));
  if ($("fMinUf").value) q.set("min_price_uf", $("fMinUf").value);
  if ($("fMaxUf").value) q.set("max_price_uf", $("fMaxUf").value);
  if ($("fMaxDiv").value) q.set("max_dividend_clp", $("fMaxDiv").value);
  if ($("fMinBeds").value) q.set("min_bedrooms", $("fMinBeds").value);
  if ($("fMinBaths").value) q.set("min_bathrooms", $("fMinBaths").value);
  if ($("fMinSurface").value) q.set("min_surface", $("fMinSurface").value);
  if ($("fSearch").value.trim()) q.set("search_text", $("fSearch").value.trim());
  if ($("fMeetsPlan").checked) q.set("only_meets_plan", "true");
  if ($("fAuctions").checked) q.set("only_auctions", "true");
  q.set("exclude_comunas", "estacion-central");
  if ($("fFavs").checked) q.set("only_favorites", "true");
  if ($("fDrops").checked) q.set("only_price_drops", "true");
  if ($("fStatus") && $("fStatus").value) q.set("status_filter", $("fStatus").value);
  if ($("fAcceptsDs1") && $("fAcceptsDs1").checked) q.set("only_accepts_ds1", "true");
  return q.toString();
}

function setLoading(isLoading, msg = "Cargando ofertas y calculando tu Plan DS1...") {
  const loader = $("loadingState");
  const grid = $("cardsGrid");
  const empty = $("emptyState");
  const more = $("loadMoreWrap");
  if (!loader) return;
  if (isLoading) {
    $("loadingTitle").textContent = msg;
    loader.classList.remove("hidden");
    grid.classList.add("hidden");
    empty.classList.add("hidden");
    more.classList.add("hidden");
  } else {
    loader.classList.add("hidden");
    grid.classList.remove("hidden");
  }
}

async function loadProperties() {
  updateActiveFiltersBadge();
  setLoading(true, "Calculando ofertas y subsidios DS1...");
  try {
    const resp = await fetch(`/api/properties?${buildFilterQuery()}`);
    const data = await resp.json();
    state.items = data.items || [];
    state.visibleLimit = 30;
    const s = data.summary || {};
    $("kpiCount").textContent = s.count || 0;
    $("kpiMinDiv").textContent = s.min_dividend_clp ? fmtK(s.min_dividend_clp) : "—";
    $("kpiMedianUf").textContent = s.median_price_uf ? fmtUF(s.median_price_uf, 0) : "—";
    setLoading(false);
    renderCards(state.items);
  } catch (err) {
    setLoading(false);
    showToast("⚠️ Error cargando datos, intenta recargar");
  }
}

function scoreClass(score) {
  if (score >= 78) return "score-high";
  if (score >= 62) return "score-mid";
  if (score >= 45) return "score-avg";
  return "score-low";
}

function tramoClass(code) {
  if (code === "ds1_t2") return "tramo-t2";
  if (code === "ds1_t3") return "tramo-t3";
  if (code === "ds1_t4") return "tramo-t4";
  return "tramo-none";
}

function buildWhatsappUrl(p) {
  const f = p.finance || {};
  const surf = p.surface_useful_m2 || p.surface_total_m2;
  const lines = [
    `🏠 *${p.title}*`,
    `📍 ${p.comuna} · ${p.property_type === "casa" ? "Casa" : "Depto"} ${p.condition === "proyecto" ? "Nuevo" : "Usado"}`,
    `💰 *${fmtUF(p.price_uf, 0)}* (${fmtCLP(p.price_clp)})`,
  ];
  const sp = [];
  if (p.bedrooms != null) sp.push(`${p.bedrooms}D`);
  if (p.bathrooms != null) sp.push(`${p.bathrooms}B`);
  if (surf) sp.push(`${surf} m²`);
  if (p.parking) sp.push(`${p.parking} Estac.`);
  if (sp.length) lines.push(`📐 ${sp.join(" · ")}`);
  if (f.applicable) {
    lines.push(`🏦 ${f.subsidy_label} (Sub ${fmtUF(f.subsidy_uf, 0)} + Pie ${fmtUF(f.savings_uf, 0)}) → *Dividendo est. ${fmtCLP(f.dividend_clp)}/mes*`);
    lines.push(`💼 Renta líq. banco (4×): ${fmtCLP(f.min_income_clp)}`);
  }
  if (p.estimated_rent_clp) lines.push(`📊 Arriendo seguro zona: ${fmtCLP(p.estimated_rent_clp)}/mes`);
  if (f.metro_future_l7) lines.push(`🚆 ${f.metro_future_l7}`);
  else if (f.metro_label) lines.push(`🚇 ${f.metro_label}`);
  if (f.google_maps_url) lines.push(`🗺️ Maps: ${f.google_maps_url}`);
  lines.push(`🔗 Aviso: ${p.url}`);
  return `https://wa.me/?text=${encodeURIComponent(lines.join("\n"))}`;
}

/* ---------- COMPARADOR ---------- */
function updateCompareBar() {
  const bar = $("compareBar");
  const count = state.compareIds.length;
  if (!count) {
    bar.classList.add("hidden");
    return;
  }
  bar.classList.remove("hidden");
  $("compareBarInfo").innerHTML = `<strong>${count}/3</strong> para comparar`;
  $("btnOpenCompare").disabled = count < 2;
}

window.toggleCompare = function (id) {
  if (state.compareIds.includes(id)) {
    state.compareIds = state.compareIds.filter((x) => x !== id);
  } else {
    if (state.compareIds.length >= 3) {
      showToast("Máximo 3 propiedades en el comparador");
      return;
    }
    state.compareIds.push(id);
  }
  updateCompareBar();
  renderCards(state.items);
};

function openCompareModal() {
  const selected = state.compareIds.map((id) => state.items.find((x) => x.id === id)).filter(Boolean);
  if (selected.length < 2) return;
  const minVal = (arr) => { const n = arr.filter((v) => v != null && !isNaN(v)); return n.length ? Math.min(...n) : null; };
  const maxVal = (arr) => { const n = arr.filter((v) => v != null && !isNaN(v)); return n.length ? Math.max(...n) : null; };

  const bestDiv = minVal(selected.map((p) => p.finance?.dividend_clp));
  const bestUfM2 = minVal(selected.map((p) => p.uf_per_m2));
  const bestMetro = minVal(selected.map((p) => p.finance?.metro_effective_distance_m));
  const bestCash = maxVal(selected.map((p) => p.finance?.net_rent_cashflow_clp));
  const bestM2Dorm = maxVal(selected.map((p) => p.finance?.m2_per_bedroom));

  const headers = selected.map((p) => `
    <td><div class="cmp-head-card">
      ${p.image_url ? `<img src="${escHtml(p.image_url)}" alt="" />` : ""}
      <strong><a href="${escHtml(p.url)}" target="_blank" rel="noopener" style="color:#f8fafc;text-decoration:none;">${escHtml(p.title)}</a></strong>
      <span class="muted">📍 ${escHtml(p.comuna)} · ${p.property_type === "casa" ? "Casa" : "Depto"}</span>
    </div></td>`).join("");
  const row = (lbl, cells) => `<tr><th>${lbl}</th>${cells.join("")}</tr>`;

  $("compareTableWrap").innerHTML = `
    <table class="cmp-table">
      <thead><tr><th>Propiedad</th>${headers}</tr></thead>
      <tbody>
        ${row("Precio", selected.map((p) => `<td><strong>${fmtUF(p.price_uf, 0)}</strong><br><span class="muted">${fmtCLP(p.price_clp)}</span></td>`))}
        ${row("Subsidio DS1", selected.map((p) => `<td><strong>${escHtml(p.finance?.subsidy_label || "—")}</strong><br>Sub ${fmtUF(p.finance?.subsidy_uf, 0)} · Créd ${fmtUF(p.finance?.loan_uf, 0)}</td>`))}
        ${row("Dividendo est.", selected.map((p) => `<td class="${p.finance?.dividend_clp === bestDiv ? "cmp-best" : ""}">${fmtCLP(p.finance?.dividend_clp)}/m<br><span class="muted">${p.finance?.interest_rate_pct ?? "—"}% · ${p.finance?.loan_years ?? 30}a</span></td>`))}
        ${row("Renta banco (4×)", selected.map((p) => `<td><strong>${fmtCLP(p.finance?.min_income_clp)}</strong></td>`))}
        ${row("Gastos op. + corr.", selected.map((p) => `<td>Op: ${fmtCLP(p.finance?.op_costs_clp)}<br><span class="muted">+Corr: ${fmtCLP(p.finance?.broker_fee_clp)}</span></td>`))}
        ${row("Arriendo / Flujo", selected.map((p) => {
          const cf = p.finance?.net_rent_cashflow_clp;
          return `<td class="${cf != null && cf === bestCash ? "cmp-best" : ""}">${fmtCLP(p.estimated_rent_clp)}/m<br>${cf != null ? (cf >= 0 ? "+" : "") + fmtCLP(cf) : "—"}</td>`;
        }))}
        ${row("Precio / m²", selected.map((p) => `<td class="${p.uf_per_m2 && p.uf_per_m2 === bestUfM2 ? "cmp-best" : ""}">${p.uf_per_m2 ? p.uf_per_m2 + " UF/m²" : "—"}</td>`))}
        ${row("Espacio", selected.map((p) => {
          const m2d = p.finance?.m2_per_bedroom;
          return `<td class="${m2d && m2d === bestM2Dorm ? "cmp-best" : ""}">${p.bedrooms ?? "—"}D/${p.bathrooms ?? "—"}B · ${p.surface_useful_m2 || p.surface_total_m2 || "—"} m²${m2d ? `<br><span class="muted">${m2d} m²/dorm</span>` : ""}</td>`;
        }))}
        ${row("Estac. / Bod.", selected.map((p) => `<td>${p.parking ? `🚗 ${p.parking}` : "Sin confirmar"}${p.storage ? " · 📦" : ""}</td>`))}
        ${row("Metro / L7", selected.map((p) => `<td class="${p.finance?.metro_effective_distance_m === bestMetro ? "cmp-best" : ""}">${escHtml(p.finance?.metro_label || "Sin GPS")}${p.finance?.metro_future_l7 ? `<br><span style="color:#c4b5fd;">🚆 ${escHtml(p.finance.metro_future_l7)}</span>` : ""}</td>`))}
        ${row("Acciones", selected.map((p) => `<td><div style="display:flex;gap:5px;flex-wrap:wrap;"><a class="btn btn-wa btn-sm" href="${escHtml(buildWhatsappUrl(p))}" target="_blank" rel="noopener">📲</a><a class="btn btn-secondary btn-sm" href="${escHtml(p.finance?.google_maps_url || "#")}" target="_blank" rel="noopener">🗺️</a><a class="btn btn-primary btn-sm" href="${escHtml(p.url)}" target="_blank" rel="noopener">↗</a></div></td>`))}
      </tbody>
    </table>`;
  openModal("compareModal");
}

/* ---------- TARJETAS COMPACTAS ---------- */
function renderCards(items) {
  const grid = $("cardsGrid");
  const empty = $("emptyState");
  const moreWrap = $("loadMoreWrap");

  if (!items.length) {
    grid.innerHTML = "";
    empty.classList.remove("hidden");
    moreWrap.classList.add("hidden");
    return;
  }
  empty.classList.add("hidden");

  const slice = items.slice(0, state.visibleLimit);
  const remaining = items.length - slice.length;
  if (remaining > 0) {
    moreWrap.classList.remove("hidden");
    $("btnLoadMore").textContent = `Cargar 30 más (quedan ${remaining})`;
  } else {
    moreWrap.classList.add("hidden");
  }

  const placeholderImg =
    "data:image/svg+xml;charset=utf-8," +
    encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200"><rect width="100%" height="100%" fill="#0f172a"/><text x="50%" y="50%" fill="#475569" font-family="sans-serif" font-size="16" text-anchor="middle">Sin foto</text></svg>`);

  const statusLabels = {
    revisar: "👀 Por revisar",
    contactado: "📞 Contactado",
    visita: "🗓️ Visita",
    gusto: "✅ Me gustó",
    ofertado: "📝 Ofertado",
  };

  grid.innerHTML = slice.map((p) => {
    const f = p.finance || {};
    const um = p.user_meta || {};
    const chk = um.checklist || {};
    const portalBadge = p.portal === "toctoc" ? `<span class="badge badge-toctoc">TOCTOC</span>` : `<span class="badge badge-pi">PI</span>`;
    let condBadge = "";
    if (p.operation === "arriendo") condBadge = `<span class="badge badge-arriendo">Arriendo</span>`;
    else if (p.condition === "proyecto") condBadge = `<span class="badge badge-proyecto">Nuevo -1%</span>`;
    const typeBadge = p.property_type === "casa" ? `<span class="badge badge-casa">Casa</span>` : "";
    const aucBadge = f.is_auction ? `<span class="badge badge-auction">🔨 ${escHtml(f.auction_type || "Remate")}</span>` : "";
    const newBadge = p.is_new_listing ? `<span class="badge badge-new">Reciente</span>` : "";
    const statusBadge = p.user_status && statusLabels[p.user_status]
      ? `<span class="badge badge-status st-${escHtml(p.user_status)}">${statusLabels[p.user_status]}</span>`
      : "";

    const surf = p.surface_useful_m2 || p.surface_total_m2;
    const specs = [];
    if (p.bedrooms != null) specs.push(`<span class="spec-chip">${p.bedrooms}D</span>`);
    if (p.bathrooms != null) specs.push(`<span class="spec-chip">${p.bathrooms}B</span>`);
    if (surf) specs.push(`<span class="spec-chip">${surf} m²${p.surface_verified ? " ✓" : ""}</span>`);
    if (p.parking || f.has_parking) specs.push(`<span class="spec-chip">🚗 ${p.parking || 1}${f.parking_verified ? " ✓" : ""}</span>`);
    if (p.gps_is_approx) {
      specs.push(`<span class="spec-chip chip-warn" title="Pin genérico de comuna — verificar dirección real">📍 Pin aprox.</span>`);
    } else if (f.metro_future_l7 && f.metro_source !== "manual") {
      specs.push(`<span class="spec-chip metro-l7">🚆 ${escHtml(f.l7_station || "L7")} · ${f.l7_walk_min}m</span>`);
    } else if (f.metro_station && f.metro_walk_min) {
      const mCls = f.metro_category === "muy_cerca" ? "metro-near" : f.metro_category === "cerca" ? "metro-mid" : "";
      specs.push(`<span class="spec-chip ${mCls}">🚇 ${escHtml(f.metro_station)} · ${f.metro_walk_min}m${f.metro_source === "manual" ? " ✓" : ""}</span>`);
    }
    if (p.is_negotiable && p.negotiable_label) specs.push(`<span class="spec-chip chip-neg">⏳ ${escHtml(p.negotiable_label)}</span>`);
    if (chk.accepts_ds1) specs.push(`<span class="spec-chip chip-ok">✅ DS1</span>`);
    if (chk.direct_owner) specs.push(`<span class="spec-chip chip-ok">🤝 Directo</span>`);
    if (p.duplicate_count > 1) specs.push(`<span class="spec-chip">🔗 ${p.duplicate_count} avisos</span>`);

    let ds1Html = "";
    if (f.applicable) {
      const divCls = f.is_ideal_dividend ? "div-ideal" : f.within_dividend_limit ? "div-ok" : "div-over";
      const boxCls = f.meets_plan ? "ok" : f.within_dividend_limit ? "" : "over";
      const cf = f.net_rent_cashflow_clp;
      const cfTxt = p.estimated_rent_clp
        ? `Arr. ${fmtK(p.estimated_rent_clp)} ${cf != null ? `<span class="${cf >= 0 ? "cf-pos" : ""}">(${cf >= 0 ? "+" : ""}${fmtK(cf)})</span>` : ""}`
        : `Crédito ${fmtUF(f.loan_uf, 0)}`;
      ds1Html = `
        <div class="ds1-compact ${boxCls}">
          <div class="ds1-row1">
            <span class="tramo-tag ${tramoClass(f.subsidy_code)}">${escHtml(f.subsidy_label)} · -${fmtUF(f.subsidy_uf, 0)}</span>
            <span class="div-amount ${divCls}">${fmtCLP(f.dividend_clp)}/m</span>
          </div>
          <div class="ds1-row2">
            <span>${cfTxt}</span>
            <span>Renta 4×: ${fmtK(f.min_income_clp)}</span>
          </div>
        </div>`;
    }

    const mainPrice = p.operation === "arriendo" && p.currency_original === "CLP"
      ? fmtCLP(p.price_clp) : fmtUF(p.price_uf, p.operation === "arriendo" ? 1 : 0);

    return `
      <article class="prop-card ${f.meets_plan ? "meets-plan" : ""} ${p.is_favorite ? "is-fav" : ""}">
        <div class="card-media">
          <img src="${escHtml(p.image_url || placeholderImg)}" alt="" loading="lazy" onerror="this.src='${placeholderImg}'" />
          <div class="card-badges">
            <div class="badge-stack">
              <div class="badge-group">${portalBadge}${condBadge}${typeBadge}${aucBadge}${newBadge}${statusBadge}</div>
              <button type="button" class="score-pill ${scoreClass(p.opportunity_score)} score-clickable" onclick="openScoreDetailModal(${p.id})" title="Ver cómo se calculó este puntaje">${p.opportunity_score} pts</button>
            </div>
            <button type="button" class="card-close-btn" onclick="hideProperty(${p.id})" title="Tachar / descartar">✕</button>
          </div>
        </div>
        <div class="card-body">
          <h3 class="card-title"><a href="${escHtml(p.url)}" target="_blank" rel="noopener">${escHtml(p.title)}</a></h3>
          <div class="card-sub">
            <span class="card-loc">📍 ${escHtml(p.comuna)}${p.uf_per_m2 ? ` · ${p.uf_per_m2} UF/m²` : ""}</span>
            <span class="price-main">${mainPrice}</span>
          </div>
          ${f.is_auction ? `<div class="auction-mini">🔨 ${escHtml(f.auction_type)}: revisar bases/ocupación</div>` : ""}
          ${ds1Html}
          <div class="specs-line">${specs.join("")}</div>
          ${p.notes ? `<div class="note-mini">📝 ${escHtml(p.notes)}</div>` : ""}
        </div>
        <div class="card-footer">
          <div class="card-actions">
            <button class="icon-btn ${p.is_favorite ? "fav-active" : ""}" onclick="toggleFavorite(${p.id}, ${!p.is_favorite})" title="Favorito">${p.is_favorite ? "⭐" : "☆"}</button>
            <button class="icon-btn ${state.compareIds.includes(p.id) ? "cmp-active" : ""}" onclick="toggleCompare(${p.id})" title="Comparar (hasta 3)">⚖️</button>
            <button class="icon-btn" onclick="openDetailModal(${p.id})" title="Ver detalle, Maps, WhatsApp y notas">ℹ️ Info</button>
          </div>
          <a class="btn btn-primary btn-sm" href="${escHtml(p.url)}" target="_blank" rel="noopener">Ver ↗</a>
        </div>
      </article>`;
  }).join("");
}

/* ---------- ACCIONES ---------- */
window.toggleFavorite = async function (id, nextVal) {
  await fetch(`/api/properties/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_favorite: nextVal }),
  });
  await Promise.all([loadProperties(), loadMeta()]);
  showToast(nextVal ? "⭐ Guardada en Favoritos" : "Quitada de Favoritos");
};

window.hideProperty = async function (id) {
  await fetch(`/api/properties/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_hidden: true }),
  });
  state.compareIds = state.compareIds.filter((x) => x !== id);
  updateCompareBar();
  await Promise.all([loadProperties(), loadMeta()]);
  showToast("✕ Tachada (queda en 🗑️ Tachadas)", "↩️ Deshacer", () => window.restorePropertySilent(id));
};

window.restorePropertySilent = async function (id) {
  await fetch(`/api/properties/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_hidden: false }),
  });
  await Promise.all([loadProperties(), loadMeta()]);
  showToast("↩️ Propiedad repuesta");
};

window.restoreProperty = async function (id) {
  await fetch(`/api/properties/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_hidden: false }),
  });
  await Promise.all([openHiddenModal(), loadProperties(), loadMeta()]);
};

async function openHiddenModal() {
  const data = await (await fetch("/api/properties/hidden")).json();
  const items = data.items || [];
  $("hiddenTableBody").innerHTML = items.length
    ? items.map((p) => `
      <tr>
        <td><strong>${escHtml(p.comuna)}</strong></td>
        <td>${fmtUF(p.price_uf, 0)}</td>
        <td>${p.bedrooms ?? "—"}D</td>
        <td><a href="${escHtml(p.url)}" target="_blank" rel="noopener" style="color:#93c5fd;">${escHtml(p.title)}</a></td>
        <td><button class="btn btn-secondary btn-sm" onclick="restoreProperty(${p.id})">↩️ Reponer</button></td>
      </tr>`).join("")
    : `<tr><td colspan="5" class="muted">No tienes propiedades tachadas.</td></tr>`;
  openModal("hiddenModal");
}

window.openDetailModal = async function (id) {
  const p = state.items.find((x) => x.id === id);
  if (!p) return;
  const f = p.finance || {};
  const um = p.user_meta || { status: "", overrides: {}, checklist: {} };
  const ov = um.overrides || {};
  const chk = um.checklist || {};

  state.activeModalPropId = id;
  $("modalTitle").textContent = p.title;
  $("modalLink").href = p.url;
  $("modalMaps").href = f.google_maps_url || "#";
  $("modalWhatsapp").href = buildWhatsappUrl(p);
  $("modalNotes").value = p.notes || "";
  $("modalStatus").value = um.status || "";
  $("chkAcceptsDs1").checked = !!chk.accepts_ds1;
  $("chkNoGhetto").checked = !!chk.no_ghetto;
  $("chkGoodLight").checked = !!chk.good_light;
  $("chkDocsOk").checked = !!chk.docs_ok;
  $("chkDirectOwner").checked = !!(chk.direct_owner || ov.direct_owner);

  $("ovParking").value = (ov.parking !== undefined && ov.parking !== null && ov.parking !== "") ? String(ov.parking) : "";
  $("ovSurface").value = (ov.surface_m2 !== undefined && ov.surface_m2 !== null) ? String(ov.surface_m2) : "";
  $("ovGgcc").value = (ov.ggcc_clp !== undefined && ov.ggcc_clp !== null) ? String(ov.ggcc_clp) : "";
  $("ovMetroM").value = (ov.metro_distance_m !== undefined && ov.metro_distance_m !== null) ? String(ov.metro_distance_m) : "";
  const activeOvCount = [ov.parking, ov.surface_m2, ov.ggcc_clp, ov.metro_distance_m].filter((v) => v !== undefined && v !== null && v !== "").length;
  $("overrideBadge").textContent = activeOvCount ? `(${activeOvCount} activo${activeOvCount > 1 ? "s" : ""})` : "";
  $("modalOverridesDetails").open = activeOvCount > 0;

  $("modalMeta").innerHTML = `<p class="muted"><strong>${escHtml(p.portal.toUpperCase())}</strong> · ${escHtml(p.comuna)} · ${fmtUF(p.price_uf, 0)} (${fmtCLP(p.price_clp)}) · Visto: ${fmtDate(p.first_seen_at)}${p.is_negotiable && p.negotiable_label ? ` · <strong>⏳ ${escHtml(p.negotiable_label)}</strong>` : ""}</p>`;

  if (f.applicable) {
    $("modalFinanceDetail").classList.remove("hidden");
    const ggccLabel = p.property_type === "casa"
      ? "Casa sin GGCC"
      : `Con GGCC ${f.ggcc_is_verified ? "verificados ✓" : "est."} (${fmtCLP(f.est_ggcc_clp)}): ~${fmtCLP(f.total_monthly_clp)}/mes`;
    const brokerTxt = f.is_direct_owner
      ? `<strong>$0 (Dueño directo ✓)</strong>`
      : p.condition === "proyecto"
        ? `<strong>$0 (Inmobiliaria)</strong>`
        : `<strong>${fmtCLP(f.broker_fee_clp)}</strong> <span class="muted">(2%+IVA)</span>`;
    const opLbl = f.op_costs_note || `~${f.op_costs_uf || 30} UF`;
    $("modalFinanceDetail").innerHTML = `
      <div><strong>${escHtml(f.subsidy_label)}</strong> — ${escHtml(f.subsidy_formula || "")}</div>
      <div>Pie (${fmtUF(f.savings_uf, 0)}) + Subsidio (${fmtUF(f.subsidy_uf, 1)}) = <strong>${fmtUF(f.total_down_uf, 1)}</strong> · Crédito: <strong>${fmtUF(f.loan_uf, 1)}</strong> (${f.ltv_pct}%)</div>
      <div>Dividendo est.: <strong>${fmtCLP(f.dividend_clp)}/mes</strong> (${f.interest_rate_pct}% a ${f.loan_years}a)</div>
      <div>${ggccLabel}</div>
      ${p.estimated_rent_clp ? `<div>Arriendo seguro zona: <strong>${fmtCLP(p.estimated_rent_clp)}/mes</strong> (${escHtml(p.estimated_rent_source || "")})</div>` : ""}
      <div class="cash-today-box">
        💵 <strong>Efectivo real necesario hoy:</strong><br>
        • Extra líquido (Gastos op. ${escHtml(opLbl)}: ${fmtCLP(f.op_costs_clp)} + Corredora: ${brokerTxt}): <strong>${fmtCLP(f.extra_cash_with_broker_clp)}</strong><br>
        • Total con tu ahorro (${fmtUF(f.savings_uf, 0)} ≈ ${fmtCLP(f.savings_clp)}): <strong>${fmtCLP(f.total_cash_today_clp)}</strong><br>
        <span class="muted">En DS1 T2/T3 los gastos op. los paga el comprador (solo T1 / DS19 sin deuda tiene aporte estatal).</span>
      </div>
      <div style="margin-top:6px;padding-top:6px;border-top:1px solid var(--border);">
        💼 <strong>Renta líquida banco aprox. (4×):</strong> ${fmtCLP(f.min_income_clp)}/mes<br>
        🚇 ${escHtml(f.metro_label || "Sin GPS")}${f.metro_future_l7 ? ` · <strong>🚆 ${escHtml(f.metro_future_l7)}</strong>` : ""}<br>
        🏢 ${escHtml(f.density_label || "")}${f.space_label ? ` · ${escHtml(f.space_label)}` : ""}
      </div>
      ${p.description_snippet ? `<p class="muted" style="margin-top:6px;"><em>Descripción:</em> ${escHtml(p.description_snippet)}</p>` : ""}`;
  } else {
    $("modalFinanceDetail").classList.add("hidden");
  }

  const breakdownHtml = renderScoreItemsHtml(p, true);
  const warns = (f.plan_warnings || []).map((w) => `<div class="note-mini">⚠️ ${escHtml(w)}</div>`).join("");
  $("modalHighlights").innerHTML = breakdownHtml + warns;

  const hdata = await (await fetch(`/api/properties/${id}/history`)).json();
  const hist = hdata.history || [];
  $("modalHistory").innerHTML = hist.length
    ? hist.map((h, i) => `<div class="history-item"><span>${fmtDate(h.recorded_at)} ${i === 0 ? "(inicial)" : ""}</span><strong>${fmtUF(h.price_uf, 1)} · ${fmtCLP(h.price_clp)}</strong></div>`).join("")
    : `<p class="muted">Sin cambios de precio todavía.</p>`;
  openModal("detailModal");
};

/* ---------- SCRAPER ---------- */
function getCurrentScrapeParams() {
  const propertyTypes = [];
  if ($("chkDepto").checked) propertyTypes.push("departamento");
  if ($("chkCasa").checked) propertyTypes.push("casa");
  const portals = [];
  if ($("chkToctoc").checked) portals.push("toctoc");
  if ($("chkPI").checked && !$("chkPI").disabled) portals.push("portalinmobiliario");
  return {
    comunas: [...state.selectedComunas],
    operation: $("scrapeOperation").value,
    condition: $("scrapeCondition").value,
    property_types: propertyTypes.length ? propertyTypes : ["departamento"],
    portals: portals.length ? portals : ["toctoc"],
    include_rent_comparison: $("chkRentCompare").checked,
    max_pages_pi: Math.max(1, Math.min(5, Number($("maxPagesPi").value) || 2)),
    pi_ds1_filter: $("chkPiDs1Filter").checked,
    headless: !$("chkVisibleBrowser").checked,
  };
}

function updateScrapeUI(status) {
  if (!status) return;
  const running = !!status.running;
  $("btnStartScrape").disabled = running;
  $("btnCancelScrape").classList.toggle("hidden", !running);
  if (running || (status.logs && status.logs.length)) {
    $("progressBox").classList.remove("hidden");
    $("progressStep").textContent = status.current_step || status.status;
    const st = status.stats || {};
    $("progressStats").textContent = `Total: ${st.total || 0} | Nuevos: ${st.new || 0} | Bajas: ${st.price_drops || 0}`;
    const pct = status.steps_total ? Math.min(100, Math.round((status.steps_done / status.steps_total) * 100)) : 0;
    $("progressBar").style.width = `${running && pct < 10 ? 10 : pct}%`;
    const logsEl = $("scrapeLogs");
    logsEl.textContent = (status.logs || []).join("\n");
    logsEl.scrollTop = logsEl.scrollHeight;
  }
  $("verifyBanner").classList.toggle("hidden", !status.waiting_for_user);
  if (status.waiting_for_user) $("verifyMessage").textContent = status.waiting_message;
}

function startPolling() {
  if (state.pollTimer) clearInterval(state.pollTimer);
  state.pollTimer = setInterval(async () => {
    const st = await (await fetch("/api/scrape/status")).json();
    updateScrapeUI(st);
    if (!st.running) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
      await Promise.all([loadMeta(), loadProperties()]);
    }
  }, 1400);
}

function openBenchModal() {
  $("benchTableBody").innerHTML = state.benchmarks.length
    ? state.benchmarks
        .filter((b) => b.bedrooms !== -1)
        .map((b) => `<tr><td><strong>${escHtml(b.comuna_name)}</strong></td><td>${escHtml(b.property_type)}</td><td>${b.bedrooms}D</td><td><strong>${fmtCLP(b.median_rent_clp)}</strong></td><td>${b.sample_count}</td></tr>`).join("")
    : `<tr><td colspan="5" class="muted">Sin datos.</td></tr>`;
  openModal("benchModal");
}

/* ---------- EVENTOS ---------- */
function closeMenu() { $("menuDropdown").classList.add("hidden"); }

function wireEvents() {
  $("btnMenu").addEventListener("click", (e) => {
    e.stopPropagation();
    $("menuDropdown").classList.toggle("hidden");
  });
  document.addEventListener("click", () => closeMenu());

  $("btnOpenFilters").addEventListener("click", () => openModal("filtersModal"));
  $("btnOpenFinance").addEventListener("click", () => openModal("financeModal"));

  $("menuScore").addEventListener("click", () => { closeMenu(); openScoreConfigModal(); });
  $("menuFavs").addEventListener("click", () => {
    closeMenu();
    $("fFavs").checked = !$("fFavs").checked;
    loadProperties();
  });
  $("menuHidden").addEventListener("click", () => { closeMenu(); openHiddenModal(); });
  $("menuBenchmarks").addEventListener("click", () => { closeMenu(); openBenchModal(); });
  $("menuBackup").addEventListener("click", () => { closeMenu(); openModal("backupModal"); });
  $("menuScrape").addEventListener("click", () => { closeMenu(); openModal("scrapeModal"); });
  $("menuExport").addEventListener("click", () => { closeMenu(); window.location.href = `/api/export?${buildFilterQuery()}`; });
  $("btnLogout").addEventListener("click", async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    window.location.href = "/login";
  });

  // Botones rápidos en la barra principal
  $("btnQuickPlan").addEventListener("click", () => {
    $("fMeetsPlan").checked = !$("fMeetsPlan").checked;
    loadProperties();
  });
  $("btnQuickFavs").addEventListener("click", () => {
    $("fFavs").checked = !$("fFavs").checked;
    loadProperties();
  });

  $("btnApplyFinance").addEventListener("click", saveAndRecalculateFinance);
  $("btnSaveScoreConfig").addEventListener("click", saveScoreConfig);
  $("btnResetScoreConfig").addEventListener("click", resetScoreConfig);
  ["scBedrooms", "scParking", "scMetro", "scTypeGgcc", "scSurface", "scPrice"].forEach((id) => {
    $(id).addEventListener("input", updateScoreLiveTotal);
  });
  $("btnAddScoreComuna").addEventListener("click", () => {
    const slug = $("scNewComunaSelect").value;
    const pts = Math.max(1, Math.min(50, Math.round(Number($("scNewComunaPts").value) || 5)));
    if (!slug) return;
    state.editingComunaWeights[slug] = pts;
    renderScoreComunasEditor();
    updateScoreLiveTotal();
  });
  $("btnScoreDetailAdjust").addEventListener("click", () => {
    closeModal("scoreDetailModal");
    openScoreConfigModal();
  });
  $("btnScoreDetailInfo").addEventListener("click", () => {
    const pid = state.activeModalPropId;
    closeModal("scoreDetailModal");
    if (pid) openDetailModal(pid);
  });

  // Scraper
  $("btnAddComuna").addEventListener("click", () => { addComuna($("comunaInput").value); $("comunaInput").value = ""; });
  $("comunaInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); addComuna($("comunaInput").value); $("comunaInput").value = ""; }
  });
  document.querySelectorAll(".chip-btn").forEach((b) => b.addEventListener("click", () => addComuna(b.dataset.comuna)));

  $("btnStartScrape").addEventListener("click", async () => {
    const params = getCurrentScrapeParams();
    if (!params.comunas.length) return alert("Agrega al menos una comuna.");
    const resp = await fetch("/api/scrape/start", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(params),
    });
    if (!resp.ok) return alert((await resp.json().catch(() => ({}))).detail || "Error al iniciar");
    updateScrapeUI(await resp.json());
    startPolling();
  });
  $("btnCancelScrape").addEventListener("click", () => fetch("/api/scrape/cancel", { method: "POST" }));
  $("btnResumeScrape").addEventListener("click", async () => {
    await fetch("/api/scrape/resume", { method: "POST" });
    $("verifyBanner").classList.add("hidden");
  });

  // Filtros reactivos
  const filterIds = [
    "fOperation", "fTramo", "fCondition", "fType", "fPortal", "fMetro", "fStatus", "fSort",
    "fMinUf", "fMaxUf", "fMaxDiv", "fMinBeds", "fMinBaths", "fMinSurface", "fSearch",
    "fMeetsPlan", "fDedupe", "fAuctions", "fFavs", "fDrops", "fAcceptsDs1",
  ];
  let debounce = null;
  filterIds.forEach((id) => {
    const el = $(id);
    const ev = el.tagName === "INPUT" && el.type !== "checkbox" ? "input" : "change";
    el.addEventListener(ev, () => {
      clearTimeout(debounce);
      debounce = setTimeout(loadProperties, ev === "input" ? 240 : 0);
    });
  });

  const resetAll = () => {
    $("fOperation").value = "venta";
    state.filterComunas = [];
    renderFilterComunaChips();
    $("fTramo").value = "todos";
    $("fCondition").value = "todas";
    $("fType").value = "todos";
    $("fPortal").value = "todos";
    $("fMetro").value = "todas";
    $("fStatus").value = "";
    $("fSort").value = "score_desc";
    ["fMinUf", "fMaxUf", "fMaxDiv", "fMinBeds", "fMinBaths", "fMinSurface", "fSearch"].forEach((i) => ($(i).value = ""));
    $("fMeetsPlan").checked = true;
    $("fDedupe").checked = true;
    ["fAuctions", "fFavs", "fDrops", "fAcceptsDs1"].forEach((i) => ($(i).checked = false));
    loadProperties();
  };
  $("btnResetFilters").addEventListener("click", resetAll);
  $("btnEmptyReset").addEventListener("click", resetAll);

  $("btnLoadMore").addEventListener("click", () => { state.visibleLimit += 30; renderCards(state.items); });
  $("btnOpenCompare").addEventListener("click", openCompareModal);
  $("btnClearCompare").addEventListener("click", () => { state.compareIds = []; updateCompareBar(); renderCards(state.items); });

  $("ufBadge").addEventListener("click", async () => {
    const val = prompt("Valor UF en CLP (vacío para actualizar online):", Math.round(state.ufClp));
    if (val === null) return;
    if (!val.trim()) { await loadMeta(true); await loadProperties(); return; }
    const num = Number(val.replace(/[^\d.]/g, ""));
    if (num > 10000) {
      await fetch("/api/uf", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ value: num }) });
      await Promise.all([loadMeta(), loadProperties()]);
    }
  });

  $("btnClearOverrides").addEventListener("click", () => {
    $("ovParking").value = "";
    $("ovSurface").value = "";
    $("ovGgcc").value = "";
    $("ovMetroM").value = "";
  });

  $("btnSaveNotes").addEventListener("click", async () => {
    if (!state.activeModalPropId) return;
    const overrides = {};
    if ($("ovParking").value !== "") overrides.parking = Number($("ovParking").value);
    if ($("ovSurface").value !== "") overrides.surface_m2 = Number($("ovSurface").value);
    if ($("ovGgcc").value !== "") overrides.ggcc_clp = Number($("ovGgcc").value);
    if ($("ovMetroM").value !== "") overrides.metro_distance_m = Number($("ovMetroM").value);
    if ($("chkDirectOwner").checked) overrides.direct_owner = true;

    const user_meta = {
      status: $("modalStatus").value || "",
      checklist: {
        accepts_ds1: $("chkAcceptsDs1").checked,
        no_ghetto: $("chkNoGhetto").checked,
        good_light: $("chkGoodLight").checked,
        docs_ok: $("chkDocsOk").checked,
        direct_owner: $("chkDirectOwner").checked,
      },
      overrides,
    };

    await fetch(`/api/properties/${state.activeModalPropId}`, {
      method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ notes: $("modalNotes").value, user_meta }),
    });
    closeModal("detailModal");
    await loadProperties();
    showToast("✅ Ficha actualizada y recalculada");
  });

  $("btnUploadBackup").addEventListener("click", async () => {
    const inp = $("backupFileInput");
    if (!inp.files || !inp.files.length) return alert("Selecciona un archivo inmobiliaria.db.");
    if (!confirm("¿Reemplazar la base actual con este archivo?")) return;
    const fd = new FormData();
    fd.append("file", inp.files[0]);
    const resp = await fetch("/api/backup/upload", { method: "POST", body: fd });
    if (!resp.ok) return alert((await resp.json().catch(() => ({}))).detail || "Error al subir.");
    closeModal("backupModal");
    await Promise.all([loadMeta(), loadProperties()]);
    showToast("💾 Base actualizada");
  });

  document.querySelectorAll("[data-close]").forEach((el) => {
    el.addEventListener("click", () => closeModal(el.dataset.close));
  });
}

(async function init() {
  setLoading(true, "Despertando servidor y cargando base de datos...");
  wireEvents();
  await loadMeta();
  await loadProperties();
})();
