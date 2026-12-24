"""Motor de análisis inmobiliario: UF/m² vs zona, rentabilidad por arriendo, subsidio DS1 y dividendo."""

from __future__ import annotations

import re
import statistics
import unicodedata
from datetime import datetime, timezone
from typing import Any

from app.finance import FinanceConfig, evaluate_property_finance
from app.metro_santiago import haversine_m


def enrich_properties(
    properties: list[dict[str, Any]],
    rent_benchmarks: list[dict[str, Any]],
    uf_clp: float,
    finance_cfg: FinanceConfig | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Enriquece cada propiedad con:
    - Comparativa de UF/m² contra la mediana de su comuna y tipo
    - Arriendo estimado de la zona, Cap Rate bruto anual (%) y años de recuperación
    - Simulación DS1 (Tramo 2 / 3 / 4), tasa rebajada vivienda nueva y dividendo mensual estimado
    - Flujo mensual neto si se arrienda (Arriendo − Dividendo) y calce con el plan del comprador
    - Puntaje de potencial (0-100) y razones claras
    """
    cfg = finance_cfg or FinanceConfig()

    # 1. Indexar benchmarks de arriendo
    bench_map: dict[tuple[str, str, int], dict[str, Any]] = {}
    for b in rent_benchmarks:
        bench_map[(b["comuna_slug"], b["property_type"], int(b["bedrooms"]))] = b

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
        c_slug = p.get("comuna_slug") or ""
        p_type = p.get("property_type") or "departamento"
        op = p.get("operation") or "venta"
        beds = p.get("bedrooms")
        surface = p.get("surface_useful_m2") or p.get("surface_total_m2")

        price_uf = p.get("price_uf")
        price_clp = p.get("price_clp")
        if price_uf and not price_clp and uf_clp > 0:
            price_clp = round(float(price_uf) * uf_clp)
            p["price_clp"] = price_clp
        elif price_clp and not price_uf and uf_clp > 0:
            price_uf = round(float(price_clp) / uf_clp, 2)
            p["price_uf"] = price_uf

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

        # Simulación financiera DS1 + Hipotecario + Espacio/Google Maps
        fin = evaluate_property_finance(p, uf_clp=uf_clp, cfg=cfg, estimated_rent_clp=est_rent_clp)
        p["finance"] = fin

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
        try:
            first_dt = datetime.fromisoformat(p["first_seen_at"])
            days_tracked = max(0, (now - first_dt).days)
        except Exception:
            pass
        p["days_tracked"] = days_tracked

        # Puntaje aditivo transparente (0-100) según prioridad exacta del usuario:
        # 1) 3D + Estacionamiento (hasta 37 pts)
        # 2) Cercanía al Metro / Próxima L7 <= 800m (hasta 19 pts)
        # 3) Casa > Departamento (hasta 11 pts)
        # 4) Superficie >= 50 m² (hasta 6 pts)
        # 5) Comuna preferida: Conchalí (+10) > Quinta Normal (+6) > La Florida (+3)
        # 6) Precio / Dividendo / UF/m² (hasta 17 pts)
        score = 0.0
        score_breakdown: list[str] = []
        highlights: list[str] = []

        # 1. Dormitorios + Estacionamiento (lo que más suma por mucho: hasta 37 pts)
        if beds is not None and int(beds) >= 3:
            score += 21
            score_breakdown.append(f"+21 pts: {beds} dormitorios")
        elif beds == 2 and price_uf is not None and float(price_uf) <= cfg.t2_max_uf:
            score += 9
            score_breakdown.append("+9 pts: 2D económico (DS1 Tramo 2)")
        elif beds == 2:
            score += 3
            score_breakdown.append("+3 pts: 2 dormitorios")

        if (p.get("parking") or 0) >= 1 or fin.get("has_parking"):
            score += 16
            score_breakdown.append(f"+16 pts: Estacionamiento confirmado ({p.get('parking') or 1})")
            highlights.append("Estacionamiento confirmado")

        # 2. Cercanía al Metro operativo o Próxima Línea 7 <= 800m (hasta 19 pts)
        eff_m = fin.get("metro_effective_distance_m")
        if fin.get("metro_category") == "muy_cerca":
            score += 19
            if fin.get("l7_category") == "muy_cerca" and (fin.get("metro_actual_category") != "muy_cerca"):
                score_breakdown.append(f"+19 pts: Próxima {fin['l7_station']} ({fin['l7_distance_m']} m)")
                highlights.append(f"A {fin['l7_walk_min']} min de Próxima {fin['l7_station']}")
            else:
                score_breakdown.append(f"+19 pts: Muy cerca Metro {fin['metro_station']} ({fin['metro_distance_m']} m)")
                highlights.append(f"A {fin['metro_walk_min']} min de Metro {fin['metro_station']}")
        elif fin.get("metro_category") == "cerca":
            score += 10
            score_breakdown.append(f"+10 pts: Cerca Metro {fin.get('metro_station') or ''} ({eff_m or '≤1.2km'} m)")
        elif eff_m is not None and eff_m <= 1800:
            score += 4
            score_breakdown.append(f"+4 pts: Metro a {eff_m / 1000:.1f} km")

        # 3. Casa suma más que Departamento (hasta 11 pts)
        if p_type == "casa":
            score += 11
            score_breakdown.append("+11 pts: Casa (sin GGCC)")
            highlights.append("Casa (sin GGCC)")
        else:
            score += 3
            score_breakdown.append("+3 pts: Departamento")

        # 4. Superficie >= 50 m² (hasta 6 pts)
        if surface is not None:
            s_val = float(surface)
            if s_val >= 60:
                score += 6
                score_breakdown.append(f"+6 pts: Amplia ({s_val:.0f} m²)")
            elif s_val >= 50:
                score += 4
                score_breakdown.append(f"+4 pts: Buen tamaño ({s_val:.0f} m² ≥ 50 m²)")

        # 5. Comunas preferidas (Conchalí +10 > Quinta Normal +6 > La Florida +3)
        if c_slug == "conchali":
            score += 10
            score_breakdown.append("+10 pts: Comuna preferida (Conchalí)")
        elif c_slug == "quinta-normal":
            score += 6
            score_breakdown.append("+6 pts: Comuna preferida (Quinta Normal)")
        elif c_slug == "la-florida":
            score += 3
            score_breakdown.append("+3 pts: Comuna preferida (La Florida)")

        # 6. Precio / Dividendo / Valor relativo (hasta 17 pts)
        if fin.get("applicable"):
            if fin.get("is_ideal_dividend"):
                score += 11
                score_breakdown.append(f"+11 pts: Dividendo ideal (${fin['dividend_clp']:,.0f}/mes)".replace(",", "."))
                highlights.append(f"Dividendo ideal (${fin['dividend_clp']:,.0f}/mes)".replace(",", "."))
            elif fin.get("within_dividend_limit"):
                score += 7
                score_breakdown.append(f"+7 pts: Dividendo dentro del límite (${fin['dividend_clp']:,.0f}/mes)".replace(",", "."))

            if fin.get("subsidy_code") == "ds1_t2":
                score += 3
                score_breakdown.append(f"+3 pts: DS1 Tramo 2 ({fin['subsidy_uf']:.0f} UF subsidio)")

        if uf_m2_diff_pct is not None:
            if uf_m2_diff_pct <= -10:
                score += 3
                score_breakdown.append(f"+3 pts: Precio/m² {abs(uf_m2_diff_pct):.0f}% bajo la zona")
                highlights.append(f"{abs(uf_m2_diff_pct):.0f}% bajo la zona")
            elif uf_m2_diff_pct <= 0:
                score += 1
                score_breakdown.append("+1 pt: Precio/m² bajo mediana zona")

        score_int = max(0, min(100, round(score)))
        p["opportunity_score"] = score_int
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
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    out = items
    if only_meets_plan:
        out = [p for p in out if p.get("finance", {}).get("meets_plan")]
    if only_auctions:
        out = [p for p in out if p.get("finance", {}).get("is_auction")]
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
