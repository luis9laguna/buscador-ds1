/* Frontend del Buscador Inmobiliario Chile — Plan DS1 + Dividendo + Arriendo */

const state = {
  comunasCatalog: [],
  comunasInDb: [],
  filterComunas: [], // multi-select de comunas visibles ([] = todas)
  selectedComunas: [
    "conchali", "quinta-normal", "recoleta", "independencia", "renca",
    "quilicura", "maipu", "santiago", "la-florida", "macul",
    "nunoa", "la-reina",
  ],
  profiles: [],
  benchmarks: [],
  ufClp: 41614,
  financeConfig: null,
  items: [],
  visibleLimit: 30,
  compareIds: [],
  pollTimer: null,
  toastTimer: null,
  activeModalPropId: null,
};

const $ = (id) => document.getElementById(id);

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
  state.toastTimer = setTimeout(() => box.classList.add("hidden"), 5000);
}

function fmtCLP(val) {
  if (val === null || val === undefined || isNaN(val)) return "—";
  const n = Math.round(Number(val));
  const sign = n < 0 ? "-" : "";
  return sign + "$" + Math.abs(n).toLocaleString("es-CL");
}

function fmtUF(val, decimals = 0) {
  if (val === null || val === undefined || isNaN(val)) return "—";
  const n = Number(val);
  return "UF " + n.toLocaleString("es-CL", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
}

function fmtDate(iso) {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString("es-CL", { dateStyle: "short", timeStyle: "short" });
  } catch {
    return iso;
  }
}

function escHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/* ---------- SIMULADOR FINANCIERO DS1 ---------- */
function applyFinanceConfigToUI(cfg) {
  if (!cfg) return;
  state.financeConfig = cfg;
  $("finSavingsUf").value = cfg.savings_uf ?? 200;
  $("finSubsidyMode").value = cfg.subsidy_mode ?? "auto";
  $("finT3Sub").value = cfg.t3_subsidy_uf ?? 250;
  $("finT4Sub").value = cfg.t4_subsidy_uf ?? 400;
  $("finRateUsed").value = cfg.rate_used_pct ?? 4.5;
  $("finNewDiscount").value = cfg.new_rate_discount_pct ?? 1.0;
  $("finYears").value = String(cfg.loan_years ?? 30);
  $("finMaxDivDepto").value = cfg.max_dividend_depto_clp ?? 400000;
  $("finIdealDivDepto").value = cfg.ideal_dividend_depto_clp ?? 350000;
  $("finMaxDivCasa").value = cfg.max_dividend_casa_clp ?? 470000;
  $("finMinPriceUf").value = cfg.min_price_uf ?? 1400;
  $("finMaxMetroM").value = cfg.max_metro_distance_m ?? 2500;
  $("finAllow2dT2").checked = cfg.allow_2d_under_t2 !== false;
  $("finExcludeBlocks").checked = cfg.exclude_blocks !== false;
  $("finMaipuMetro").checked = cfg.maipu_require_metro !== false;
  $("finInsurance").checked = cfg.include_insurance !== false;
  $("finParkingStrict").checked = !!cfg.require_parking_strict;
}

function readFinanceConfigFromUI() {
  return {
    savings_uf: Number($("finSavingsUf").value) || 200,
    subsidy_mode: $("finSubsidyMode").value || "auto",
    t3_subsidy_uf: Number($("finT3Sub").value) || 250,
    t4_subsidy_uf: Number($("finT4Sub").value) || 400,
    rate_used_pct: Number($("finRateUsed").value) || 4.5,
    new_rate_discount_pct: Number($("finNewDiscount").value) || 1.0,
    loan_years: Number($("finYears").value) || 30,
    max_dividend_depto_clp: Number($("finMaxDivDepto").value) || 400000,
    ideal_dividend_depto_clp: Number($("finIdealDivDepto").value) || 350000,
    max_dividend_casa_clp: Number($("finMaxDivCasa").value) || 470000,
    min_price_uf: Number($("finMinPriceUf").value) || 1400,
    max_metro_distance_m: Number($("finMaxMetroM").value) || 2500,
    allow_2d_under_t2: $("finAllow2dT2").checked,
    exclude_blocks: $("finExcludeBlocks").checked,
    maipu_require_metro: $("finMaipuMetro").checked,
    include_insurance: $("finInsurance").checked,
    require_parking_strict: $("finParkingStrict").checked,
  };
}

async function saveAndRecalculateFinance() {
  const payload = readFinanceConfigFromUI();
  const resp = await fetch("/api/finance-config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (resp.ok) {
    state.financeConfig = await resp.json();
    await loadProperties();
  }
}

/* ---------- COMUNA CHIPS ---------- */
function renderSelectedComunas() {
  const wrap = $("selectedComunas");
  wrap.innerHTML = "";
  for (const slug of state.selectedComunas) {
    const found = state.comunasCatalog.find((c) => c.slug === slug);
    const label = found ? found.name : slug;
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.innerHTML = `${escHtml(label)} <button type="button" title="Quitar">×</button>`;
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

/* ---------- MULTI-COMUNA FILTER CHIPS ---------- */
function renderFilterComunaChips() {
  const wrap = $("filterComunaChips");
  if (!wrap) return;
  const excl = $("fExcludeGuetos").checked ? new Set(["estacion-central", "penalolen"]) : new Set();
  const visible = state.comunasInDb.filter((c) => !excl.has(c.slug));

  const allActive = state.filterComunas.length === 0;
  let html = `<button type="button" class="comuna-filter-pill ${allActive ? "active" : ""}" data-slug="">Todas (${visible.length})</button>`;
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
      if (!slug) {
        state.filterComunas = [];
      } else if (state.filterComunas.includes(slug)) {
        state.filterComunas = state.filterComunas.filter((s) => s !== slug);
      } else {
        state.filterComunas.push(slug);
      }
      renderFilterComunaChips();
      loadProperties();
    });
  });
}

