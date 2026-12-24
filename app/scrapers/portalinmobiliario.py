"""Scraper Playwright para Portal Inmobiliario (con paginación y pausa manual si aparece verificación)."""

from __future__ import annotations

import re
from typing import Any

from app.config import resolve_comuna
from app.scrapers.base import (
    Page,
    ScrapeController,
    is_verification_page,
    parse_chilean_number,
    parse_range_first_or_avg,
    polite_delay,
)


def build_pi_url(
    operation: str,
    property_type: str,
    condition: str,
    comuna_info: dict[str, str],
    page_num: int = 1,
    bedrooms_filter: int | None = None,
    sort_price_asc: bool = False,
    require_parking: bool = False,
) -> str:
    op = "arriendo" if operation == "arriendo" else "venta"
    p_type = "casa" if property_type == "casa" else "departamento"
    location = f"{comuna_info['slug']}-{comuna_info['region_pi']}"

    segments = [op, p_type]
    if op == "venta":
        if condition == "usado":
            segments.append("propiedades-usadas")
        elif condition == "proyecto":
            segments.append("propiedades-nuevas")
        if bedrooms_filter and bedrooms_filter >= 1:
            segments.append(f"{bedrooms_filter}-dormitorios")
    segments.append(location)

    modifiers: list[str] = []
    if page_num > 1:
        offset = (page_num - 1) * 48 + 1
        modifiers.append(f"Desde_{offset}")
    if op == "venta":
        if sort_price_asc:
            modifiers.append("OrderId_PRICE")
        if sort_price_asc or require_parking:
            modifiers.append("NoIndex_True")
        if require_parking:
            modifiers.append("Cocheras_1")

    base = "https://www.portalinmobiliario.com/" + "/".join(segments)
    if modifiers:
        return f"{base}/_{'_'.join(modifiers)}"
    return base


def _extract_cards_js() -> str:
    return """() => {
        const nodes = Array.from(document.querySelectorAll('li.ui-search-layout__item'));
        const cards = nodes.length ? nodes : Array.from(document.querySelectorAll('div.poly-card'));
        const out = [];
        for (const el of cards) {
            const linkEl = el.querySelector('a[href*="/MLC-"], a.poly-component__title, a[href*="portalinmobiliario.com"]');
            if (!linkEl) continue;
            const href = linkEl.href || '';
            const titleEl = el.querySelector('.poly-component__title, h2, h3');
            const title = (titleEl ? titleEl.innerText : linkEl.innerText || '').trim();
            const imgEl = el.querySelector('img.poly-component__picture, img');
            const image = imgEl ? (imgEl.getAttribute('data-src') || imgEl.src || '') : '';
            const locEl = el.querySelector('.poly-component__location');
            const location = locEl ? locEl.innerText.trim() : '';
            const priceCurrEl = el.querySelector('.andes-money-amount__currency-symbol');
            const priceValEl = el.querySelector('.andes-money-amount__fraction');
            const attrs = Array.from(el.querySelectorAll('.poly-attributes_list__item, .ui-search-card-attributes__attribute'))
                .map(a => a.innerText.trim())
                .filter(Boolean);
            const fullText = (el.innerText || '').trim();
            out.push({
                href,
                title,
                image,
                location,
                currency: priceCurrEl ? priceCurrEl.innerText.trim() : '',
                priceText: priceValEl ? priceValEl.innerText.trim() : '',
                attrs,
                fullText,
            });
        }
        return out;
    }"""


