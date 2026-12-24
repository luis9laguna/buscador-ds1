"""Motor financiero chileno: Subsidios MINVU DS1 (Tramo 2, 3 y 4), Subsidio a la Tasa y Dividendo Hipotecario."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import quote_plus

from app.metro_santiago import evaluate_metro_proximity


@dataclass
class FinanceConfig:
    """Parámetros financieros del comprador (preconfigurados para el plan DS1 del usuario)."""

    savings_uf: float = 200.0
    # auto | ds1_t2 | ds1_t3 | ds1_t4 | none
    subsidy_mode: str = "auto"

    # Fórmula oficial MINVU DS1 Tramo 2 (zona regular, hasta 1.600 UF): 850 - 0.375 * P, piso 250, tope 550
    t2_max_uf: float = 1600.0
    t2_base_uf: float = 850.0
    t2_slope: float = 0.375
    t2_min_uf: float = 250.0
    t2_cap_uf: float = 550.0

    # DS1 Tramo 3 (siempre 250 UF en tramo superior) y Tramo 4 (siempre 400 UF)
    t3_max_uf: float = 2200.0
    t3_subsidy_uf: float = 250.0

    t4_max_uf: float = 4000.0
    t4_subsidy_uf: float = 400.0

    # Crédito hipotecario (la tasa ingresada ya contempla seguros / CAE)
    rate_used_pct: float = 5.0
    new_rate_discount_pct: float = 1.0  # Ley 21.748 / 21.836: ~1 punto menos para vivienda nueva hasta 6.000 UF
    loan_years: int = 30
    include_insurance: bool = False  # Tasa ya incluye seguros

    # Topes de dividendo mensual en CLP
    max_dividend_depto_clp: float = 400000.0
    ideal_dividend_depto_clp: float = 350000.0
    max_dividend_casa_clp: float = 470000.0
    est_ggcc_depto_clp: float = 75000.0

    # Reglas de calidad y elegibilidad del plan
    min_price_uf: float = 1400.0  # Bajo 1.400 UF suele haber mucha propiedad deteriorada o block
    min_bedrooms_default: int = 3
    allow_2d_under_t2: bool = True  # Permite 2D solo si entra en DS1 Tramo 2 (<= 1.600 UF)
    require_parking_strict: bool = True  # Por defecto exige estacionamiento confirmado (aviso o descripción)
    exclude_blocks: bool = True  # Excluir blocks / vivienda social / propiedades muy deterioradas
    maipu_require_metro: bool = False  # Sin restricción especial en Maipú
    l7_max_distance_m: int = 800  # Máximo 800 m para considerar atractiva la Próxima Línea 7

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "FinanceConfig":
        if not raw:
            return cls()
        valid = {}
        defaults = cls()
        for k in asdict(defaults).keys():
            if k in raw and raw[k] is not None and raw[k] != "":
                default_val = getattr(defaults, k)
                if isinstance(default_val, bool):
                    v = raw[k]
                    valid[k] = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "si", "sí")
                elif isinstance(default_val, int):
                    valid[k] = int(float(raw[k]))
                elif isinstance(default_val, float):
                    valid[k] = float(raw[k])
                else:
                    valid[k] = str(raw[k])
        return cls(**valid)


def compute_ds1_subsidy(price_uf: float, cfg: FinanceConfig) -> dict[str, Any]:
    """
    Calcula el tramo DS1 aplicable y el monto de subsidio en UF según las reglas MINVU zona regular.
    """
    if price_uf <= 0:
        return {"code": "none", "label": "Sin precio", "subsidy_uf": 0.0, "formula": ""}

    mode = cfg.subsidy_mode

    def _calc_t2(p: float) -> float:
        raw = cfg.t2_base_uf - (cfg.t2_slope * p)
        return round(max(cfg.t2_min_uf, min(cfg.t2_cap_uf, raw)), 1)

    if mode == "none":
        return {"code": "none", "label": "Sin subsidio", "subsidy_uf": 0.0, "formula": "Simulación sin subsidio"}

    if mode == "ds1_t2":
        if price_uf <= cfg.t2_max_uf:
            sub = _calc_t2(price_uf)
            return {
                "code": "ds1_t2",
                "label": "DS1 Tramo 2",
                "subsidy_uf": sub,
                "formula": f"{cfg.t2_base_uf:.0f} − {cfg.t2_slope} × {price_uf:,.0f} = {sub:.1f} UF",
            }
        return {
            "code": "out_of_tramo",
            "label": f"Excede Tramo 2 (>{cfg.t2_max_uf:.0f} UF)",
            "subsidy_uf": 0.0,
            "formula": f"Supera tope de {cfg.t2_max_uf:.0f} UF",
        }

    if mode == "ds1_t3":
        if price_uf <= cfg.t3_max_uf:
            sub = round(max(cfg.t3_subsidy_uf, min(400.0, cfg.t2_base_uf - cfg.t2_slope * price_uf)), 1)
            return {
                "code": "ds1_t3",
                "label": "DS1 Tramo 3",
                "subsidy_uf": sub,
                "formula": f"Tramo 3 (≤ {cfg.t3_max_uf:.0f} UF) → {sub:.1f} UF",
            }
        return {
            "code": "out_of_tramo",
            "label": f"Excede Tramo 3 (>{cfg.t3_max_uf:.0f} UF)",
            "subsidy_uf": 0.0,
            "formula": f"Supera tope de {cfg.t3_max_uf:.0f} UF",
        }

    if mode == "ds1_t4":
        if price_uf <= cfg.t4_max_uf:
            sub = round(cfg.t4_subsidy_uf, 1)
            return {
                "code": "ds1_t4",
                "label": "DS1 Tramo 4",
                "subsidy_uf": sub,
                "formula": f"Tramo 4 (≤ {cfg.t4_max_uf:.0f} UF) → {sub:.1f} UF",
            }
        return {
            "code": "out_of_tramo",
            "label": f"Excede Tramo 4 (>{cfg.t4_max_uf:.0f} UF)",
            "subsidy_uf": 0.0,
            "formula": f"Supera tope de {cfg.t4_max_uf:.0f} UF",
        }

    # Modo automático: elige el mejor tramo elegible según el precio en UF
    if price_uf <= cfg.t2_max_uf:
        sub = _calc_t2(price_uf)
        return {
            "code": "ds1_t2",
            "label": "DS1 Tramo 2",
            "subsidy_uf": sub,
            "formula": f"850 − 0,375 × {price_uf:,.0f} = {sub:.1f} UF",
        }
    if price_uf <= cfg.t3_max_uf:
        sub = round(cfg.t3_subsidy_uf, 1)
        return {
            "code": "ds1_t3",
            "label": "DS1 Tramo 3",
            "subsidy_uf": sub,
            "formula": f"Tramo 3 (1.601–2.200 UF) → {sub:.0f} UF",
        }
    if price_uf <= cfg.t4_max_uf:
        sub = round(cfg.t4_subsidy_uf, 1)
        return {
            "code": "ds1_t4",
            "label": "DS1 Tramo 4",
            "subsidy_uf": sub,
            "formula": f"Tramo 4 (2.201–4.000 UF, ahorro 200 UF) → {sub:.0f} UF",
        }
    return {
        "code": "none",
        "label": "Sin DS1 (>4.000 UF)",
        "subsidy_uf": 0.0,
        "formula": "Supera el tope de 4.000 UF del DS1",
    }


def compute_monthly_dividend_uf(loan_uf: float, annual_rate_pct: float, years: int) -> float:
    """Calcula la cuota francesa mensual exacta en UF."""
    if loan_uf <= 0:
        return 0.0
    n = max(12, years * 12)
    r = (annual_rate_pct / 100.0) / 12.0
    if r <= 0:
        return round(loan_uf / n, 3)
    factor = (r * (1.0 + r) ** n) / (((1.0 + r) ** n) - 1.0)
    return round(loan_uf * factor, 3)


def analyze_building_and_space(prop: dict[str, Any], l7_max_distance_m: int = 800) -> dict[str, Any]:
    """
    Entrega pistas transparentes sobre tamaño por dormitorio y riesgo de torre masiva ('gueto vertical'),
    junto con un link directo a Google Maps para inspección visual rápida.
    """
    p_type = (prop.get("property_type") or "departamento").lower()
    comuna_slug = (prop.get("comuna_slug") or "").lower()
    text = f"{prop.get('title') or ''} {prop.get('address') or ''} {prop.get('description_snippet') or ''}".lower()

    surface = prop.get("surface_useful_m2") or prop.get("surface_total_m2")
    beds = prop.get("bedrooms")
    m2_per_bed = round(float(surface) / int(beds), 1) if (surface and beds and int(beds) > 0) else None

    space_label = None
    if m2_per_bed is not None:
        if m2_per_bed >= 24:
            space_label = f"Amplio ({m2_per_bed} m²/dorm)"
        elif m2_per_bed >= 19:
            space_label = f"Buen metraje ({m2_per_bed} m²/dorm)"
        else:
            space_label = f"Compacto ({m2_per_bed} m²/dorm)"

    # Detector de block / vivienda social / propiedad muy deteriorada
    is_block_or_fixer = False
    block_reason = ""
    if p_type != "casa":
        if re.search(
            r"\b(block|blocks|bloque\s+[a-z0-9]|vivienda\s+social|depto\s+social|departamento\s+social|"
            r"para\s+remodelar\s+completo|para\s+reconstruir|deteriorad[oa])\b",
            text,
        ):
            is_block_or_fixer = True
            block_reason = "Posible block / vivienda social o para remodelar completo"
        elif re.search(r"\b(para\s+remodelar|a\s+remodelar)\b", text):
            is_block_or_fixer = True
            block_reason = "Aviso indica 'para remodelar'"
        elif re.search(r"\b(sin\s+ascensor)\b", text) and re.search(r"\bpiso\s*[456]\b", text):
            is_block_or_fixer = True
            block_reason = "Piso 4+ sin ascensor (posible block)"
    else:
        if re.search(r"\b(para\s+reconstruir|para\s+demoler|sitio\s+con\s+casa\s+deteriorada)\b", text):
            is_block_or_fixer = True
            block_reason = "Casa para reconstruir / demoler"

    # Heurística transparente de densidad (sin reemplazar inspección visual)
    density_flag = "neutral"
    density_label = "Revisar fachada en Maps"
    if p_type == "casa":
        density_flag = "low"
        density_label = "Casa (sin gastos comunes ni torre)"
    else:
        high_floor = re.search(r"piso\s*(1[5-9]|2\d|3\d)", text)
        low_building = re.search(
            r"(edificio\s+bajo|4\s+pisos|5\s+pisos|3\s+pisos|condominio\s+bajo|piso\s+[1-3]\b|edificio\s+antiguo)",
            text,
        )
        if is_block_or_fixer:
            density_flag = "high_risk"
            density_label = block_reason
        elif high_floor or (comuna_slug in ("estacion-central", "independencia") and not low_building):
            density_flag = "high_risk"
            density_label = "Posible torre alta — revisar en Maps"
        elif low_building:
            density_flag = "low"
            density_label = "Indicio de edificio bajo / tradicional"

    # Link directo a Google Maps (usa coordenadas GPS exactas si existen)
    lat = prop.get("latitude")
    lng = prop.get("longitude")
    if lat is not None and lng is not None:
        maps_url = f"https://www.google.com/maps/search/?api=1&query={lat},{lng}"
    else:
        addr = prop.get("address") or prop.get("title") or ""
        comuna = prop.get("comuna") or ""
        query = f"{addr}, {comuna}, Chile".strip(", ")
        maps_url = f"https://www.google.com/maps/search/?api=1&query={quote_plus(query)}"

    metro_info = evaluate_metro_proximity(lat, lng, text_hint=text, l7_max_m=l7_max_distance_m)

    # Detector de Remate / 1a Toma / Activo Bancario / Solo Contado
    is_auction = False
    auction_type = ""
    auction_alert = ""

    if re.search(
        r"\b(remate|subasta|martillero|juzgado|primera\s+toma|primer\s+llamado|segundo\s+llamado|rematamos|postura\s+m[ií]nima)\b",
        text,
    ):
        is_auction = True
        auction_type = "Remate / 1ª Toma"
        auction_alert = "ALERTA REMATE: revisar bases, si está ocupada, deudas y si exige pago al contado (usualmente no aplica DS1)"
    elif re.search(
        r"\b(activo\s+bancario|propiedad\s+bancaria|liquidaci[oó]n|bajo\s+tasaci[oó]n|venta\s+r[aá]pida|adjudicada|macal|tattersall)\b",
        text,
    ):
        is_auction = True
        auction_type = "Liquidación / Bancaria"
        auction_alert = "ALERTA OPORTUNIDAD: revisar estado de ocupación, regularización y si acepta crédito + DS1"
    elif re.search(r"\b(cesi[oó]n\s+de\s+derechos|solo\s+contado|s[oó]lo\s+efectivo|sin\s+cr[eé]dito)\b", text):
        is_auction = True
        auction_type = "Derechos / Solo Contado"
        auction_alert = "ALERTA: indica cesión de derechos o solo contado (no califica para DS1 ni hipotecario)"

    return {
        "m2_per_bedroom": m2_per_bed,
        "space_label": space_label,
        "density_flag": density_flag,
        "density_label": density_label,
        "google_maps_url": maps_url,
        "is_auction": is_auction,
        "auction_type": auction_type,
        "auction_alert": auction_alert,
        "is_block_or_fixer": is_block_or_fixer,
        "block_reason": block_reason,
        **metro_info,
    }


PARKING_TRAP_RE = re.compile(
    r"(?:estacionamientos?\s+(?:de\s+)?visitas?|"
    r"estacionamientos?\s+(?:com[uú]n(?:es)?|compartidos?|p[uú]blicos?|rotativos?|no\s+asignados?|por\s+orden\s+de\s+llegada)|"
    r"(?:opci[oó]n|posibilidad|alternativa|factibilidad)\s+(?:de\s+)?(?:arriendo|arrendar|compra|comprar)?\s*(?:de\s+)?estacionamientos?|"
    r"(?:arriendo|se\s+arrienda|arrendar)\s+(?:de\s+)?estacionamientos?|"
    r"estacionamientos?\s+(?:opcional(?:es)?|aparte|no\s+incluido))",
    re.IGNORECASE,
)


def evaluate_parking_clean(
    parking_raw: int | None,
    full_txt: str,
    portal: str = "",
    override_parking: int | None = None,
) -> tuple[int | None, bool, bool]:
    """
    Evalúa estacionamiento filtrando falsos positivos ('estacionamiento de visitas', 'común', 'opción de arriendo').
    Retorna: (parking_val, is_doubtful, is_manual_override).
    """
    if override_parking is not None:
        return int(override_parking), False, True

    low = (full_txt or "").lower()
    has_trap = bool(PARKING_TRAP_RE.search(low))
    cleaned = PARKING_TRAP_RE.sub(" ", low)

    has_explicit_no = bool(
        re.search(r"sin\s+(?:estacionamiento|estac\.?)|no\s+(?:tiene|incluye|cuenta\s+con)\s+estacionamiento", cleaned)
    )
    has_positive_clean = bool(
        re.search(
            r"(\bestacionamiento|\bestac\.?\b|\bgarage\b|\bcochera\b|\b[1-4]\s*e\b|\+\s*e\b|\bc/\s*e(st)?\b|\bcon\s+est\b|entrada\s+de\s+auto|capacidad\s+para\s+\d+\s*(?:auto|veh[ií]culo))",
            cleaned,
        )
    )

    if has_explicit_no:
        return 0, False, False

    # Si venía parking=1 desde TOCTOC pero la única mención en la descripción era una frase trampa -> falso positivo!
    if parking_raw is not None and int(parking_raw) >= 1:
        if has_trap and not has_positive_clean and portal == "toctoc":
            return 0, True, False
        return int(parking_raw), False, False

    if parking_raw == 0:
        return 0, False, False

    if has_positive_clean:
        return 1, False, False
    if has_trap:
        return 0, True, False
    return None, False, False


def evaluate_property_finance(
    prop: dict[str, Any],
    uf_clp: float,
    cfg: FinanceConfig,
    estimated_rent_clp: float | None = None,
    user_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evalúa subsidio DS1, crédito hipotecario, dividendo mensual y calce con el plan del usuario."""
    overrides = user_overrides or {}
    space_info = analyze_building_and_space(prop, l7_max_distance_m=cfg.l7_max_distance_m)

    # Si el usuario verificó distancia manual al Metro, sobreescribir categoría/distancia
    if overrides.get("metro_distance_m") is not None and str(overrides.get("metro_distance_m")) != "":
        ov_m = max(0, int(round(float(overrides["metro_distance_m"]))))
        ov_min = max(1, int(round(ov_m / 80.0)))
        ov_cat = "muy_cerca" if ov_m <= 800 else ("cerca" if ov_m <= 1200 else "lejos")
        space_info["metro_distance_m"] = ov_m
        space_info["metro_effective_distance_m"] = ov_m
        space_info["metro_walk_min"] = ov_min
        space_info["metro_category"] = ov_cat
        space_info["metro_actual_category"] = ov_cat
        space_info["metro_source"] = "manual"
        st_name = space_info.get("metro_station") or "Metro"
        dist_lbl = f"{ov_m} m" if ov_m < 1000 else f"{ov_m / 1000:.1f} km"
        space_info["metro_label"] = f"{dist_lbl} ({ov_min} min) · {st_name} (verificado ✓)"

    if (prop.get("operation") or "venta") != "venta" or not prop.get("price_uf"):
        return {
            "applicable": False,
            **space_info,
        }

    price_uf = float(prop["price_uf"])
    # Descartar avisos con precio atípico (< 500 UF suelen ser errores de publicación, derechos o solo pie)
    if price_uf < 500:
        return {
            "applicable": False,
            "meets_plan": False,
            "plan_warnings": [f"Precio atípico ({price_uf:.0f} UF): posible error de aviso o solo pie"],
            **space_info,
        }
    condition = (prop.get("condition") or "usado").lower()
    p_type = (prop.get("property_type") or "departamento").lower()
    beds = prop.get("bedrooms")
    baths = prop.get("bathrooms")
    parking = prop.get("parking")

    # 1. Subsidio DS1
    sub = compute_ds1_subsidy(price_uf, cfg)
    subsidy_uf = float(sub["subsidy_uf"])
    savings_uf = float(cfg.savings_uf)
    total_down_uf = round(min(price_uf, savings_uf + subsidy_uf), 1)
    loan_uf = round(max(0.0, price_uf - total_down_uf), 1)
    ltv_pct = round((loan_uf / price_uf) * 100, 1) if price_uf > 0 else 0.0

    # 2. Tasa de interés (rebaja por vivienda nueva Ley 21.748 hasta 6.000 UF)
    is_new = condition == "proyecto"
    has_rate_subsidy = is_new and price_uf <= 6000.0
    rate_pct = round(max(1.5, cfg.rate_used_pct - (cfg.new_rate_discount_pct if has_rate_subsidy else 0.0)), 2)

    # 3. Dividendo mensual (tasa ingresada ya considera seguros / CAE)
    div_base_uf = compute_monthly_dividend_uf(loan_uf, rate_pct, cfg.loan_years)
    div_total_uf = round(div_base_uf, 2)
    div_base_clp = round(div_base_uf * uf_clp)
    div_total_clp = div_base_clp

    # 4. Topes de dividendo (casa vs departamento)
    div_limit_clp = cfg.max_dividend_casa_clp if p_type == "casa" else cfg.max_dividend_depto_clp
    ideal_limit_clp = 400000.0 if p_type == "casa" else cfg.ideal_dividend_depto_clp
    within_div_limit = div_total_clp <= div_limit_clp
    is_ideal_div = div_total_clp <= ideal_limit_clp

    ggcc_override = overrides.get("ggcc_clp")
    if ggcc_override is not None and str(ggcc_override) != "":
        ggcc_est = max(0.0, float(ggcc_override))
        ggcc_is_verified = True
    else:
        ggcc_est = 0.0 if p_type == "casa" else cfg.est_ggcc_depto_clp
        ggcc_is_verified = False
    total_monthly_clp = round(div_total_clp + ggcc_est)

    # 4b. Renta líquida mínima bancaria (regla 4x dividendo = 25% carga) y efectivo real necesario hoy
    min_income_clp = round(div_total_clp * 4)
    is_direct_owner = bool(overrides.get("direct_owner"))
    savings_clp = round(savings_uf * uf_clp)
    # Usada (~30 UF: tasación, títulos, notaría, CBR y 0,8% timbres) vs Nueva DFL 2 (~22 UF: timbres 0,2% + rebaja CBR)
    # Nota MINVU: DS1 Tramo 2 y 3 no tienen aporte estatal adicional para gastos operacionales (solo Tramo 1).
    op_costs_uf = 22.0 if is_new else 30.0
    op_costs_note = "Nueva DFL 2 ~22 UF" if is_new else "Usada ~30 UF"
    op_costs_clp = round(op_costs_uf * uf_clp)
    broker_fee_uf = 0.0 if (is_direct_owner or is_new) else round(price_uf * 0.0238, 1)  # 2% + IVA ($0 dueño directo o inmobiliaria)
    broker_fee_clp = 0 if (is_direct_owner or is_new) else round(broker_fee_uf * uf_clp)
    extra_cash_with_broker_clp = op_costs_clp + broker_fee_clp
    total_cash_today_clp = savings_clp + extra_cash_with_broker_clp

    # 5. Flujo mensual si se arrienda después del 1er año
    net_rent_cashflow_clp = (
        round(float(estimated_rent_clp) - div_total_clp) if estimated_rent_clp else None
    )

    # 6. Evaluación inteligente de reglas del plan del usuario
    plan_reasons_ok: list[str] = []
    plan_warnings: list[str] = []
    meets_bedrooms = True
    meets_bathrooms = True
    meets_parking = True
    meets_tramo = sub["code"] not in ("out_of_tramo",)
    meets_min_price = price_uf >= cfg.min_price_uf
    meets_quality = not (cfg.exclude_blocks and space_info.get("is_block_or_fixer"))

    if not meets_min_price:
        plan_warnings.append(f"Bajo tu piso de {cfg.min_price_uf:.0f} UF (suele ser propiedad muy deteriorada)")

    if not meets_quality:
        plan_warnings.append(space_info.get("block_reason") or "Descartado por block / para remodelar")

    # Regla de dormitorios: 3D normal, pero permite 2D si entra en DS1 Tramo 2 (<= 1.600 UF)
    if beds is None:
        plan_warnings.append("Dormitorios no indicados en aviso")
    elif int(beds) >= cfg.min_bedrooms_default:
        plan_reasons_ok.append(f"{beds} dormitorios (cumple mínimo 3D)")
    elif cfg.allow_2d_under_t2 and int(beds) == 2 and price_uf <= cfg.t2_max_uf:
        plan_reasons_ok.append("2D permitido por ganga DS1 Tramo 2 (≤ 1.600 UF)")
    else:
        meets_bedrooms = False
        plan_warnings.append(f"Solo {beds}D (pides ≥3D, o 2D solo ≤ {cfg.t2_max_uf:.0f} UF)")

    # Baños (1 baño está perfecto e incluso ahorra espacio)
    if baths is not None and int(baths) < 1:
        meets_bathrooms = False
        plan_warnings.append("Sin baño indicado")
    elif baths == 1 and (beds or 0) >= 3:
        plan_reasons_ok.append("3D + 1B (mejor aprovechamiento del espacio)")

    # Estacionamiento limpio (descarta 'estacionamiento de visitas', 'común', 'opción de arriendo' y respeta override manual)
    full_txt = f"{prop.get('title') or ''} {prop.get('address') or ''} {prop.get('description_snippet') or ''}"
    ov_park = overrides.get("parking")
    ov_park_int = int(ov_park) if (ov_park is not None and str(ov_park) != "") else None
    inferred_parking, parking_doubtful, parking_verified = evaluate_parking_clean(
        parking,
        full_txt,
        portal=str(prop.get("portal") or ""),
        override_parking=ov_park_int,
    )

    if inferred_parking is not None and int(inferred_parking) >= 1:
        tag = " (verificado ✓)" if parking_verified else ""
        plan_reasons_ok.append(f"Con estacionamiento ({inferred_parking}){tag}")
    elif inferred_parking == 0:
        meets_parking = False
        if parking_doubtful:
            plan_warnings.append("Solo menciona estacionamiento de visitas/común o en arriendo (no privado)")
        else:
            plan_warnings.append("Sin estacionamiento privado" + (" (verificado ✓)" if parking_verified else ""))
    else:
        if cfg.require_parking_strict:
            meets_parking = False
        plan_warnings.append("Estacionamiento no confirmado en aviso ni descripción")

    # Dividendo
    if is_ideal_div:
        plan_reasons_ok.append(f"Dividendo ideal: ${div_total_clp:,.0f}/mes".replace(",", "."))
    elif within_div_limit:
        plan_reasons_ok.append(f"Dividendo dentro de tu límite (≤ ${div_limit_clp:,.0f})".replace(",", "."))
    else:
        plan_warnings.append(
            f"Dividendo est. ${div_total_clp:,.0f} supera límite de ${div_limit_clp:,.0f}".replace(",", ".")
        )

    if has_rate_subsidy:
        plan_reasons_ok.append(f"Vivienda nueva: tasa rebajada a {rate_pct}% (-{cfg.new_rate_discount_pct:.1f} pt)")

    if net_rent_cashflow_clp is not None and net_rent_cashflow_clp >= 0:
        plan_reasons_ok.append(
            f"Se paga sola al arrendar (+${net_rent_cashflow_clp:,.0f}/mes sobre dividendo)".replace(",", ".")
        )

    if ltv_pct > 90:
        plan_warnings.append(f"Financiamiento alto ({ltv_pct}% LTV): revisar pie mínimo del banco")

    if space_info.get("is_auction"):
        plan_warnings.insert(0, space_info["auction_alert"])

    meets_plan = (
        meets_tramo
        and meets_min_price
        and meets_quality
        and meets_bedrooms
        and meets_bathrooms
        and meets_parking
        and within_div_limit
    )

    return {
        "applicable": True,
        "subsidy_code": sub["code"],
        "subsidy_label": sub["label"],
        "subsidy_uf": subsidy_uf,
        "subsidy_formula": sub["formula"],
        "savings_uf": savings_uf,
        "total_down_uf": total_down_uf,
        "loan_uf": loan_uf,
        "ltv_pct": ltv_pct,
        "interest_rate_pct": rate_pct,
        "has_rate_subsidy": has_rate_subsidy,
        "loan_years": cfg.loan_years,
        "dividend_base_uf": div_base_uf,
        "dividend_base_clp": div_base_clp,
        "dividend_uf": div_total_uf,
        "dividend_clp": div_total_clp,
        "dividend_limit_clp": div_limit_clp,
        "within_dividend_limit": within_div_limit,
        "is_ideal_dividend": is_ideal_div,
        "est_ggcc_clp": ggcc_est,
        "ggcc_is_verified": ggcc_is_verified,
        "total_monthly_clp": total_monthly_clp,
        "min_income_clp": min_income_clp,
        "is_direct_owner": is_direct_owner,
        "savings_clp": savings_clp,
        "op_costs_uf": op_costs_uf,
        "op_costs_note": op_costs_note,
        "op_costs_clp": op_costs_clp,
        "broker_fee_uf": broker_fee_uf,
        "broker_fee_clp": broker_fee_clp,
        "extra_cash_with_broker_clp": extra_cash_with_broker_clp,
        "total_cash_today_clp": total_cash_today_clp,
        "net_rent_cashflow_clp": net_rent_cashflow_clp,
        "meets_plan": meets_plan,
        "has_parking": bool(inferred_parking and int(inferred_parking) >= 1),
        "effective_parking": inferred_parking,
        "parking_doubtful": parking_doubtful,
        "parking_verified": parking_verified,
        "plan_reasons_ok": plan_reasons_ok,
        "plan_warnings": plan_warnings,
        **space_info,
    }