/* ---------- API CALLS ---------- */
async function loadMeta(refreshUf = false) {
  const resp = await fetch(`/api/meta?refresh_uf=${refreshUf ? "true" : "false"}`);
  const data = await resp.json();
  state.ufClp = data.uf.value;
  state.comunasCatalog = data.comunas || [];
  state.benchmarks = data.rent_benchmarks || [];
  applyFinanceConfigToUI(data.finance_config);

  $("ufValue").textContent = fmtCLP(data.uf.value);
  $("ufBadge").title = `UF: ${fmtCLP(data.uf.value)} (${data.uf.source}) — Haz clic para editar manualmente`;

  const dl = $("comunasDatalist");
  dl.innerHTML = state.comunasCatalog.map((c) => `<option value="${escHtml(c.name)}"></option>`).join("");

  const st = data.stats || {};
  state.comunasInDb = st.comunas_in_db || [];
  $("hiddenCount").textContent = st.hidden || 0;
  renderFilterComunaChips();

  $("dbStatsInline").textContent =
    `Base local: ${st.ventas || 0} ventas · ${st.arriendos || 0} arriendos · ${st.favorites || 0} favoritos · ${st.hidden || 0} tachadas`;

  renderSelectedComunas();

  // Ajustes de modo nube / autenticación privada
  if (data.auth_enabled) {
    $("btnLogout").classList.remove("hidden");
  }
  if (data.gist_sync && data.gist_sync.enabled) {
    $("gistSyncBadge").classList.remove("hidden");
  }
  if (!data.playwright_available) {
    $("chkPI").checked = false;
    $("chkPI").disabled = true;
    $("piCloudNote").textContent = "(solo PC local)";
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
  if ($("fExcludeGuetos").checked) q.set("exclude_comunas", "estacion-central,penalolen");
  if ($("fParking").checked) q.set("require_parking", "true");
  if ($("fFavs").checked) q.set("only_favorites", "true");
  if ($("fDrops").checked) q.set("only_price_drops", "true");
  return q.toString();
}

async function loadProperties() {
  const qs = buildFilterQuery();
  const resp = await fetch(`/api/properties?${qs}`);
  const data = await resp.json();
  state.items = data.items || [];
  state.visibleLimit = 30;
  renderKPIs(data.summary || {});
  renderCards(state.items);
}

function renderKPIs(s) {
  $("kpiCount").textContent = s.count || 0;
  $("kpiMeetsPlan").textContent = s.meets_plan_count || 0;
  $("kpiMinDiv").textContent = s.min_dividend_clp ? `${fmtCLP(s.min_dividend_clp)}/m` : "—";
  $("kpiMedianUf").textContent = s.median_price_uf ? fmtUF(s.median_price_uf, 0) : "—";
  $("kpiMedianUfM2").textContent = s.median_uf_m2 ? `${s.median_uf_m2.toLocaleString("es-CL")} UF/m²` : "—";
  $("kpiMedianYield").textContent = s.median_yield_pct ? `${s.median_yield_pct}% anual` : "—";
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
  const specParts = [];
  if (p.bedrooms !== null && p.bedrooms !== undefined) specParts.push(`${p.bedrooms}D`);
  if (p.bathrooms !== null && p.bathrooms !== undefined) specParts.push(`${p.bathrooms}B`);
  if (surf) specParts.push(`${surf} m²`);
  if (p.parking) specParts.push(`${p.parking} Estac.`);
  if (specParts.length) lines.push(`📐 ${specParts.join(" · ")}`);

  if (f.applicable) {
    lines.push(
      `🏦 ${f.subsidy_label} (Sub ${fmtUF(f.subsidy_uf, 0)} + Pie ${fmtUF(f.savings_uf, 0)}) → *Dividendo est. ${fmtCLP(f.dividend_clp)}/mes* (${f.interest_rate_pct}% a ${f.loan_years}a)`
    );
    lines.push(`💼 Renta líq. banco aprox. (4x): ${fmtCLP(f.min_income_clp)}`);
  }
  if (p.estimated_rent_clp) {
    lines.push(`📊 Arriendo seguro zona: ${fmtCLP(p.estimated_rent_clp)}/mes`);
  }
  if (f.metro_future_l7) {
    lines.push(`🚆 ${f.metro_future_l7}`);
  } else if (f.metro_label) {
    lines.push(`🚇 ${f.metro_label}`);
  }
  if (f.google_maps_url) lines.push(`🗺️ Maps: ${f.google_maps_url}`);
  lines.push(`🔗 Aviso: ${p.url}`);
  return `https://wa.me/?text=${encodeURIComponent(lines.join("\n"))}`;
}

function updateCompareBar() {
  const bar = $("compareBar");
  const count = state.compareIds.length;
  if (count === 0) {
    bar.classList.add("hidden");
    return;
  }
  bar.classList.remove("hidden");
  $("compareBarInfo").innerHTML = `<strong>${count}/3</strong> propiedades seleccionadas para comparar${count < 2 ? " (elige al menos 2)" : ""}`;
  $("btnOpenCompare").disabled = count < 2;
}

window.toggleCompare = function (id) {
  if (state.compareIds.includes(id)) {
    state.compareIds = state.compareIds.filter((x) => x !== id);
  } else {
    if (state.compareIds.length >= 3) {
      alert("Puedes comparar hasta 3 propiedades a la vez. Quita una para agregar otra.");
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

  const minVal = (arr) => {
    const nums = arr.filter((v) => v !== null && v !== undefined && !isNaN(v));
    return nums.length ? Math.min(...nums) : null;
  };
  const maxVal = (arr) => {
    const nums = arr.filter((v) => v !== null && v !== undefined && !isNaN(v));
    return nums.length ? Math.max(...nums) : null;
  };

  const bestDiv = minVal(selected.map((p) => p.finance?.dividend_clp));
  const bestUfM2 = minVal(selected.map((p) => p.uf_per_m2));
  const bestMetro = minVal(selected.map((p) => p.finance?.metro_effective_distance_m));
  const bestCash = maxVal(selected.map((p) => p.finance?.net_rent_cashflow_clp));
  const bestM2Dorm = maxVal(selected.map((p) => p.finance?.m2_per_bedroom));

  const headers = selected
    .map(
      (p) => `
      <td>
        <div class="cmp-head-card">
          ${p.image_url ? `<img src="${escHtml(p.image_url)}" alt="" />` : ""}
          <strong><a href="${escHtml(p.url)}" target="_blank" rel="noopener" style="color:#f8fafc;text-decoration:none;">${escHtml(p.title)}</a></strong>
          <span class="muted">📍 ${escHtml(p.comuna)} · ${p.property_type === "casa" ? "Casa" : "Depto"} ${escHtml(p.condition)}</span>
        </div>
      </td>`
    )
    .join("");

  const row = (label, cells) => `<tr><th>${label}</th>${cells.join("")}</tr>`;

  const html = `
    <table class="cmp-table">
      <thead><tr><th>Propiedad</th>${headers}</tr></thead>
      <tbody>
        ${row("Precio", selected.map((p) => `<td><strong>${fmtUF(p.price_uf, 0)}</strong><br><span class="muted">${fmtCLP(p.price_clp)}</span></td>`))}
        ${row("Subsidio DS1", selected.map((p) => `<td><strong>${escHtml(p.finance?.subsidy_label || "—")}</strong><br>Sub: ${fmtUF(p.finance?.subsidy_uf, 0)} · Créd: ${fmtUF(p.finance?.loan_uf, 0)}</td>`))}
        ${row("Dividendo mensual est.", selected.map((p) => {
          const v = p.finance?.dividend_clp;
          return `<td class="${v !== null && v === bestDiv ? "cmp-best" : ""}">${fmtCLP(v)}/mes<br><span class="muted">${p.finance?.interest_rate_pct ?? "—"}% a ${p.finance?.loan_years ?? 30}a</span></td>`;
        }))}
        ${row("Renta líq. banco (4x)", selected.map((p) => `<td><strong>${fmtCLP(p.finance?.min_income_clp)}</strong></td>`))}
        ${row("Gastos op. + corredora", selected.map((p) => `<td>Op (~30 UF): ${fmtCLP(p.finance?.op_costs_clp)}<br><span class="muted">+Corredora (2%+IVA): ${fmtCLP(p.finance?.broker_fee_clp)}</span></td>`))}
        ${row("Arriendo seguro / Flujo", selected.map((p) => {
          const cf = p.finance?.net_rent_cashflow_clp;
          return `<td class="${cf !== null && cf === bestCash ? "cmp-best" : ""}">${fmtCLP(p.estimated_rent_clp)}/mes<br>Flujo: ${cf !== null && cf !== undefined ? (cf >= 0 ? "+" : "") + fmtCLP(cf) : "—"}</td>`;
        }))}
        ${row("Precio / m²", selected.map((p) => `<td class="${p.uf_per_m2 && p.uf_per_m2 === bestUfM2 ? "cmp-best" : ""}">${p.uf_per_m2 ? p.uf_per_m2 + " UF/m²" : "—"}</td>`))}
        ${row("Espacio (Dorm / m²)", selected.map((p) => {
          const m2d = p.finance?.m2_per_bedroom;
          return `<td class="${m2d && m2d === bestM2Dorm ? "cmp-best" : ""}">${p.bedrooms ?? "—"}D / ${p.bathrooms ?? "—"}B · ${p.surface_useful_m2 || p.surface_total_m2 || "—"} m²<br><span class="muted">${m2d ? m2d + " m²/dorm" : ""}</span></td>`;
        }))}
        ${row("Estacionamiento / Bodega", selected.map((p) => `<td>${p.parking ? `🚗 ${p.parking} confirmado` : "Sin confirmar"} ${p.storage ? "· 📦 Bodega" : ""}</td>`))}
        ${row("Cercanía Metro / L7", selected.map((p) => {
          const eff = p.finance?.metro_effective_distance_m;
          return `<td class="${eff && eff === bestMetro ? "cmp-best" : ""}">${escHtml(p.finance?.metro_label || "Sin GPS")}${p.finance?.metro_future_l7 ? `<br><span style="color:#c4b5fd;">🚆 ${escHtml(p.finance.metro_future_l7)}</span>` : ""}</td>`;
        }))}
        ${row("Acciones rápidas", selected.map((p) => `<td><div style="display:flex;gap:6px;flex-wrap:wrap;"><a class="btn btn-wa btn-sm" href="${escHtml(buildWhatsappUrl(p))}" target="_blank" rel="noopener">📲 WA</a><a class="btn btn-secondary btn-sm" href="${escHtml(p.finance?.google_maps_url || "#")}" target="_blank" rel="noopener">🗺️ Maps</a><a class="btn btn-primary btn-sm" href="${escHtml(p.url)}" target="_blank" rel="noopener">Aviso ↗</a></div></td>`))}
      </tbody>
    </table>`;
  $("compareTableWrap").innerHTML = html;
  $("compareModal").classList.remove("hidden");
}

function renderCards(items) {
  const grid = $("cardsGrid");
  const empty = $("emptyState");
  const moreWrap = $("loadMoreWrap");
  const counterEl = $("visibleCounterInline");
  if (!items.length) {
    grid.innerHTML = "";
    empty.classList.remove("hidden");
    if (moreWrap) moreWrap.classList.add("hidden");
    if (counterEl) counterEl.textContent = "0 ofertas";
    return;
  }
  empty.classList.add("hidden");

  const slice = items.slice(0, state.visibleLimit);
  const remaining = items.length - slice.length;
  if (counterEl) counterEl.textContent = `${items.length} ofertas`;
  if (moreWrap) {
    if (remaining > 0) {
      moreWrap.classList.remove("hidden");
      $("btnLoadMore").textContent = `Cargar más ofertas (mostrando ${slice.length} de ${items.length})`;
    } else {
      moreWrap.classList.add("hidden");
    }
  }

  const placeholderImg =
    "data:image/svg+xml;charset=utf-8," +
    encodeURIComponent(
      `<svg xmlns="http://www.w3.org/2000/svg" width="400" height="220"><rect width="100%" height="100%" fill="#0f172a"/><text x="50%" y="50%" fill="#475569" font-family="sans-serif" font-size="18" text-anchor="middle">Sin imagen</text></svg>`
    );

  grid.innerHTML = slice
    .map((p) => {
      const f = p.finance || {};
      const portalBadge =
        p.portal === "toctoc"
          ? `<span class="badge badge-toctoc">TOCTOC</span>`
          : `<span class="badge badge-pi">Portal Inmob.</span>`;

      let condBadge = "";
      if (p.operation === "arriendo") {
        condBadge = `<span class="badge badge-arriendo">Arriendo</span>`;
      } else if (p.condition === "usado") {
        condBadge = `<span class="badge badge-usado">Usado</span>`;
      } else if (p.condition === "proyecto") {
        condBadge = `<span class="badge badge-proyecto">Nuevo (-1% tasa)</span>`;
      }

      const typeBadge = p.property_type === "casa" ? `<span class="badge badge-casa">Casa</span>` : "";
      const auctionBadge = f.is_auction ? `<span class="badge badge-auction">🔨 ${escHtml(f.auction_type || "Remate")}</span>` : "";
      const auctionBanner = f.is_auction ? `<div class="auction-banner">🔨 ${escHtml(f.auction_alert || "Propiedad en remate / liquidación")}</div>` : "";

      const diffHtml =
        p.uf_m2_diff_pct !== null && p.uf_m2_diff_pct !== undefined
          ? `<span class="${p.uf_m2_diff_pct <= 0 ? "diff-good" : "diff-bad"}">${p.uf_m2_diff_pct > 0 ? "+" : ""}${p.uf_m2_diff_pct}% vs zona</span>`
          : `<span class="muted">Sin mediana</span>`;

      const surf = p.surface_useful_m2 || p.surface_total_m2;
      const specs = [];
      if (p.bedrooms !== null && p.bedrooms !== undefined) specs.push(`<span class="spec-pill">🛏 ${p.bedrooms}D</span>`);
      if (p.bathrooms !== null && p.bathrooms !== undefined) specs.push(`<span class="spec-pill">🚿 ${p.bathrooms}B</span>`);
      if (surf) specs.push(`<span class="spec-pill">📐 ${surf} m²</span>`);
      if (f.space_label) specs.push(`<span class="spec-pill">${escHtml(f.space_label)}</span>`);
      if (p.parking) specs.push(`<span class="spec-pill">🚗 ${p.parking} Estac.</span>`);
      if (p.storage) specs.push(`<span class="spec-pill">📦 Bod.</span>`);
      if (f.metro_label) {
        const mCls = f.metro_category === "muy_cerca" ? "metro-near" : f.metro_category === "cerca" ? "metro-mid" : "";
        specs.push(`<span class="spec-pill ${mCls}">🚇 ${escHtml(f.metro_label)}</span>`);
      }
      if (f.metro_future_l7) {
        specs.push(`<span class="spec-pill metro-l7">🚆 ${escHtml(f.metro_future_l7)}</span>`);
      }
      if (f.density_label) {
        const dCls = f.density_flag === "low" ? "density-low" : f.density_flag === "high_risk" ? "density-risk" : "";
        specs.push(`<span class="spec-pill ${dCls}">${f.density_flag === "low" ? "🏡" : "🏢"} ${escHtml(f.density_label)}</span>`);
      }

      // Bloque DS1 + Dividendo
      let ds1Html = "";
      if (f.applicable) {
        const divCls = f.is_ideal_dividend ? "div-ideal" : f.within_dividend_limit ? "div-ok" : "div-over";
        const boxCls = f.meets_plan ? "ok" : f.within_dividend_limit ? "" : "over";
        const cf = f.net_rent_cashflow_clp;
        let cfHtml = "";
        if (p.estimated_rent_clp) {
          const cfPos = cf >= 0;
          cfHtml = `
            <div class="cashflow-row ${cfPos ? "cashflow-pos" : "cashflow-neg"}">
              <span>Arriendo zona: <strong>${fmtCLP(p.estimated_rent_clp)}</strong></span>
              <span><strong>${cfPos ? "+" : ""}${fmtCLP(cf)}/mes</strong> ${cfPos ? "✅ se paga sola" : "vs div."}</span>
            </div>`;
        }
        const ggccNote =
          p.property_type === "casa"
            ? `Sin gastos comunes · Renta banco 4x: ${fmtCLP(f.min_income_clp)}`
            : `Con GGCC est.: ~${fmtCLP(f.total_monthly_clp)}/m · Renta banco 4x: ${fmtCLP(f.min_income_clp)}`;

        ds1Html = `
          <div class="ds1-box ${boxCls}">
            <div class="ds1-top">
              <span class="tramo-tag ${tramoClass(f.subsidy_code)}" title="${escHtml(f.subsidy_formula || "")}">
                ${escHtml(f.subsidy_label)} · Sub ${fmtUF(f.subsidy_uf, 0)}
              </span>
              <span class="ds1-subline">${f.interest_rate_pct}% a ${f.loan_years}a</span>
            </div>
            <div class="div-line">
              <span class="ds1-subline">Dividendo est.</span>
              <span class="div-amount ${divCls}">${fmtCLP(f.dividend_clp)}/mes</span>
            </div>
            <div class="ds1-subline">
              Pie+Sub: <strong>${fmtUF(f.total_down_uf, 0)}</strong> (${fmtUF(f.savings_uf, 0)} + ${fmtUF(f.subsidy_uf, 0)}) ·
              Crédito: <strong>${fmtUF(f.loan_uf, 0)}</strong> (${f.ltv_pct}%)
            </div>
            <div class="ds1-subline">${ggccNote}</div>
            ${cfHtml}
          </div>`;
      }

      const hlTags = (p.highlights || []).map(
        (h) => `<span class="hl-tag ${h.toLowerCase().includes("plan") || h.toLowerCase().includes("ideal") || h.toLowerCase().includes("se paga") ? "drop" : ""}">${escHtml(h)}</span>`
      );
      // Mostrar hasta 2 advertencias importantes del plan
      const warnTags = (f.plan_warnings || []).slice(0, 2).map(
        (w) => `<span class="hl-tag warn">⚠️ ${escHtml(w)}</span>`
      );

      const noteHtml = p.notes ? `<div class="note-preview">📝 ${escHtml(p.notes)}</div>` : "";
      const dedupHtml = p.duplicate_note ? `<div class="dedup-note">🔗 ${escHtml(p.duplicate_note)}</div>` : "";
      const mainPrice =
        p.operation === "arriendo" && p.currency_original === "CLP"
          ? fmtCLP(p.price_clp)
          : fmtUF(p.price_uf, p.operation === "arriendo" ? 1 : 0);
      const subPrice =
        p.operation === "arriendo" && p.currency_original === "CLP"
          ? fmtUF(p.price_uf, 1)
          : fmtCLP(p.price_clp);

      return `
        <article class="prop-card ${f.meets_plan ? "meets-plan" : ""} ${p.is_favorite ? "is-fav" : ""}" data-id="${p.id}">
          <div class="card-media">
            <img src="${escHtml(p.image_url || placeholderImg)}" alt="${escHtml(p.title)}" loading="lazy" onerror="this.src='${placeholderImg}'" />
            <div class="card-badges">
              <div class="badge-group">${portalBadge}${condBadge}${typeBadge}${auctionBadge}</div>
              <span class="score-pill ${scoreClass(p.opportunity_score)}">${p.opportunity_score}/100 · ${escHtml(p.opportunity_label)}</span>
            </div>
          </div>

          <div class="card-body">
            <div>
              <h3 class="card-title"><a href="${escHtml(p.url)}" target="_blank" rel="noopener">${escHtml(p.title)}</a></h3>
              <div class="card-loc">📍 ${escHtml(p.comuna)}${p.address && p.address !== p.title ? " · " + escHtml(p.address) : ""}</div>
            </div>

            <div class="price-row">
              <span class="price-main">${mainPrice}</span>
              <span class="price-sub">${subPrice}</span>
            </div>

            ${auctionBanner}
            ${ds1Html}

            <div class="metrics-box">
              <div class="metric-item">
                <span class="metric-label">Precio / m²</span>
                <span class="metric-val">${p.uf_per_m2 ? p.uf_per_m2.toLocaleString("es-CL") + " UF/m²" : "Sin m²"}</span>
              </div>
              <div class="metric-item">
                <span class="metric-label">vs Zona / Cap Rate</span>
                <span class="metric-val">${diffHtml}${p.gross_yield_pct ? ` · ${p.gross_yield_pct}%` : ""}</span>
              </div>
            </div>

            <div class="specs-row">${specs.join("")}</div>
            ${dedupHtml}
            ${hlTags.length || warnTags.length ? `<div class="highlights">${hlTags.join("")}${warnTags.join("")}</div>` : ""}
            ${noteHtml}
          </div>

          <div class="card-footer">
            <div class="card-actions">
              <button class="icon-btn ${p.is_favorite ? "fav-active" : ""}" onclick="toggleFavorite(${p.id}, ${p.is_favorite ? "false" : "true"})" title="Favorito">
                ${p.is_favorite ? "⭐" : "☆"}
              </button>
              <button class="icon-btn ${state.compareIds.includes(p.id) ? "cmp-active" : ""}" onclick="toggleCompare(${p.id})" title="Agregar al comparador lado a lado (hasta 3)">⚖️</button>
              <a class="icon-btn wa-btn" href="${escHtml(buildWhatsappUrl(p))}" target="_blank" rel="noopener" title="Enviar resumen por WhatsApp">📲 WA</a>
              <a class="icon-btn" href="${escHtml(f.google_maps_url || "#")}" target="_blank" rel="noopener" title="Inspeccionar calle/edificio en Google Maps">🗺️ Maps</a>
              <button class="icon-btn" onclick="openDetailModal(${p.id})" title="Gastos operacionales, historial y notas">📈</button>
              <button class="icon-btn" onclick="hideProperty(${p.id})" title="Tachar / enviar a descartadas">✕</button>
            </div>
            <a class="btn btn-primary btn-sm" href="${escHtml(p.url)}" target="_blank" rel="noopener">Ver ↗</a>
          </div>
        </article>
      `;
    })
    .join("");
}

/* ---------- ACCIONES SOBRE PROPIEDADES ---------- */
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
  showToast("✕ Propiedad tachada (guardada en 🗑️ Tachadas)", "↩️ Deshacer", () => {
    window.restorePropertySilent(id);
  });
};

window.restorePropertySilent = async function (id) {
  await fetch(`/api/properties/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_hidden: false }),
  });
  await Promise.all([loadProperties(), loadMeta()]);
  showToast("↩️ Propiedad repuesta en la lista");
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
  const resp = await fetch("/api/properties/hidden");
  const data = await resp.json();
  const items = data.items || [];
  const tbody = $("hiddenTableBody");
  tbody.innerHTML = items.length
    ? items
        .map(
          (p) => `
          <tr>
            <td><strong>${escHtml(p.comuna)}</strong></td>
            <td>${escHtml(p.property_type)}</td>
            <td>${fmtUF(p.price_uf, 0)}</td>
            <td>${p.bedrooms ?? "—"}D</td>
            <td><a href="${escHtml(p.url)}" target="_blank" rel="noopener" style="color:#93c5fd;">${escHtml(p.title)}</a></td>
            <td><button class="btn btn-secondary btn-sm" onclick="restoreProperty(${p.id})">↩️ Reponer</button></td>
          </tr>`
        )
        .join("")
    : `<tr><td colspan="6" class="muted">No tienes propiedades tachadas todavía.</td></tr>`;
  $("hiddenModal").classList.remove("hidden");
}