def _parse_pi_card(
    raw: dict[str, Any],
    comuna_info: dict[str, str],
    operation: str,
    property_type: str,
    requested_condition: str,
    uf_clp: float,
    assumed_bedrooms: int | None = None,
    assumed_parking: bool = False,
) -> dict[str, Any] | None:
    href = (raw.get("href") or "").split("#")[0].split("?")[0].strip()
    if not href:
        return None

    m_id = re.search(r"(MLC-\d+)", href)
    ext_id = m_id.group(1) if m_id else href

    full_text = raw.get("fullText") or ""
    lines = [ln.strip() for ln in full_text.splitlines() if ln.strip()]
    full_low = full_text.lower()

    # Detectar condición (usado vs proyecto)
    is_project = (
        any(ln.upper() == "PROYECTO" for ln in lines[:3])
        or "unidades disponibles" in full_low
        or "en construcción" in full_low
        or "en blanco" in full_low
        or "en verde" in full_low
    )
    if operation == "arriendo":
        item_condition = "proyecto" if is_project else "usado"
    elif is_project:
        item_condition = "proyecto"
    elif requested_condition in ("usado", "proyecto"):
        item_condition = requested_condition
    else:
        item_condition = "usado"

    # Parsear precio
    currency_sym = (raw.get("currency") or "").upper()
    price_val = parse_chilean_number(raw.get("priceText"))
    if price_val is None:
        # Fallback desde texto completo
        m_uf = re.search(r"UF\s*([\d\.,]+)", full_text, re.IGNORECASE)
        m_clp = re.search(r"\$\s*([\d\.,]+)", full_text)
        if m_uf:
            currency_sym = "UF"
            price_val = parse_chilean_number(m_uf.group(1))
        elif m_clp:
            currency_sym = "$"
            price_val = parse_chilean_number(m_clp.group(1))

    if not price_val or price_val <= 0:
        return None

    if "UF" in currency_sym:
        currency_original = "UF"
        price_uf = round(price_val, 2)
        price_clp = round(price_uf * uf_clp) if uf_clp > 0 else None
    else:
        currency_original = "CLP"
        price_clp = round(price_val)
        price_uf = round(price_clp / uf_clp, 2) if uf_clp > 0 else None

    # Parsear atributos (dormitorios, baños, m² útiles / totales)
    attrs = raw.get("attrs") or []
    attr_sources = list(attrs) + lines
    bedrooms: int | None = None
    bathrooms: int | None = None
    surface_useful: float | None = None
    surface_total: float | None = None

    for chunk in attr_sources:
        low = chunk.lower()
        if bedrooms is None and "dorm" in low:
            n = parse_range_first_or_avg(low)
            if n is not None and 0 <= n <= 20:
                bedrooms = int(round(n))
        elif bathrooms is None and ("baño" in low or "bano" in low):
            n = parse_range_first_or_avg(low)
            if n is not None and 0 <= n <= 20:
                bathrooms = int(round(n))
        elif "m²" in low or "m2" in low:
            n = parse_range_first_or_avg(low)
            if n is not None and n > 5:
                if "útil" in low or "util" in low:
                    if surface_useful is None:
                        surface_useful = round(n, 1)
                elif "total" in low:
                    if surface_total is None:
                        surface_total = round(n, 1)
                else:
                    if surface_total is None:
                        surface_total = round(n, 1)

    if surface_total is None and surface_useful is not None:
        surface_total = surface_useful

    title = (raw.get("title") or "").strip()
    if not title or title.lower() in ("departamento en venta", "casa en venta"):
        title = raw.get("location") or f"{property_type.title()} en {comuna_info['name']}"

    location = (raw.get("location") or "").strip()
    neighborhood = ""
    if "," in location:
        parts = [p.strip() for p in location.split(",") if p.strip()]
        if len(parts) >= 2:
            neighborhood = parts[-2]

    # Detectar pistas de estacionamiento/bodega en título o ubicación
    hint_text = f"{title} {location}".lower()
    parking = 1 if re.search(r"estacionamiento|estac\.?|est\.?\s*y\s*bod", hint_text) else None
    if assumed_parking:
        parking = max(parking or 0, 1)
    if bedrooms is None and assumed_bedrooms:
        bedrooms = assumed_bedrooms
    storage = 1 if re.search(r"bodega|\bbd\.?\b|\bbod\.?\b", hint_text) else None

    return {
        "portal": "portalinmobiliario",
        "external_id": ext_id,
        "url": href,
        "title": title,
        "operation": operation,
        "condition": item_condition,
        "property_type": property_type,
        "comuna": comuna_info["name"],
        "comuna_slug": comuna_info["slug"],
        "neighborhood": neighborhood,
        "address": location or title,
        "price_uf": price_uf,
        "price_clp": price_clp,
        "currency_original": currency_original,
        "surface_total_m2": surface_total,
        "surface_useful_m2": surface_useful,
        "bedrooms": bedrooms,
        "bathrooms": bathrooms,
        "parking": parking,
        "storage": storage,
        "image_url": raw.get("image") or "",
        "seller": "",
    }


