"""Scraper para TOCTOC: modo ultrarrápido HTTP (ideal para nube/24-7) + respaldo Playwright."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app import uf_service
from app.config import resolve_comuna
from app.scrapers.base import (
    Page,
    ScrapeController,
    is_verification_page,
    parse_chilean_number,
    polite_delay,
)

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-CL,es;q=0.9",
}


def _detect_parking_and_storage(text: str) -> tuple[int | None, int | None]:
    low = (text or "").lower()
    parking: int | None = None
    storage: int | None = None

    # Limpiar menciones trampa (estacionamiento de visitas, común, opción de arriendo, etc.)
    cleaned_park = re.sub(
        r"(?:estacionamientos?\s+(?:de\s+)?visitas?|"
        r"estacionamientos?\s+(?:com[uú]n(?:es)?|compartidos?|p[uú]blicos?|rotativos?|no\s+asignados?|por\s+orden\s+de\s+llegada)|"
        r"(?:opci[oó]n|posibilidad|alternativa|factibilidad)\s+(?:de\s+)?(?:arriendo|arrendar|compra|comprar)?\s*(?:de\s+)?estacionamientos?|"
        r"(?:arriendo|se\s+arrienda|arrendar)\s+(?:de\s+)?estacionamientos?|"
        r"estacionamientos?\s+(?:opcional(?:es)?|aparte|no\s+incluido))",
        " ",
        low,
    )

    if re.search(r"sin\s+(?:estacionamiento|estac\.?)|no\s+(?:tiene|incluye|cuenta\s+con)\s+estacionamiento", cleaned_park):
        parking = 0
    else:
        m_num = re.search(r"(\d+)\s*estacionamiento", cleaned_park)
        if m_num:
            val = int(m_num.group(1))
            if 0 <= val <= 10:
                parking = val
        elif re.search(r"\bestacionamiento|\bestac\.?\b|\bgarage\b|\bcochera\b|entrada\s+de\s+auto", cleaned_park):
            parking = 1

    if re.search(r"sin\s+bodega", low):
        storage = 0
    else:
        m_bod = re.search(r"(\d+)\s*bodega", low)
        if m_bod:
            val = int(m_bod.group(1))
            if 0 <= val <= 10:
                storage = val
        elif re.search(r"\bbodega\b|\bbd\.?\b", low):
            storage = 1

    return parking, storage


def _parse_int_from_list(vals: Any) -> int | None:
    if not vals:
        return None
    if isinstance(vals, (int, float)):
        return int(vals)
    if isinstance(vals, list):
        nums = []
        for v in vals:
            n = parse_chilean_number(str(v))
            if n is not None:
                nums.append(int(round(n)))
        return nums[0] if nums else None
    n = parse_chilean_number(str(vals))
    return int(round(n)) if n is not None else None


def _parse_surface_from_list(vals: Any) -> tuple[float | None, float | None]:
    if not vals:
        return None, None
    if isinstance(vals, (int, float)):
        v = float(vals)
        return (v if v > 5 else None), (v if v > 5 else None)
    if isinstance(vals, list):
        nums = []
        for v in vals:
            n = parse_chilean_number(str(v))
            if n is not None and n > 5:
                nums.append(float(n))
        if not nums:
            return None, None
        if len(nums) == 1:
            return nums[0], nums[0]
        return min(nums), max(nums)
    n = parse_chilean_number(str(vals))
    return (n, n) if (n and n > 5) else (None, None)


def build_toctoc_url(operation: str, property_type: str, comuna_info: dict[str, str]) -> str:
    op = "arriendo" if operation == "arriendo" else "venta"
    p_type = "casa" if property_type == "casa" else "departamento"
    return f"https://www.toctoc.com/{op}/{p_type}/{comuna_info['region_toctoc']}/{comuna_info['slug']}"


def _parse_next_data_payload(
    raw_next: str,
    comuna_info: dict[str, str],
    operation: str,
    property_type: str,
    condition: str,
    uf_clp: float,
    ctrl: ScrapeController,
) -> list[dict[str, Any]]:
    try:
        data = json.loads(raw_next)
    except json.JSONDecodeError as exc:
        ctrl.log(f"TOCTOC -> Error decodificando JSON: {exc}")
        return []

    page_props = data.get("props", {}).get("pageProps", {})
    raw_results = (
        (page_props.get("propiedades") or {}).get("results")
        or ((page_props.get("initialReduxState") or {}).get("PropertyState") or {}).get("results")
        or []
    )
    if not isinstance(raw_results, list):
        return []

    items: list[dict[str, Any]] = []
    skipped_condition = 0
    inferred_uf_samples: list[float] = []

    for r in raw_results:
        if not isinstance(r, dict):
            continue
        tipo_op = str(r.get("tipoOperacion") or "").strip()
        tipo_op_low = tipo_op.lower()
        url_ficha = str(r.get("urlFicha") or "").strip()

        if operation == "arriendo":
            item_condition = "usado"
        elif "nuevo" in tipo_op_low or r.get("idEstadoPropiedad") == 1 or "/r_" in url_ficha:
            item_condition = "proyecto"
        elif "usado" in tipo_op_low or r.get("idEstadoPropiedad") == 2 or "/b_" in url_ficha or "/o_" in url_ficha:
            item_condition = "usado"
        else:
            item_condition = "desconocido"

        if operation == "venta" and condition in ("usado", "proyecto"):
            if item_condition != condition:
                skipped_condition += 1
                continue

        price_uf = None
        price_clp = None
        currency_original = "UF"
        precios = r.get("precios") or []
        if isinstance(precios, list):
            for idx, pr in enumerate(precios):
                if not isinstance(pr, dict):
                    continue
                prefix = str(pr.get("prefix") or "").strip().upper()
                val = parse_chilean_number(str(pr.get("value") or ""))
                if val is None or val <= 0:
                    continue
                if "UF" in prefix:
                    price_uf = val
                    if idx == 0:
                        currency_original = "UF"
                elif "$" in prefix or "CLP" in prefix:
                    price_clp = val
                    if idx == 0:
                        currency_original = "CLP"

        oferta = r.get("oferta") or {}
        if isinstance(oferta, dict) and r.get("esOferta"):
            for pr in oferta.get("precios") or []:
                if not isinstance(pr, dict):
                    continue
                prefix = str(pr.get("prefix") or "").strip().upper()
                val = parse_chilean_number(str(pr.get("value") or ""))
                if val and val > 0:
                    if "UF" in prefix and (price_uf is None or val < price_uf):
                        price_uf = val
                    elif "$" in prefix and (price_clp is None or val < price_clp):
                        price_clp = val

        if price_uf is None and price_clp is None:
            continue

        if price_uf and price_clp and price_uf >= 500:
            ratio = price_clp / price_uf
            if 25000 <= ratio <= 90000:
                inferred_uf_samples.append(ratio)

        if price_uf is None and price_clp and uf_clp > 0:
            price_uf = round(price_clp / uf_clp, 2)
        if price_clp is None and price_uf and uf_clp > 0:
            price_clp = round(price_uf * uf_clp)

        surf_useful, surf_total = _parse_surface_from_list(r.get("superficie"))
        bedrooms = _parse_int_from_list(r.get("dormitorios"))
        bathrooms = _parse_int_from_list(r.get("bannos"))

        title = str(r.get("titulo") or "Propiedad TOCTOC").strip()
        desc = str(r.get("description") or "")
        parking, storage = _detect_parking_and_storage(f"{title}\n{desc}")

        img_obj = r.get("imagenPrincipal")
        image_url = ""
        if isinstance(img_obj, dict):
            image_url = str(img_obj.get("src") or "")
        elif isinstance(img_obj, str):
            image_url = img_obj

        seller_obj = r.get("imagenInmobiliaria")
        seller = str(seller_obj.get("alt") or "").strip() if isinstance(seller_obj, dict) else ""

        ext_id = str(r.get("hashId") or r.get("idProperty") or url_ficha)
        if not url_ficha:
            continue

        items.append(
            {
                "portal": "toctoc",
                "external_id": ext_id,
                "url": url_ficha,
                "title": title,
                "operation": operation,
                "condition": item_condition,
                "property_type": property_type,
                "comuna": str(r.get("comuna") or comuna_info["name"]),
                "comuna_slug": comuna_info["slug"],
                "neighborhood": "",
                "address": title,
                "price_uf": price_uf,
                "price_clp": price_clp,
                "currency_original": currency_original,
                "surface_total_m2": surf_total,
                "surface_useful_m2": surf_useful,
                "bedrooms": bedrooms,
                "bathrooms": bathrooms,
                "parking": parking,
                "storage": storage,
                "image_url": image_url,
                "seller": seller,
                "description_snippet": re.sub(r"\s+", " ", desc).strip()[:600],
                "latitude": float(r["latitud"]) if r.get("latitud") not in (None, "", 0) else None,
                "longitude": float(r["longitud"]) if r.get("longitud") not in (None, "", 0) else None,
            }
        )

    if len(inferred_uf_samples) >= 3:
        inferred_uf_samples.sort()
        uf_service.set_inferred_uf_value(inferred_uf_samples[len(inferred_uf_samples) // 2])

    ctrl.log(
        f"TOCTOC -> {len(items)} propiedades extraídas en {comuna_info['name']} "
        f"(de {len(raw_results)} totales; {skipped_condition} filtradas por condición)."
    )
    return items


def scrape_toctoc_http(
    comuna: str,
    operation: str = "venta",
    property_type: str = "departamento",
    condition: str = "usado",
    uf_clp: float = 41600.0,
    controller: ScrapeController | None = None,
) -> list[dict[str, Any]] | None:
    """
    Descarga ultrarrápida de TOCTOC vía HTTP (sin Chromium — consume ~25 MB RAM, ideal para la nube 24/7).
    Retorna None si el sitio rechazó el HTTP simple para permitir respaldo con Playwright cuando esté disponible.
    """
    ctrl = controller or ScrapeController()
    ctrl.check_cancelled()
    comuna_info = resolve_comuna(comuna)
    url = build_toctoc_url(operation, property_type, comuna_info)
    ctrl.log(f"TOCTOC (rápido) -> Consultando {operation} {property_type} en {comuna_info['name']}...")

    try:
        with httpx.Client(headers=HTTP_HEADERS, follow_redirects=True, timeout=20.0) as client:
            resp = client.get(url)
    except Exception as exc:
        ctrl.log(f"TOCTOC (rápido) -> Error de red: {exc}")
        return None

    if resp.status_code == 404:
        ctrl.log(f"TOCTOC -> Sin listado para {comuna_info['name']} ({property_type}).")
        return []
    if resp.status_code != 200:
        ctrl.log(f"TOCTOC (rápido) -> HTTP {resp.status_code}, intentando respaldo...")
        return None

    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.S)
    if not m:
        ctrl.log("TOCTOC (rápido) -> No se encontró __NEXT_DATA__ en HTML.")
        return None

    items = _parse_next_data_payload(m.group(1), comuna_info, operation, property_type, condition, uf_clp, ctrl)
    polite_delay(ctrl, 0.7, 1.3)
    return items


def scrape_toctoc(
    page: Page,
    comuna: str,
    operation: str = "venta",
    property_type: str = "departamento",
    condition: str = "usado",
    uf_clp: float = 41600.0,
    controller: ScrapeController | None = None,
) -> list[dict[str, Any]]:
    """Extrae propiedades desde TOCTOC usando Playwright."""
    ctrl = controller or ScrapeController()
    ctrl.check_cancelled()

    comuna_info = resolve_comuna(comuna)
    url = build_toctoc_url(operation, property_type, comuna_info)
    ctrl.log(f"TOCTOC (Playwright) -> Abriendo {operation} ({property_type}) en {comuna_info['name']}...")

    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=30000)
    except Exception as exc:
        ctrl.log(f"TOCTOC -> Error cargando página: {exc}")
        return []

    page.wait_for_timeout(1800)
    ctrl.check_cancelled()

    blocked, reason = is_verification_page(page)
    if blocked:
        ok = ctrl.wait_for_manual_verification("TOCTOC", reason)
        if not ok:
            ctrl.log("TOCTOC -> Tiempo de espera agotado en verificación manual.")
            return []
        try:
            page.wait_for_load_state("domcontentloaded", timeout=15000)
            page.wait_for_timeout(1500)
        except Exception:
            pass

    if resp and resp.status == 404:
        ctrl.log(f"TOCTOC -> No se encontró listado para {url} (404).")
        return []

    raw_next = page.evaluate("() => document.getElementById('__NEXT_DATA__')?.textContent || ''")
    if not raw_next:
        ctrl.log("TOCTOC -> No se encontró __NEXT_DATA__ en la página.")
        return []

    items = _parse_next_data_payload(raw_next, comuna_info, operation, property_type, condition, uf_clp, ctrl)
    polite_delay(ctrl, 1.0, 2.0)
    return items