window.openDetailModal = async function (id) {
  const prop = state.items.find((x) => x.id === id);
  if (!prop) return;
  const f = prop.finance || {};
  state.activeModalPropId = id;
  $("modalTitle").textContent = prop.title;
  $("modalLink").href = prop.url;
  $("modalMaps").href = f.google_maps_url || "#";
  $("modalWhatsapp").href = buildWhatsappUrl(prop);
  $("modalNotes").value = prop.notes || "";
  $("modalMeta").innerHTML = `
    <p class="muted">
      <strong>${escHtml(prop.portal.toUpperCase())}</strong> · ${escHtml(prop.comuna)} ·
      Visto desde: ${fmtDate(prop.first_seen_at)} · Última actualización: ${fmtDate(prop.last_seen_at)}
    </p>
  `;

  if (f.applicable) {
    $("modalFinanceDetail").classList.remove("hidden");
    $("modalFinanceDetail").innerHTML = `
      <div><strong>${escHtml(f.subsidy_label)}</strong> — ${escHtml(f.subsidy_formula || "")}</div>
      <div>Ahorro: <strong>${fmtUF(f.savings_uf, 0)}</strong> + Subsidio: <strong>${fmtUF(f.subsidy_uf, 1)}</strong> = Pie total <strong>${fmtUF(f.total_down_uf, 1)}</strong></div>
      <div>Crédito a financiar: <strong>${fmtUF(f.loan_uf, 1)}</strong> (${f.ltv_pct}%) a <strong>${f.interest_rate_pct}%</strong> en <strong>${f.loan_years} años</strong></div>
      <div>Dividendo base: ${fmtCLP(f.dividend_base_clp)} · Dividendo estimado (con seguros): <strong>${fmtCLP(f.dividend_clp)}/mes</strong></div>
      <div style="margin-top:6px;padding-top:6px;border-top:1px solid var(--border);">
        💼 <strong>Renta líquida bancaria aprox. (4× dividendo):</strong> ${fmtCLP(f.min_income_clp)}/mes <span class="muted">(solo o complementando renta)</span><br>
        🧾 <strong>Gastos operacionales est. (~30 UF):</strong> ${fmtCLP(f.op_costs_clp)} · <strong>Comisión corredora (2%+IVA):</strong> ${fmtCLP(f.broker_fee_clp)} <span class="muted">($0 si es dueño directo)</span><br>
        💵 <strong>Efectivo extra aprox. (aparte del pie de ${fmtUF(f.savings_uf, 0)}):</strong> ${fmtCLP(f.op_costs_clp)} a ${fmtCLP(f.extra_cash_with_broker_clp)}
      </div>
      ${prop.description_snippet ? `<p class="muted" style="margin-top:6px;"><em>Descripción:</em> ${escHtml(prop.description_snippet)}</p>` : ""}
    `;
  } else {
    $("modalFinanceDetail").classList.add("hidden");
  }

  const resp = await fetch(`/api/properties/${id}/history`);
  const data = await resp.json();
  const hist = data.history || [];
  $("modalHistory").innerHTML = hist.length
    ? hist
        .map(
          (h, i) => `
          <div class="history-item">
            <span>${fmtDate(h.recorded_at)} ${i === 0 ? "(inicial)" : ""}</span>
            <strong>${fmtUF(h.price_uf, 1)} · ${fmtCLP(h.price_clp)}</strong>
          </div>`
        )
        .join("")
    : `<p class="muted">Sin registros previos.</p>`;

  $("detailModal").classList.remove("hidden");
};

