"""Motor de análisis inmobiliario: UF/m² vs zona, rentabilidad por arriendo, subsidio DS1 y dividendo."""

from __future__ import annotations

import json
import re
import statistics
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.finance import FinanceConfig, evaluate_property_finance
from app.metro_santiago import haversine_m


DEFAULT_COMUNA_WEIGHTS: dict[str, int] = {
    "conchali": 10,
    "quinta-normal": 6,
    "la-florida": 3,
}


@dataclass
class ScoreConfig:
    """Pesos máximos personalizables por categoría del puntaje (por defecto suman 100 pts)."""

    w_bedrooms: int = 21
    w_parking: int = 16
    w_metro: int = 19
    w_type_ggcc: int = 11
    w_surface: int = 6
    w_price: int = 17
    comuna_weights: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_COMUNA_WEIGHTS))

    @property
    def max_comuna_pts(self) -> int:
        vals = [int(v) for v in (self.comuna_weights or {}).values() if int(v) > 0]
        return max(vals) if vals else 0

    @property
    def total_max_pts(self) -> int:
        return (
            self.w_bedrooms
            + self.w_parking
            + self.w_metro
            + self.w_type_ggcc
            + self.w_surface
            + self.max_comuna_pts
            + self.w_price
        )

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["w_comuna"] = self.max_comuna_pts
        d["total_max_pts"] = self.total_max_pts
        return d

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "ScoreConfig":
        if not raw or not isinstance(raw, dict):
            return cls()
        defaults = cls()

        def _clamp(key: str, default_val: int) -> int:
            val = raw.get(key)
            if val is None or val == "":
                return default_val
            return max(0, min(50, int(round(float(val)))))

        cw_raw = raw.get("comuna_weights")
        cw: dict[str, int] = {}
        if isinstance(cw_raw, dict):
            for k, v in cw_raw.items():
                slug = str(k).strip().lower()
                if not slug:
                    continue
                iv = max(0, min(50, int(round(float(v or 0)))))
                if iv > 0:
                    cw[slug] = iv
        else:
            cw = dict(DEFAULT_COMUNA_WEIGHTS)

        return cls(
            w_bedrooms=_clamp("w_bedrooms", defaults.w_bedrooms),
            w_parking=_clamp("w_parking", defaults.w_parking),
            w_metro=_clamp("w_metro", defaults.w_metro),
            w_type_ggcc=_clamp("w_type_ggcc", defaults.w_type_ggcc),
            w_surface=_clamp("w_surface", defaults.w_surface),
            w_price=_clamp("w_price", defaults.w_price),
            comuna_weights=cw,
        )


def extract_ggcc_clp(text: str) -> int | None:
    """Extrae gastos comunes mensuales en CLP si se mencionan en título o descripción."""
    if not text:
        return None
    low = text.lower()
    if re.search(r"sin\s+(?:pago\s+de\s+)?(?:gastos?\s+comunes?|gg\.?cc\.?)|no\s+paga\s+(?:gastos?\s+comunes?|gg\.?cc\.?)", low):
        return 0
    m = re.search(
        r"(?:gastos?\s+comunes?|gg\.?cc\.?|g\.?c\.?)\s*(?:de|aprox\.?|aproximados?|mensuales?|:|es|son|desde)?\s*(?:de|:)?\s*\$?\s*([\d]{1,3}(?:[\.,]\d{3})+|\d{2,6})\s*(mil|k)?\b",
        low,
    )
    if not m:
        return None
    num_str = m.group(1)
    unit = (m.group(2) or "").lower()
    clean = re.sub(r"[^\d]", "", num_str)
    if not clean:
        return None
    val = int(clean)
    if unit in ("mil", "k") and 10 <= val <= 350:
        val *= 1000
    elif 15 <= val <= 250 and "." not in num_str and "," not in num_str:
        # Ej. "gastos comunes 55" -> $55.000
        val *= 1000
    if 15000 <= val <= 350000:
        return val
    return None


def extract_surface_from_text(text: str, property_type: str = "departamento") -> tuple[float | None, bool]:
    """
    Rescata m² desde título o descripción cuando el portal no trajo el dato estructurado.
    Evita confundir con m² de terraza, bodega, balcón o logia.
    Retorna (m2, is_useful).
    """
    if not text:
        return None, False
    low = text.lower()
    # Buscar menciones tipo "58 m2", "64,5 m² útiles", "72 mts2 construidos"
    pattern = re.compile(
        r"(?:(terraza|balc[oó]n|bodega|logia|patio|estacionamiento|jard[ií]n)\s+(?:de\s+)?)?"
        r"(\d{2,3}(?:[\.,]\d)?)\s*(?:m2|m²|mts\.?\s*2|metros?\s*cuadrados?)\s*([uú]tiles?|construidos?|totales?|aprox\.?)?",
        re.IGNORECASE,
    )
    best_useful: float | None = None
    best_any: float | None = None
    min_ok = 28.0 if property_type != "casa" else 38.0
    max_ok = 240.0 if property_type != "casa" else 450.0
    for m in pattern.finditer(low):
        if m.group(1):
            continue  # Es terraza/bodega/balcón/patio
        try:
            val = float(m.group(2).replace(",", "."))
        except ValueError:
            continue
        if not (min_ok <= val <= max_ok):
            continue
        qual = (m.group(3) or "").lower()
        if "til" in qual or "construid" in qual:
            best_useful = val
            break
        if best_any is None:
            best_any = val
    if best_useful is not None:
        return round(best_useful, 1), True
    if best_any is not None:
        return round(best_any, 1), False
    return None, False