def scrape_portalinmobiliario(
    page: Page,
    comuna: str,
    operation: str = "venta",
    property_type: str = "departamento",
    condition: str = "usado",
    max_pages: int = 2,
    uf_clp: float = 39500.0,
    controller: ScrapeController | None = None,
    bedrooms_filter: int | None = None,
    sort_price_asc: bool = False,
    require_parking: bool = False,
) -> list[dict[str, Any]]:
    """
    Extrae ofertas desde Portal Inmobiliario respetando pausas corteses.
    Si el portal muestra una verificación de seguridad, pausa automáticamente para que el usuario
    la complete en la ventana visible de Chromium y luego continúa sin perder los datos.
    """
    ctrl = controller or ScrapeController()
    comuna_info = resolve_comuna(comuna)
    collected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    use_beds = bedrooms_filter if operation == "venta" else None
    use_sort = sort_price_asc if operation == "venta" else False
    use_park = require_parking if operation == "venta" else False
    filter_tag = ""
    if use_beds or use_sort or use_park:
        parts = []
        if use_beds:
            parts.append(f"{use_beds}D")
        if use_park:
            parts.append("1+estac")
        if use_sort:
            parts.append("menor→mayor")
        filter_tag = f" [{' · '.join(parts)}]"

    for page_num in range(1, max(1, max_pages) + 1):
        ctrl.check_cancelled()
        url = build_pi_url(
            operation,
            property_type,
            condition,
            comuna_info,
            page_num=page_num,
            bedrooms_filter=use_beds,
            sort_price_asc=use_sort,
            require_parking=use_park,
        )
        ctrl.log(
            f"Portal Inmobiliario -> Página {page_num}/{max_pages} "
            f"({operation} {property_type} {condition if operation == 'venta' else ''} en {comuna_info['name']}{filter_tag})..."
        )

        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=30000)
        except Exception as exc:
            ctrl.log(f"Portal Inmobiliario -> Error al cargar página {page_num}: {exc}")
            break

        page.wait_for_timeout(1800)
        ctrl.check_cancelled()

        # Detectar muro de verificación / captcha o HTTP 403
        blocked, reason = is_verification_page(page)
        if not blocked and resp and resp.status == 403:
            blocked, reason = True, "respuesta 403 / control anti-bot"
        if blocked:
            ok = ctrl.wait_for_manual_verification("Portal Inmobiliario", reason)
            if not ok:
                ctrl.log("Portal Inmobiliario -> Tiempo agotado esperando verificación manual.")
                break
            # Esperar a que cargue la página tras la verificación del usuario
            page.wait_for_timeout(2000)
            still_blocked, _ = is_verification_page(page)
            if still_blocked:
                # Reintentar navegar a la URL objetivo ahora que la sesión fue verificada
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=25000)
                    page.wait_for_timeout(1800)
                except Exception:
                    pass

        # Hacer scroll suave para que carguen las imágenes lazy
        try:
            page.evaluate("window.scrollTo(0, document.body.scrollHeight * 0.45)")
            page.wait_for_timeout(600)
            page.evaluate("window.scrollTo(0, document.body.scrollHeight * 0.85)")
            page.wait_for_timeout(600)
        except Exception:
            pass

        raw_cards = page.evaluate(_extract_cards_js())
        if not raw_cards:
            ctrl.log(f"Portal Inmobiliario -> No se encontraron más avisos en página {page_num}.")
            break

        page_added = 0
        for raw in raw_cards:
            parsed = _parse_pi_card(
                raw,
                comuna_info,
                operation,
                property_type,
                condition,
                uf_clp,
                assumed_bedrooms=use_beds,
                assumed_parking=use_park,
            )
            if not parsed:
                continue
            if parsed["external_id"] in seen_ids:
                continue
            seen_ids.add(parsed["external_id"])
            collected.append(parsed)
            page_added += 1

        ctrl.log(f"Portal Inmobiliario -> Página {page_num}: {page_added} avisos procesados.")

        # Si trajo menos de 20 tarjetas, probablemente es la última página
        if len(raw_cards) < 20:
            break

        if page_num < max_pages:
            polite_delay(ctrl, 2.5, 4.5)

    return collected