/* ---------- SCRAPER CONTROL ---------- */
function getCurrentScrapeParams() {
  const propertyTypes = [];
  if ($("chkDepto").checked) propertyTypes.push("departamento");
  if ($("chkCasa").checked) propertyTypes.push("casa");
  const portals = [];
  if ($("chkToctoc").checked) portals.push("toctoc");
  if ($("chkPI").checked) portals.push("portalinmobiliario");

  return {
    comunas: [...state.selectedComunas],
    operation: $("scrapeOperation").value,
    condition: $("scrapeCondition").value,
    property_types: propertyTypes.length ? propertyTypes : ["departamento"],
    portals: portals.length ? portals : ["toctoc"],
    include_rent_comparison: $("chkRentCompare").checked,
    max_pages_pi: Math.max(1, Math.min(5, Number($("maxPagesPi").value) || 2)),
    headless: !$("chkVisibleBrowser").checked,
  };
}

function applyScrapeParams(p) {
  if (Array.isArray(p.comunas) && p.comunas.length) {
    state.selectedComunas = [...p.comunas];
    renderSelectedComunas();
  }
  if (p.operation) $("scrapeOperation").value = p.operation;
  if (p.condition) $("scrapeCondition").value = p.condition;
  if (Array.isArray(p.property_types)) {
    $("chkDepto").checked = p.property_types.includes("departamento");
    $("chkCasa").checked = p.property_types.includes("casa");
  }
  if (Array.isArray(p.portals)) {
    $("chkToctoc").checked = p.portals.includes("toctoc");
    $("chkPI").checked = p.portals.includes("portalinmobiliario");
  }
  if (p.include_rent_comparison !== undefined) $("chkRentCompare").checked = !!p.include_rent_comparison;
  if (p.max_pages_pi) $("maxPagesPi").value = p.max_pages_pi;
  if (p.headless !== undefined) $("chkVisibleBrowser").checked = !p.headless;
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
    $("progressStats").textContent = `Procesados: ${st.total || 0} | Nuevos: ${st.new || 0} | Bajas: ${st.price_drops || 0}`;
    const pct = status.steps_total ? Math.min(100, Math.round((status.steps_done / status.steps_total) * 100)) : 0;
    $("progressBar").style.width = `${running && pct < 10 ? 10 : pct}%`;
    const logsEl = $("scrapeLogs");
    logsEl.textContent = (status.logs || []).join("\n");
    logsEl.scrollTop = logsEl.scrollHeight;
  }

  if (status.waiting_for_user) {
    $("verifyBanner").classList.remove("hidden");
    $("verifyMessage").textContent = status.waiting_message;
  } else {
    $("verifyBanner").classList.add("hidden");
  }
}