def _parse_user_meta(raw_val: Any) -> dict[str, Any]:
    default = {"status": "", "overrides": {}, "checklist": {}}
    if not raw_val:
        return default
    obj = raw_val
    if isinstance(raw_val, str):
        try:
            obj = json.loads(raw_val)
        except Exception:
            return default
    if not isinstance(obj, dict):
        return default
    return {
        "status": str(obj.get("status") or ""),
        "overrides": dict(obj.get("overrides") or {}) if isinstance(obj.get("overrides"), dict) else {},
        "checklist": dict(obj.get("checklist") or {}) if isinstance(obj.get("checklist"), dict) else {},
    }


def enrich_properties(
    properties: list[dict[str, Any]],
    rent_benchmarks: list[dict[str, Any]],
    uf_clp: float,
    finance_cfg: FinanceConfig | None = None,
    score_cfg: ScoreConfig | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Enriquece cada propiedad con:
    - Comparativa de UF/m² contra la mediana de su comuna y tipo
    - Arriendo estimado de la zona, Cap Rate bruto anual (%) y años de recuperación
    - Simulación DS1 (Tramo 2 / 3 / 4), tasa rebajada vivienda nueva, dividendo y efectivo real
    - Rescate de m² desde texto, limpieza de falsos positivos de estacionamiento y detección de pines genéricos
    - Overrides manuales del usuario, seguimiento y puntaje transparente (X / MAX pts por categoría)
    """
    cfg = finance_cfg or FinanceConfig()
    scfg = score_cfg or ScoreConfig()

    # 1. Indexar benchmarks de arriendo
    bench_map: dict[tuple[str, str, int], dict[str, Any]] = {}
    for b in rent_benchmarks:
        bench_map[(b["comuna_slug"], b["property_type"], int(b["bedrooms"]))] = b

    # 1b. Detectar coordenadas genéricas repetidas (centroide de comuna usado por varios avisos distintos)
    coord_buckets: dict[tuple[str, float, float], set[str]] = {}
    coord_counts: dict[tuple[str, float, float], int] = {}
    for raw in properties:
        lat, lng = raw.get("latitude"), raw.get("longitude")
        if lat is None or lng is None:
            continue
        ck = (raw.get("comuna_slug") or "", round(float(lat), 4), round(float(lng), 4))
        coord_counts[ck] = coord_counts.get(ck, 0) + 1
        sig = _extract_street_signature(raw) or (raw.get("title") or "")[:24].lower()
        coord_buckets.setdefault(ck, set()).add(sig)
    generic_coords = {
        ck for ck, cnt in coord_counts.items()
        if cnt >= 6 and len(coord_buckets.get(ck, set())) >= 4
    }

    # 2. Mediana de UF/m² por (comuna_slug, property_type, operation)
    uf_m2_groups: dict[tuple[str, str, str], list[float]] = {}
    for p in properties:
        if p.get("uf_per_m2") and 5 <= float(p["uf_per_m2"]) <= 400:
            key = (p.get("comuna_slug") or "", p.get("property_type") or "departamento", p.get("operation") or "venta")
            uf_m2_groups.setdefault(key, []).append(float(p["uf_per_m2"]))

    zone_medians: dict[tuple[str, str, str], float] = {
        k: round(statistics.median(vals), 2)
        for k, vals in uf_m2_groups.items()
        if len(vals) >= 2
    }

    now = datetime.now(timezone.utc)
    enriched: list[dict[str, Any]] = []

    for raw in properties:
        p = dict(raw)
        user_meta = _parse_user_meta(p.get("user_meta_json"))
        overrides = dict(user_meta["overrides"])
        checklist = dict(user_meta["checklist"])
        # Sincronizar dueño directo desde checklist o overrides
        if checklist.get("direct_owner") and not overrides.get("direct_owner"):
            overrides["direct_owner"] = True
        elif overrides.get("direct_owner") and not checklist.get("direct_owner"):
            checklist["direct_owner"] = True
        user_meta["overrides"] = overrides
        user_meta["checklist"] = checklist
        p["user_meta"] = user_meta
        p["user_status"] = user_meta["status"]

        c_slug = p.get("comuna_slug") or ""
        p_type = p.get("property_type") or "departamento"
        op = p.get("operation") or "venta"
        beds = p.get("bedrooms")

        # Aplicar override manual de superficie o rescatar desde texto si venía vacío
        p["surface_from_text"] = False
        p["surface_verified"] = False
        ov_surf = overrides.get("surface_m2")
        if ov_surf is not None and str(ov_surf) != "":
            s_ov = round(float(ov_surf), 1)
            if s_ov > 5:
                p["surface_useful_m2"] = s_ov
                p["surface_total_m2"] = s_ov
                p["surface_verified"] = True
        elif not p.get("surface_useful_m2") and not p.get("surface_total_m2"):
            rescued_m2, is_useful = extract_surface_from_text(
                f"{p.get('title') or ''} {p.get('description_snippet') or ''}",
                property_type=p_type,
            )
            if rescued_m2:
                p["surface_total_m2"] = rescued_m2
                if is_useful:
                    p["surface_useful_m2"] = rescued_m2
                p["surface_from_text"] = True

        surface = p.get("surface_useful_m2") or p.get("surface_total_m2")

        price_uf = p.get("price_uf")
        price_clp = p.get("price_clp")
        if price_uf and not price_clp and uf_clp > 0:
            price_clp = round(float(price_uf) * uf_clp)
            p["price_clp"] = price_clp
        elif price_clp and not price_uf and uf_clp > 0:
            price_uf = round(float(price_clp) / uf_clp, 2)
            p["price_uf"] = price_uf

        # Recalcular UF/m² si se rescató o corrigió la superficie
        if surface and float(surface) > 5 and price_uf:
            p["uf_per_m2"] = round(float(price_uf) / float(surface), 2)

        # Verificar si el pin GPS es un centroide genérico de comuna (salvo distancia verificada manual)
        lat_v, lng_v = p.get("latitude"), p.get("longitude")
        has_manual_metro = overrides.get("metro_distance_m") is not None and str(overrides.get("metro_distance_m")) != ""
        gps_is_approx = False
        if not has_manual_metro and lat_v is not None and lng_v is not None:
            ck = (c_slug, round(float(lat_v), 4), round(float(lng_v), 4))
            gps_is_approx = ck in generic_coords
        p["gps_is_approx"] = gps_is_approx

        # Comparativa UF/m² vs mediana de la zona
        z_key = (c_slug, p_type, op)
        zone_med_uf_m2 = zone_medians.get(z_key)
        uf_m2_diff_pct = None
        if zone_med_uf_m2 and p.get("uf_per_m2"):
            uf_m2_diff_pct = round(((float(p["uf_per_m2"]) - zone_med_uf_m2) / zone_med_uf_m2) * 100, 1)

        p["zone_median_uf_m2"] = zone_med_uf_m2
        p["uf_m2_diff_pct"] = uf_m2_diff_pct

        # Comparativa con arriendo de la zona
        est_rent_clp = None
        est_rent_uf = None
        est_rent_source = None
        gross_yield_pct = None
        payback_years = None

        if op == "venta" and c_slug:
            exact_bench = bench_map.get((c_slug, p_type, int(beds))) if beds is not None else None
            general_bench = bench_map.get((c_slug, p_type, -1))
            # Fallback a departamento si no hay benchmark de casa en la misma comuna
            if not exact_bench and not general_bench and p_type == "casa":
                general_bench = bench_map.get((c_slug, "departamento", -1))

            chosen = exact_bench if (exact_bench and exact_bench["sample_count"] >= 2) else general_bench or exact_bench

            if chosen:
                rent_by_bed = chosen.get("median_rent_clp")
                rent_by_m2 = (
                    round(float(chosen["median_clp_per_m2"]) * float(surface))
                    if (surface and chosen.get("median_clp_per_m2") and 15 <= float(surface) <= 450)
                    else None
                )
                if exact_bench and exact_bench["sample_count"] >= 3 and rent_by_bed and rent_by_m2:
                    est_rent_clp = round(0.65 * float(rent_by_bed) + 0.35 * float(rent_by_m2))
                    est_rent_source = f"Arriendos reales {beds}D en {chosen['comuna_name']} ({chosen['sample_count']} avisos)"
                elif exact_bench and rent_by_bed:
                    est_rent_clp = round(float(rent_by_bed))
                    est_rent_source = f"Arriendos reales {beds}D en {chosen['comuna_name']} ({chosen['sample_count']} avisos)"
                elif rent_by_m2:
                    est_rent_clp = rent_by_m2
                    est_rent_source = f"Arriendo por m² en {chosen['comuna_name']} ({chosen['sample_count']} avisos)"
                elif rent_by_bed:
                    est_rent_clp = round(float(rent_by_bed))
                    est_rent_source = f"Arriendo mediano en {chosen['comuna_name']} ({chosen['sample_count']} avisos)"

                # Ajuste conservador ("arriendo seguro / colocación rápida"): -5% margen vacancia/rapidez,
                # con primas moderadas por cercanía a Metro (+4%) y estacionamiento confirmado (+$25k)
                if est_rent_clp:
                    est_rent_clp = round(est_rent_clp * 0.95)
                    adj_notes = ["arriendo seguro"]
                    from app.metro_santiago import evaluate_metro_proximity
                    m_check = evaluate_metro_proximity(p.get("latitude"), p.get("longitude"), p.get("title") or "")
                    if m_check.get("metro_category") == "muy_cerca":
                        est_rent_clp = round(est_rent_clp * 1.04)
                        adj_notes.append("+4% Metro")
                    if (p.get("parking") or 0) >= 1 and p_type == "departamento":
                        est_rent_clp += 25000
                        adj_notes.append("+$25k Estac.")
                    est_rent_source = f"{est_rent_source} ({', '.join(adj_notes)})"

                if est_rent_clp and uf_clp > 0:
                    est_rent_uf = round(est_rent_clp / uf_clp, 1)
                if est_rent_clp and price_clp and price_clp > 0 and (price_uf or 0) >= 500:
                    annual_rent = est_rent_clp * 12
                    gross_yield_pct = round((annual_rent / float(price_clp)) * 100, 2)
                    if annual_rent > 0:
                        payback_years = round(float(price_clp) / annual_rent, 1)

        p["estimated_rent_clp"] = est_rent_clp
        p["estimated_rent_uf"] = est_rent_uf
        p["estimated_rent_source"] = est_rent_source
        p["gross_yield_pct"] = gross_yield_pct
        p["payback_years"] = payback_years

        # Simulación financiera DS1 + Hipotecario + Espacio/Google Maps (aplicando overrides del usuario)
        fin = evaluate_property_finance(
            p,
            uf_clp=uf_clp,
            cfg=cfg,
            estimated_rent_clp=est_rent_clp,
            user_overrides=overrides,
        )
        if gps_is_approx and fin.get("metro_label"):
            fin["metro_label"] = f"~{fin['metro_label']} (pin aprox. comuna)"
        p["finance"] = fin
        # Reflejar estacionamiento limpio/verificado en el objeto de salida
        if fin.get("applicable"):
            p["parking"] = fin.get("effective_parking")

        # Variación histórica de precio
        price_change_uf = None
        price_change_pct = None
        if p.get("initial_price_uf") and price_uf:
            diff = round(float(price_uf) - float(p["initial_price_uf"]), 2)
            if abs(diff) >= 1:
                price_change_uf = diff
                price_change_pct = round((diff / float(p["initial_price_uf"])) * 100, 1)
        p["price_change_uf"] = price_change_uf
        p["price_change_pct"] = price_change_pct

        days_tracked = 0
        is_after_initial_seed = False
        try:
            first_dt = datetime.fromisoformat(p["first_seen_at"])
            if first_dt.tzinfo is None:
                first_dt = first_dt.replace(tzinfo=timezone.utc)
            days_tracked = max(0, (now - first_dt).days)
            # Excluir el lote inicial (23–24 dic 2026) para que "Reciente" marque solo ofertas de futuras actualizaciones
            is_after_initial_seed = first_dt > datetime(2026, 12, 24, 23, 59, 59, tzinfo=timezone.utc)
        except Exception:
            pass
        p["days_tracked"] = days_tracked
        p["is_new_listing"] = is_after_initial_seed and days_tracked <= 3
        if price_change_uf is not None and price_change_uf < 0:
            p["is_negotiable"] = True
            p["negotiable_label"] = f"Bajó {abs(price_change_uf):.0f} UF"
        elif days_tracked >= 21:
            p["is_negotiable"] = True
            p["negotiable_label"] = f"{days_tracked}d publicado"
        else:
            p["is_negotiable"] = False
            p["negotiable_label"] = ""

        # Detectar GGCC declarados en texto del aviso (o sobreescritos por el usuario)
        ov_ggcc = overrides.get("ggcc_clp")
        if ov_ggcc is not None and str(ov_ggcc) != "":
            detected_ggcc_clp: int | None = max(0, int(round(float(ov_ggcc))))
            ggcc_verified_tag = " ✓"
        elif p_type == "casa":
            detected_ggcc_clp = 0
            ggcc_verified_tag = ""
        else:
            detected_ggcc_clp = extract_ggcc_clp(f"{p.get('title') or ''} {p.get('description_snippet') or ''}")
            ggcc_verified_tag = ""
        p["detected_ggcc_clp"] = detected_ggcc_clp

        # Puntaje transparente y personalizable por categorías (cada bloque reporta X / MAX pts)
        score_items: list[dict[str, Any]] = []
        highlights: list[str] = []

        def _scale(max_w: int, ratio: float) -> int:
            if max_w <= 0 or ratio <= 0:
                return 0
            return min(max_w, max(0, int(round(max_w * ratio))))

        def _add_item(key: str, label: str, detail: str, pts: int, max_pts: int) -> None:
            if max_pts <= 0:
                return
            score_items.append({
                "key": key,
                "label": label,
                "detail": detail,
                "pts": int(pts),
                "max_pts": int(max_pts),
            })

        # 1. Dormitorios
        if beds is not None and int(beds) >= 3:
            b_pts = scfg.w_bedrooms
            b_det = f"{beds} dormitorios"
        elif beds == 2 and price_uf is not None and float(price_uf) <= cfg.t2_max_uf:
            b_pts = _scale(scfg.w_bedrooms, 0.43)
            b_det = "2 dormitorios (económico DS1 T2)"
        elif beds == 2:
            b_pts = _scale(scfg.w_bedrooms, 0.14)
            b_det = "2 dormitorios"
        elif beds == 1:
            b_pts = 0
            b_det = "1 dormitorio"
        else:
            b_pts = 0
            b_det = "No informado"
        _add_item("bedrooms", "Dormitorios", b_det, b_pts, scfg.w_bedrooms)

        # 2. Estacionamiento (usa detector limpio sin falsos positivos de visitas/común + override manual)
        has_clean_parking = bool(fin.get("has_parking")) if fin.get("applicable") else bool((p.get("parking") or 0) >= 1)
        if has_clean_parking:
            pk_count = fin.get("effective_parking") or p.get("parking") or 1
            pk_pts = scfg.w_parking
            pk_det = f"Confirmado ({pk_count}){' ✓' if fin.get('parking_verified') else ''}"
            highlights.append("Estacionamiento confirmado")
        elif fin.get("parking_doubtful"):
            pk_pts = 0
            pk_det = "Solo visitas/común o arriendo (no privado)"
        elif fin.get("effective_parking") == 0:
            pk_pts = 0
            pk_det = "Sin estacionamiento" + (" ✓" if fin.get("parking_verified") else "")
        else:
            pk_pts = 0
            pk_det = "No confirmado"
        _add_item("parking", "Estacionamiento", pk_det, pk_pts, scfg.w_parking)

        # 3. Cercanía al Metro operativo o Próxima Línea 7 (graduado por metros reales; modera pines genéricos)
        eff_m = fin.get("metro_effective_distance_m")
        if gps_is_approx:
            m_pts = _scale(scfg.w_metro, 0.21)
            m_det = "Pin aprox. en comuna (verificar dirección real)"
        elif eff_m is not None:
            eff_int = int(eff_m)
            uses_l7 = bool(
                fin.get("l7_station")
                and fin.get("l7_distance_m") is not None
                and int(fin["l7_distance_m"]) == eff_int
                and fin.get("metro_source") != "manual"
            )
            st_label = f"Próxima {fin['l7_station']}" if uses_l7 else f"Metro {fin.get('metro_station') or ''}".strip()
            walk_min = fin.get("l7_walk_min") if uses_l7 else fin.get("metro_walk_min")
            dist_txt = f"{eff_int} m" if eff_int < 1000 else f"{eff_int / 1000:.1f} km"
            ver_tag = " ✓" if fin.get("metro_source") == "manual" else ""

            if eff_int < 500:
                m_pts = scfg.w_metro
                m_det = f"Increíble · {st_label} ({dist_txt}){ver_tag}"
                highlights.append(f"A {walk_min} min de {st_label}")
            elif eff_int < 600:
                m_pts = _scale(scfg.w_metro, 0.84)
                m_det = f"Muy bueno · {st_label} ({dist_txt}){ver_tag}"
                highlights.append(f"A {walk_min} min de {st_label}")
            elif eff_int < 700:
                m_pts = _scale(scfg.w_metro, 0.68)
                m_det = f"Bien · {st_label} ({dist_txt}){ver_tag}"
                highlights.append(f"A {walk_min} min de {st_label}")
            elif eff_int < 750:
                m_pts = _scale(scfg.w_metro, 0.53)
                m_det = f"Decente · {st_label} ({dist_txt}){ver_tag}"
            elif eff_int <= 800:
                m_pts = _scale(scfg.w_metro, 0.37)
                m_det = f"En el límite · {st_label} ({dist_txt}){ver_tag}"
            elif eff_int <= 1200:
                m_pts = _scale(scfg.w_metro, 0.21)
                m_det = f"Bajo (>800 m) · {st_label} ({dist_txt}){ver_tag}"
            elif eff_int <= 1600:
                m_pts = _scale(scfg.w_metro, 0.11)
                m_det = f"Lejos · {st_label} ({dist_txt}){ver_tag}"
            else:
                m_pts = 0
                m_det = f"Muy lejos · {st_label} ({dist_txt}){ver_tag}"
        elif fin.get("metro_category") in ("muy_cerca", "cerca"):
            m_pts = _scale(scfg.w_metro, 0.21)
            m_det = "Menciona Metro en texto (sin GPS)"
        else:
            m_pts = 0
            m_det = "Sin GPS en aviso"
        _add_item("metro", "Metro / L7", m_det, m_pts, scfg.w_metro)

        # 4. Tipo de propiedad y Gastos Comunes (Casa sin GGCC = 100%; Depto según GGCC detectado o verificado)
        if p_type == "casa":
            tg_pts = scfg.w_type_ggcc
            tg_det = "Casa (sin GGCC)"
            highlights.append("Casa (sin GGCC)")
        else:
            if detected_ggcc_clp is not None:
                gg_fmt = f"${detected_ggcc_clp:,.0f}".replace(",", ".")
                if detected_ggcc_clp == 0:
                    tg_pts = _scale(scfg.w_type_ggcc, 0.82)
                    tg_det = f"Depto sin GGCC (increíble){ggcc_verified_tag}"
                elif detected_ggcc_clp < 50000:
                    tg_pts = _scale(scfg.w_type_ggcc, 0.82)
                    tg_det = f"Depto · GGCC increíble ({gg_fmt}){ggcc_verified_tag}"
                elif detected_ggcc_clp <= 60000:
                    tg_pts = _scale(scfg.w_type_ggcc, 0.64)
                    tg_det = f"Depto · GGCC muy bueno ({gg_fmt}){ggcc_verified_tag}"
                elif detected_ggcc_clp <= 70000:
                    tg_pts = _scale(scfg.w_type_ggcc, 0.45)
                    tg_det = f"Depto · GGCC bueno ({gg_fmt}){ggcc_verified_tag}"
                elif detected_ggcc_clp <= 95000:
                    tg_pts = _scale(scfg.w_type_ggcc, 0.27)
                    tg_det = f"Depto · GGCC normal ({gg_fmt}){ggcc_verified_tag}"
                else:
                    tg_pts = _scale(scfg.w_type_ggcc, 0.09)
                    tg_det = f"Depto · GGCC alto ({gg_fmt}){ggcc_verified_tag}"
            else:
                tg_pts = _scale(scfg.w_type_ggcc, 0.27)
                tg_det = "Departamento (GGCC no informado)"
        _add_item("type_ggcc", "Tipo y GGCC", tg_det, tg_pts, scfg.w_type_ggcc)

        # 5. Superficie (rangos distintos para Depto vs Casa)
        surf_useful = float(p["surface_useful_m2"]) if p.get("surface_useful_m2") else None
        surf_total = float(p["surface_total_m2"]) if p.get("surface_total_m2") else None
        s_tag = " ✓" if p.get("surface_verified") else (" (del texto)" if p.get("surface_from_text") else "")
        if p_type == "casa":
            s_ref = surf_total or surf_useful
            if s_ref is None:
                sf_pts, sf_det = 0, "Metraje no informado"
            elif s_ref >= 110 or (surf_useful is not None and surf_useful >= 85):
                sf_pts, sf_det = scfg.w_surface, f"{s_ref:.0f} m² (casa amplia con patio){s_tag}"
            elif s_ref >= 85 or (surf_useful is not None and surf_useful >= 70):
                sf_pts, sf_det = _scale(scfg.w_surface, 0.83), f"{s_ref:.0f} m² (casa bastante buena){s_tag}"
            elif s_ref >= 68 or (surf_useful is not None and surf_useful >= 60):
                sf_pts, sf_det = _scale(scfg.w_surface, 0.67), f"{s_ref:.0f} m² (casa decente){s_tag}"
            elif s_ref >= 55 or (surf_useful is not None and surf_useful >= 50):
                sf_pts, sf_det = _scale(scfg.w_surface, 0.33), f"{s_ref:.0f} m² (casa justa){s_tag}"
            else:
                sf_pts, sf_det = 0, f"{s_ref:.0f} m² (casa pequeña){s_tag}"
        else:
            s_ref = surf_useful or surf_total
            if s_ref is None:
                sf_pts, sf_det = 0, "Metraje no informado"
            elif s_ref >= 60:
                sf_pts, sf_det = scfg.w_surface, f"{s_ref:.0f} m² (increíble ≥60 m²){s_tag}"
            elif s_ref >= 55:
                sf_pts, sf_det = _scale(scfg.w_surface, 0.83), f"{s_ref:.0f} m² (bastante buena){s_tag}"
            elif s_ref >= 50:
                sf_pts, sf_det = _scale(scfg.w_surface, 0.67), f"{s_ref:.0f} m² (decente){s_tag}"
            elif s_ref >= 48:
                sf_pts, sf_det = _scale(scfg.w_surface, 0.33), f"{s_ref:.0f} m² (justa){s_tag}"
            elif s_ref >= 45:
                sf_pts, sf_det = _scale(scfg.w_surface, 0.17), f"{s_ref:.0f} m² (chica){s_tag}"
            else:
                sf_pts, sf_det = 0, f"{s_ref:.0f} m² (muy pequeña){s_tag}"
        _add_item("surface", "Superficie", sf_det, sf_pts, scfg.w_surface)

        # 6. Comuna preferida (pesos personalizables por comuna)
        max_com = scfg.max_comuna_pts
        com_pts = min(max_com, int(scfg.comuna_weights.get(c_slug, 0))) if max_com > 0 else 0
        com_name = p.get("comuna") or c_slug
        com_det = f"{com_name} (preferida)" if com_pts > 0 else f"{com_name} (sin bono extra)"
        _add_item("comuna", "Comuna", com_det, com_pts, max_com)

        # 7. Precio, Dividendo y Valor/m² (dividido proporcionalmente dentro de w_price)
        w_pr = scfg.w_price
        if w_pr > 0:
            w_t2 = round(w_pr * 0.18)
            w_ufm2 = round(w_pr * 0.18)
            w_div = max(0, w_pr - w_t2 - w_ufm2)
            pr_pts = 0
            pr_parts: list[str] = []

            if fin.get("applicable") and fin.get("dividend_clp") is not None:
                div_val = float(fin["dividend_clp"])
                div_fmt = f"${div_val:,.0f}".replace(",", ".")
                ideal_lim = cfg.max_dividend_casa_clp * 0.85 if p_type == "casa" else cfg.ideal_dividend_depto_clp
                max_lim = cfg.max_dividend_casa_clp if p_type == "casa" else cfg.max_dividend_depto_clp
                if div_val <= ideal_lim * 0.80:
                    pr_pts += w_div
                    pr_parts.append(f"Div. increíble ({div_fmt})")
                    highlights.append(f"Dividendo increíble ({div_fmt}/mes)")
                elif fin.get("is_ideal_dividend"):
                    pr_pts += _scale(w_div, 0.91)
                    pr_parts.append(f"Div. ideal ({div_fmt})")
                    highlights.append(f"Dividendo ideal ({div_fmt}/mes)")
                elif fin.get("within_dividend_limit"):
                    pr_pts += _scale(w_div, 0.64)
                    pr_parts.append(f"Div. en límite ({div_fmt})")
                elif div_val <= max_lim * 1.10:
                    pr_pts += _scale(w_div, 0.27)
                    pr_parts.append(f"Div. algo sobre tope ({div_fmt})")
                else:
                    pr_parts.append(f"Div. alto ({div_fmt})")

                if fin.get("subsidy_code") == "ds1_t2":
                    pr_pts += w_t2
                    pr_parts.append(f"DS1 T2 ({fin['subsidy_uf']:.0f} UF)")
            else:
                pr_parts.append("Sin simulación DS1")

            if uf_m2_diff_pct is not None:
                if uf_m2_diff_pct <= -15:
                    pr_pts += w_ufm2
                    pr_parts.append(f"{abs(uf_m2_diff_pct):.0f}% bajo zona")
                    highlights.append(f"{abs(uf_m2_diff_pct):.0f}% bajo la zona")
                elif uf_m2_diff_pct <= -5:
                    pr_pts += _scale(w_ufm2, 0.67)
                    pr_parts.append(f"{abs(uf_m2_diff_pct):.0f}% bajo zona")
                elif uf_m2_diff_pct <= 0:
                    pr_pts += _scale(w_ufm2, 0.33)
                    pr_parts.append("Bajo mediana zona")

            pr_pts = min(w_pr, pr_pts)
            _add_item("price", "Precio y Dividendo", " · ".join(pr_parts), pr_pts, w_pr)

        score_raw = sum(it["pts"] for it in score_items)
        score_max = sum(it["max_pts"] for it in score_items)
        if score_max == 100:
            score_int = max(0, min(100, int(score_raw)))
        elif score_max > 0:
            score_int = max(0, min(100, int(round((score_raw / score_max) * 100))))
        else:
            score_int = 0

        score_breakdown = [
            f"{it['label']}: {it['detail']} — {it['pts']}/{it['max_pts']} pts"
            for it in score_items
        ]

        p["opportunity_score"] = score_int
        p["score_raw"] = score_raw
        p["score_max"] = score_max
        p["score_items"] = score_items
        p["score_breakdown"] = score_breakdown
        p["highlights"] = highlights[:5]

        if score_int >= 78:
            p["opportunity_label"] = "Top DS1"
        elif score_int >= 60:
            p["opportunity_label"] = "Muy buena"
        elif score_int >= 42:
            p["opportunity_label"] = "Interesante"
        else:
            p["opportunity_label"] = "Básico"

        enriched.append(p)

    return enriched, _build_summary(enriched)


def _build_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    prices_uf = [float(p["price_uf"]) for p in items if p.get("price_uf")]
    uf_m2s = [float(p["uf_per_m2"]) for p in items if p.get("uf_per_m2")]
    yields = [float(p["gross_yield_pct"]) for p in items if p.get("gross_yield_pct")]
    divs = [
        float(p["finance"]["dividend_clp"])
        for p in items
        if p.get("finance") and p["finance"].get("applicable") and p["finance"].get("dividend_clp") is not None
    ]
    return {
        "count": len(items),
        "median_price_uf": round(statistics.median(prices_uf), 1) if prices_uf else None,
        "min_price_uf": round(min(prices_uf), 1) if prices_uf else None,
        "median_uf_m2": round(statistics.median(uf_m2s), 1) if uf_m2s else None,
        "median_yield_pct": round(statistics.median(yields), 2) if yields else None,
        "median_dividend_clp": round(statistics.median(divs)) if divs else None,
        "min_dividend_clp": round(min(divs)) if divs else None,
        "meets_plan_count": sum(1 for p in items if p.get("finance", {}).get("meets_plan")),
        "auctions_count": sum(1 for p in items if p.get("finance", {}).get("is_auction")),
        "high_opportunity_count": sum(1 for p in items if p["opportunity_score"] >= 75),
        "price_drops_count": sum(1 for p in items if (p.get("price_change_uf") or 0) < 0),
    }


def _extract_street_signature(prop: dict[str, Any]) -> str | None:
    """Extrae firma normalizada 'calle numero' (ej. 'dorsal 1301') para detectar duplicados entre portales."""
    raw = f"{prop.get('address') or ''} {prop.get('title') or ''}"
    norm = unicodedata.normalize("NFKD", raw.lower())
    norm = "".join(ch for ch in norm if not unicodedata.combining(ch))
    # Limpiar prefijos genéricos
    norm = re.sub(r"\b(avenida|avda|av|calle|pasaje|pje|departamento|depto|casa|venta|en|de|la|el|los|las)\b", " ", norm)
    m = re.search(r"([a-z]{3,}(?:\s+[a-z]{3,})?)\s+(\d{2,5})\b", norm)
    if not m:
        return None
    street = re.sub(r"\s+", " ", m.group(1)).strip()
    num = m.group(2)
    return f"{street} {num}"


def _richness_score(prop: dict[str, Any]) -> tuple[int, float]:
    """Puntúa qué aviso de un grupo duplicado es más completo y atractivo para mostrar."""
    score = 0
    if prop.get("is_favorite"):
        score += 1000
    if prop.get("notes"):
        score += 500
    if prop.get("latitude") is not None and prop.get("longitude") is not None:
        score += 25
    if len(prop.get("description_snippet") or "") > 40:
        score += 20
    if prop.get("surface_useful_m2") or prop.get("surface_total_m2"):
        score += 15
    if prop.get("parking") is not None:
        score += 15
    if prop.get("image_url"):
        score += 10
    if prop.get("bathrooms") is not None:
        score += 5
    # En empate, preferir el de menor precio UF (más atractivo)
    neg_price = -(float(prop["price_uf"]) if prop.get("price_uf") else 999999.0)
    return (score, neg_price)


def deduplicate_properties(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Agrupa propiedades duplicadas (ej. mismo depto en Portal Inmobiliario y TOCTOC, o varias corredoras)
    por dirección normalizada o cercanía GPS (<55 m) + mismas características, dejando la ficha más completa/atractiva.
    """
    if len(items) <= 1:
        return items

    # Precalcular firmas
    enriched_meta = [
        {
            "item": p,
            "street": _extract_street_signature(p),
            "lat": p.get("latitude"),
            "lng": p.get("longitude"),
            "surf": p.get("surface_useful_m2") or p.get("surface_total_m2"),
            "price": float(p["price_uf"]) if p.get("price_uf") else None,
            "bucket": (p.get("comuna_slug") or "", p.get("operation") or "", p.get("property_type") or "", p.get("bedrooms")),
        }
        for p in items
    ]

    # Agrupar por bucket (comuna, operación, tipo, dormitorios) para velocidad O(n)
    buckets: dict[tuple, list[dict[str, Any]]] = {}
    for entry in enriched_meta:
        buckets.setdefault(entry["bucket"], []).append(entry)

    result: list[dict[str, Any]] = []
    for entries in buckets.values():
        # Ordenar por riqueza descendente para que el mejor candidato lidere cada cluster
        entries.sort(key=lambda e: _richness_score(e["item"]), reverse=True)
        clusters: list[list[dict[str, Any]]] = []

        for e in entries:
            matched_cluster = None
            for cl in clusters:
                rep = cl[0]
                # Verificar precio compatible (±10%)
                p1, p2 = rep["price"], e["price"]
                if p1 and p2:
                    if abs(p1 - p2) / max(p1, p2) > 0.10:
                        continue
                # Match 1: misma calle y número
                same_street = bool(rep["street"] and e["street"] and rep["street"] == e["street"])
                # Match 2: GPS muy cercano (< 55 m) y superficie similar (±4 m²)
                same_gps = False
                if not same_street and rep["lat"] is not None and e["lat"] is not None:
                    d_m = haversine_m(float(rep["lat"]), float(rep["lng"]), float(e["lat"]), float(e["lng"]))
                    if d_m <= 55:
                        s1, s2 = rep["surf"], e["surf"]
                        if (s1 is None or s2 is None or abs(float(s1) - float(s2)) <= 4.0) and (
                            not (p1 and p2) or abs(p1 - p2) / max(p1, p2) <= 0.06
                        ):
                            same_gps = True
                if same_street or same_gps:
                    matched_cluster = cl
                    break
            if matched_cluster is not None:
                matched_cluster.append(e)
            else:
                clusters.append([e])

        for cl in clusters:
            best = dict(cl[0]["item"])
            best["duplicate_count"] = len(cl)
            if len(cl) > 1:
                portals = sorted({c["item"]["portal"] for c in cl})
                best["duplicate_note"] = (
                    f"Fusionado ({len(cl)} avisos en {' + '.join(p.upper() for p in portals)}; se muestra el más completo)"
                )
            else:
                best["duplicate_note"] = ""
            result.append(best)

    return result


def apply_post_filters(
    items: list[dict[str, Any]],
    only_meets_plan: bool = False,
    only_auctions: bool = False,
    metro_proximity: str = "todas",
    subsidy_tramo: str = "",
    max_dividend_clp: float | None = None,
    exclude_comunas: list[str] | None = None,
    deduplicate: bool = True,
    status_filter: str = "",
    only_accepts_ds1: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    out = items
    if only_meets_plan:
        out = [p for p in out if p.get("finance", {}).get("meets_plan")]
    if only_auctions:
        out = [p for p in out if p.get("finance", {}).get("is_auction")]
    if status_filter == "any":
        out = [p for p in out if (p.get("user_status") or "") != ""]
    elif status_filter:
        out = [p for p in out if (p.get("user_status") or "") == status_filter]
    if only_accepts_ds1:
        out = [p for p in out if bool((p.get("user_meta") or {}).get("checklist", {}).get("accepts_ds1"))]
    if metro_proximity == "muy_cerca":
        out = [p for p in out if p.get("finance", {}).get("metro_category") == "muy_cerca"]
    elif metro_proximity == "cerca":
        out = [p for p in out if p.get("finance", {}).get("metro_category") in ("muy_cerca", "cerca")]
    elif metro_proximity == "solo_l7_muy_cerca":
        out = [p for p in out if p.get("finance", {}).get("l7_category") == "muy_cerca"]
    elif metro_proximity == "solo_l7":
        out = [p for p in out if p.get("finance", {}).get("l7_category") in ("muy_cerca", "cerca")]
    elif metro_proximity == "solo_actual":
        out = [p for p in out if p.get("finance", {}).get("metro_actual_category") in ("muy_cerca", "cerca")]
    elif metro_proximity == "lejos":
        out = [p for p in out if p.get("finance", {}).get("metro_category") == "lejos"]
    if subsidy_tramo and subsidy_tramo != "todos":
        out = [p for p in out if p.get("finance", {}).get("subsidy_code") == subsidy_tramo]
    if max_dividend_clp is not None:
        out = [
            p
            for p in out
            if p.get("finance", {}).get("applicable")
            and p["finance"].get("dividend_clp", 999999999) <= float(max_dividend_clp)
        ]
    if exclude_comunas:
        excl = {c.strip().lower() for c in exclude_comunas if c.strip()}
        out = [p for p in out if (p.get("comuna_slug") or "").lower() not in excl]
    if deduplicate:
        out = deduplicate_properties(out)
    return out, _build_summary(out)


def sort_properties(properties: list[dict[str, Any]], sort_by: str) -> list[dict[str, Any]]:
    def key_none_last(val: Any, reverse: bool = False):
        if val is None:
            return (1, 0)
        return (0, -float(val) if reverse else float(val))

    if sort_by == "score_desc":
        return sorted(
            properties,
            key=lambda p: (
                0 if p.get("finance", {}).get("meets_plan") else 1,
                -p.get("opportunity_score", 0),
                key_none_last(p.get("finance", {}).get("dividend_clp")),
            ),
        )
    if sort_by == "dividend_asc":
        return sorted(properties, key=lambda p: key_none_last(p.get("finance", {}).get("dividend_clp"), reverse=False))
    if sort_by == "metro_asc":
        return sorted(
            properties,
            key=lambda p: key_none_last(p.get("finance", {}).get("metro_effective_distance_m"), reverse=False),
        )
    if sort_by == "cashflow_desc":
        return sorted(
            properties, key=lambda p: key_none_last(p.get("finance", {}).get("net_rent_cashflow_clp"), reverse=True)
        )
    if sort_by == "uf_m2_asc":
        return sorted(properties, key=lambda p: key_none_last(p.get("uf_per_m2"), reverse=False))
    if sort_by == "price_asc":
        return sorted(properties, key=lambda p: key_none_last(p.get("price_uf"), reverse=False))
    if sort_by == "price_desc":
        return sorted(properties, key=lambda p: key_none_last(p.get("price_uf"), reverse=True))
    if sort_by == "yield_desc":
        return sorted(properties, key=lambda p: key_none_last(p.get("gross_yield_pct"), reverse=True))
    if sort_by == "surface_desc":
        return sorted(
            properties,
            key=lambda p: key_none_last(p.get("surface_useful_m2") or p.get("surface_total_m2"), reverse=True),
        )
    if sort_by == "price_drop":
        return sorted(properties, key=lambda p: key_none_last(p.get("price_change_pct"), reverse=False))
    return sorted(properties, key=lambda p: p.get("last_seen_at") or "", reverse=True)
