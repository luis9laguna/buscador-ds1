"""Exportación de propiedades filtradas a Excel (.xlsx) incluyendo simulación DS1 y dividendo."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill


COLUMNS = [
    ("Puntaje", "opportunity_score"),
    ("Cumple Plan DS1", "finance.meets_plan"),
    ("Alerta Remate", "finance.auction_type"),
    ("Tramo DS1", "finance.subsidy_label"),
    ("Subsidio (UF)", "finance.subsidy_uf"),
    ("Crédito (UF)", "finance.loan_uf"),
    ("Tasa (%)", "finance.interest_rate_pct"),
    ("Dividendo Est. (CLP)", "finance.dividend_clp"),
    ("Renta Líq. 4x (CLP)", "finance.min_income_clp"),
    ("Gastos Op. ~30UF (CLP)", "finance.op_costs_clp"),
    ("Flujo Arr−Div (CLP)", "finance.net_rent_cashflow_clp"),
    ("Portal", "portal"),
    ("Condición", "condition"),
    ("Tipo", "property_type"),
    ("Comuna", "comuna"),
    ("Título", "title"),
    ("Precio UF", "price_uf"),
    ("Precio CLP", "price_clp"),
    ("UF / m²", "uf_per_m2"),
    ("vs Zona (%)", "uf_m2_diff_pct"),
    ("Arriendo Est. CLP", "estimated_rent_clp"),
    ("Rentab. Bruta (%)", "gross_yield_pct"),
    ("m² Útiles", "surface_useful_m2"),
    ("m²/Dorm", "finance.m2_per_bedroom"),
    ("Dorm.", "bedrooms"),
    ("Baños", "bathrooms"),
    ("Estac.", "parking"),
    ("Bodega", "storage"),
    ("Metro Cercano", "finance.metro_station"),
    ("Dist. Metro (m)", "finance.metro_distance_m"),
    ("Min. Caminando", "finance.metro_walk_min"),
    ("Futura L7", "finance.metro_future_l7"),
    ("Pista Edificio", "finance.density_label"),
    ("Favorito", "is_favorite"),
    ("Notas", "notes"),
    ("Google Maps", "finance.google_maps_url"),
    ("Link Aviso", "url"),
]


def _get_nested(obj: dict[str, Any], path: str) -> Any:
    cur: Any = obj
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def export_to_xlsx_bytes(properties: list[dict[str, Any]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Ofertas DS1"

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)

    ws.append([col[0] for col in COLUMNS])
    for col_idx in range(1, len(COLUMNS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for p in properties:
        row = []
        for _, key in COLUMNS:
            val = _get_nested(p, key)
            if key in ("is_favorite", "finance.meets_plan"):
                val = "Sí" if val else "No"
            row.append(val)
        ws.append(row)

    for col_idx in range(1, len(COLUMNS) + 1):
        letter = ws.cell(row=1, column=col_idx).column_letter
        ws.column_dimensions[letter].width = 16
    ws.column_dimensions["M"].width = 36
    ws.column_dimensions["AC"].width = 38
    ws.column_dimensions["AD"].width = 44

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def default_export_filename() -> str:
    return f"ofertas_ds1_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