function startPolling() {
  if (state.pollTimer) clearInterval(state.pollTimer);
  state.pollTimer = setInterval(async () => {
    const resp = await fetch("/api/scrape/status");
    const st = await resp.json();
    updateScrapeUI(st);
    if (!st.running) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
      await Promise.all([loadMeta(), loadProperties()]);
    }
  }, 1400);
}

/* ---------- PERFILES ---------- */
async function loadProfiles() {
  const resp = await fetch("/api/profiles");
  const data = await resp.json();
  state.profiles = data.profiles || [];
  const sel = $("profileSelect");
  sel.innerHTML =
    `<option value="">Cargar perfil guardado (${state.profiles.length})...</option>` +
    state.profiles.map((pr) => `<option value="${pr.id}">${escHtml(pr.name)}</option>`).join("");
}

/* ---------- MODALES EXTRA ---------- */
function openBenchModal() {
  const body = $("benchTableBody");
  if (!state.benchmarks.length) {
    body.innerHTML = `<tr><td colspan="7" class="muted">Todavía no hay referencias de arriendo guardadas.</td></tr>`;
  } else {
    body.innerHTML = state.benchmarks
      .map(
        (b) => `
        <tr>
          <td><strong>${escHtml(b.comuna_name)}</strong></td>
          <td>${escHtml(b.property_type)}</td>
          <td>${b.bedrooms === -1 ? "Todos (general)" : `${b.bedrooms} dorm.`}</td>
          <td><strong>${fmtCLP(b.median_rent_clp)}</strong> (${fmtUF(b.median_rent_uf, 1)})</td>
          <td>${fmtCLP(b.avg_rent_clp)}</td>
          <td>${b.median_clp_per_m2 ? fmtCLP(b.median_clp_per_m2) + "/m²" : "—"}</td>
          <td>${b.sample_count}</td>
        </tr>`
      )
      .join("");
  }
  $("benchModal").classList.remove("hidden");
}

async function openRunsModal() {
  const resp = await fetch("/api/runs");
  const data = await resp.json();
  const runs = data.runs || [];
  $("runsTableBody").innerHTML = runs.length
    ? runs
        .map(
          (r) => `
          <tr>
            <td>${fmtDate(r.started_at)}</td>
            <td>${escHtml(r.status)}</td>
            <td>${escHtml(r.params && r.params.comunas ? r.params.comunas.join(", ") : "—")}</td>
            <td>${r.total_scraped}</td>
            <td>${r.new_count}</td>
            <td>${r.price_drops_count}</td>
            <td>${escHtml(r.summary || "")}</td>
          </tr>`
        )
        .join("")
    : `<tr><td colspan="7" class="muted">Aún no hay búsquedas registradas.</td></tr>`;
  $("runsModal").classList.remove("hidden");
}

/* ---------- EVENTOS ---------- */
function wireEvents() {
  $("btnToggleFinance").addEventListener("click", () => {
    const hidden = $("financeBody").classList.toggle("hidden");
    $("btnToggleFinance").textContent = hidden ? "Mostrar" : "Ocultar";
  });
  $("btnApplyFinance").addEventListener("click", saveAndRecalculateFinance);
  [
    "finSavingsUf", "finSubsidyMode", "finT3Sub", "finT4Sub", "finRateUsed",
    "finNewDiscount", "finYears", "finMaxDivDepto", "finIdealDivDepto", "finMaxDivCasa",
    "finMinPriceUf", "finMaxMetroM",
    "finAllow2dT2", "finExcludeBlocks", "finMaipuMetro", "finInsurance", "finParkingStrict",
  ].forEach((id) => {
    $(id).addEventListener("change", saveAndRecalculateFinance);
  });

  $("btnAddComuna").addEventListener("click", () => {
    addComuna($("comunaInput").value);
    $("comunaInput").value = "";
  });
  $("comunaInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      addComuna($("comunaInput").value);
      $("comunaInput").value = "";
    }
  });
  document.querySelectorAll(".chip-btn").forEach((btn) => {
    btn.addEventListener("click", () => addComuna(btn.dataset.comuna));
  });

  $("btnToggleScraper").addEventListener("click", () => {
    const hidden = $("scraperBody").classList.toggle("hidden");
    $("btnToggleScraper").textContent = hidden ? "Mostrar" : "Ocultar";
  });

  $("btnStartScrape").addEventListener("click", async () => {
    const params = getCurrentScrapeParams();
    if (!params.comunas.length) {
      alert("Agrega al menos una comuna para buscar.");
      return;
    }
    const resp = await fetch("/api/scrape/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
    });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      alert(err.detail || "No se pudo iniciar la búsqueda");
      return;
    }
    const st = await resp.json();
    $("fOperation").value = params.operation;
    updateScrapeUI(st);
    startPolling();
  });

  $("btnCancelScrape").addEventListener("click", async () => {
    await fetch("/api/scrape/cancel", { method: "POST" });
  });
  $("btnResumeScrape").addEventListener("click", async () => {
    await fetch("/api/scrape/resume", { method: "POST" });
    $("verifyBanner").classList.add("hidden");
  });

  $("btnSaveProfile").addEventListener("click", async () => {
    const name = prompt("Nombre para este perfil de búsqueda:");
    if (!name || !name.trim()) return;
    await fetch("/api/profiles", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name.trim(), params: getCurrentScrapeParams() }),
    });
    await loadProfiles();
  });

  $("profileSelect").addEventListener("change", (e) => {
    const id = Number(e.target.value);
    const pr = state.profiles.find((x) => x.id === id);
    if (pr && pr.params) applyScrapeParams(pr.params);
  });

  const filterIds = [
    "fOperation", "fTramo", "fCondition", "fType", "fPortal", "fMetro", "fSort",
    "fMinUf", "fMaxUf", "fMaxDiv", "fMinBeds", "fMinBaths", "fMinSurface", "fSearch",
    "fMeetsPlan", "fDedupe", "fAuctions", "fExcludeGuetos", "fParking", "fFavs", "fDrops",
  ];
  let debounce = null;
  filterIds.forEach((id) => {
    const el = $(id);
    const ev = el.tagName === "INPUT" && el.type !== "checkbox" ? "input" : "change";
    el.addEventListener(ev, () => {
      if (id === "fExcludeGuetos") renderFilterComunaChips();
      clearTimeout(debounce);
      debounce = setTimeout(loadProperties, ev === "input" ? 240 : 0);
    });
  });

  $("btnResetFilters").addEventListener("click", () => {
    $("fOperation").value = "venta";
    state.filterComunas = [];
    renderFilterComunaChips();
    $("fTramo").value = "todos";
    $("fCondition").value = "todas";
    $("fType").value = "todos";
    $("fPortal").value = "todos";
    $("fMetro").value = "todas";
    $("fSort").value = "score_desc";
    ["fMinUf", "fMaxUf", "fMaxDiv", "fMinBeds", "fMinBaths", "fMinSurface", "fSearch"].forEach((i) => ($(i).value = ""));
    $("fMeetsPlan").checked = true;
    $("fDedupe").checked = true;
    $("fExcludeGuetos").checked = true;
    ["fAuctions", "fParking", "fFavs", "fDrops"].forEach((i) => ($(i).checked = false));
    loadProperties();
  });

  $("btnExport").addEventListener("click", () => {
    window.location.href = `/api/export?${buildFilterQuery()}`;
  });
  $("btnHidden").addEventListener("click", openHiddenModal);
  $("btnLoadMore").addEventListener("click", () => {
    state.visibleLimit += 30;
    renderCards(state.items);
  });
  $("btnToggleFiltersGrid").addEventListener("click", () => {
    const hidden = $("filtersGridWrap").classList.toggle("hidden");
    $("btnToggleFiltersGrid").textContent = hidden
      ? "🎛️ Más filtros (UF, Dorm, Metro, Orden)"
      : "🎛️ Ocultar filtros";
  });
  $("btnOpenCompare").addEventListener("click", openCompareModal);
  $("btnClearCompare").addEventListener("click", () => {
    state.compareIds = [];
    updateCompareBar();
    renderCards(state.items);
  });
  $("btnBenchmarks").addEventListener("click", openBenchModal);
  $("btnRuns").addEventListener("click", openRunsModal);
  $("btnBackup").addEventListener("click", () => $("backupModal").classList.remove("hidden"));
  $("btnLogout").addEventListener("click", async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    window.location.href = "/login";
  });
  $("btnUploadBackup").addEventListener("click", async () => {
    const inp = $("backupFileInput");
    if (!inp.files || !inp.files.length) {
      alert("Selecciona un archivo inmobiliaria.db primero.");
      return;
    }
    if (!confirm("¿Seguro que quieres reemplazar la base actual con este archivo?")) return;
    const fd = new FormData();
    fd.append("file", inp.files[0]);
    const resp = await fetch("/api/backup/upload", { method: "POST", body: fd });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      alert(err.detail || "No se pudo subir la base de datos.");
      return;
    }
    $("backupModal").classList.add("hidden");
    await Promise.all([loadMeta(), loadProfiles(), loadProperties()]);
    alert("Base de datos actualizada correctamente.");
  });

  $("ufBadge").addEventListener("click", async () => {
    const val = prompt("Ingresa el valor de la UF en pesos CLP (o vacío para actualizar online):", Math.round(state.ufClp));
    if (val === null) return;
    if (!val.trim()) {
      await loadMeta(true);
      await loadProperties();
      return;
    }
    const num = Number(val.replace(/[^\d.]/g, ""));
    if (num > 10000) {
      await fetch("/api/uf", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ value: num }),
      });
      await Promise.all([loadMeta(), loadProperties()]);
    }
  });

  $("btnSaveNotes").addEventListener("click", async () => {
    if (!state.activeModalPropId) return;
    await fetch(`/api/properties/${state.activeModalPropId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ notes: $("modalNotes").value }),
    });
    $("detailModal").classList.add("hidden");
    await loadProperties();
  });

  document.querySelectorAll("[data-close]").forEach((el) => {
    el.addEventListener("click", () => $(el.dataset.close).classList.add("hidden"));
  });
}

(async function init() {
  // En pantallas de celular, colapsar los paneles grandes al inicio para ver las ofertas de inmediato
  if (window.innerWidth <= 720) {
    $("financeBody").classList.add("hidden");
    $("btnToggleFinance").textContent = "Mostrar";
    $("scraperBody").classList.add("hidden");
    $("btnToggleScraper").textContent = "Mostrar";
    $("filtersGridWrap").classList.add("hidden");
  }
  wireEvents();
  await Promise.all([loadMeta(), loadProfiles()]);
  await loadProperties();
})();
