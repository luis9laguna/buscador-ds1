"""Cálculo exacto de cercanía al Metro de Santiago (Líneas 1–6 operativas + 19 estaciones Próxima Línea 7)."""

from __future__ import annotations

import math
import re
from typing import Any

# Estaciones operativas del Metro de Santiago (nombre, línea, lat, lng)
METRO_STATIONS: list[tuple[str, str, float, float]] = [
    # Línea 1
    ("San Pablo", "L1/L5", -33.4451, -70.7231),
    ("Neptuno", "L1", -33.4516, -70.7229),
    ("Pajaritos", "L1", -33.4573, -70.7160),
    ("Las Rejas", "L1", -33.4571, -70.7061),
    ("Ecuador", "L1", -33.4561, -70.6996),
    ("San Alberto Hurtado", "L1", -33.4543, -70.6924),
    ("Universidad de Santiago", "L1", -33.4522, -70.6860),
    ("Estación Central", "L1", -33.4508, -70.6791),
    ("ULA", "L1", -33.4494, -70.6733),
    ("República", "L1", -33.4478, -70.6677),
    ("Los Héroes", "L1/L2", -33.4463, -70.6606),
    ("La Moneda", "L1", -33.4439, -70.6540),
    ("Universidad de Chile", "L1/L3", -33.4426, -70.6503),
    ("Santa Lucía", "L1", -33.4426, -70.6455),
    ("Universidad Católica", "L1", -33.4404, -70.6406),
    ("Baquedano", "L1/L5", -33.4373, -70.6344),
    ("Salvador", "L1", -33.4335, -70.6263),
    ("Manuel Montt", "L1", -33.4290, -70.6194),
    ("Pedro de Valdivia", "L1", -33.4254, -70.6143),
    ("Los Leones", "L1/L6", -33.4220, -70.6095),
    ("Tobalaba", "L1/L4", -33.4184, -70.6019),
    ("El Golf", "L1", -33.4161, -70.5944),
    ("Alcántara", "L1", -33.4146, -70.5877),
    ("Escuela Militar", "L1", -33.4140, -70.5818),
    ("Manquehue", "L1", -33.4083, -70.5677),
    ("Hernando de Magallanes", "L1", -33.4068, -70.5579),
    ("Los Dominicos", "L1", -33.4079, -70.5453),
    # Línea 2
    ("Vespucio Norte", "L2", -33.3806, -70.6448),
    ("Zapadores", "L2", -33.3908, -70.6444),
    ("Dorsal", "L2", -33.3982, -70.6441),
    ("Einstein", "L2", -33.4055, -70.6440),
    ("Cementerios", "L2", -33.4142, -70.6438),
    ("Cerro Blanco", "L2", -33.4216, -70.6446),
    ("Patronato", "L2", -33.4293, -70.6471),
    ("Puente Cal y Canto", "L2/L3", -33.4330, -70.6519),
    ("Santa Ana", "L2/L5", -33.4383, -70.6602),
    ("Toesca", "L2", -33.4547, -70.6615),
    ("Parque O'Higgins", "L2", -33.4614, -70.6562),
    ("Rondizzoni", "L2", -33.4696, -70.6568),
    ("Franklin", "L2/L6", -33.4765, -70.6494),
    ("El Llano", "L2", -33.4852, -70.6496),
    ("San Miguel", "L2", -33.4926, -70.6512),
    ("Lo Vial", "L2", -33.5015, -70.6534),
    ("Departamental", "L2", -33.5082, -70.6548),
    ("Ciudad del Niño", "L2", -33.5162, -70.6566),
    ("Lo Ovalle", "L2", -33.5240, -70.6584),
    ("El Parrón", "L2", -33.5320, -70.6601),
    ("La Cisterna", "L2/L4A", -33.5378, -70.6614),
    ("El Bosque", "L2", -33.5515, -70.6656),
    ("Observatorio", "L2", -33.5625, -70.6693),
    ("Copa Lo Martínez", "L2", -33.5739, -70.6728),
    ("Hospital El Pino", "L2", -33.5836, -70.6758),
    # Línea 3
    ("Plaza Quilicura", "L3", -33.3657, -70.7290),
    ("Lo Cruzat", "L3", -33.3665, -70.7165),
    ("Ferrocarril", "L3", -33.3663, -70.7038),
    ("Los Libertadores", "L3", -33.3654, -70.6920),
    ("Cardenal Caro", "L3", -33.3733, -70.6863),
    ("Vivaceta", "L3", -33.3855, -70.6799),
    ("Conchalí", "L3", -33.3979, -70.6696),
    ("Plaza Chacabuco", "L3", -33.4095, -70.6596),
    ("Hospitales", "L3", -33.4202, -70.6544),
    ("Plaza de Armas", "L3/L5", -33.4375, -70.6504),
    ("Parque Almagro", "L3", -33.4508, -70.6507),
    ("Matta", "L3", -33.4586, -70.6418),
    ("Irarrázaval", "L3/L5", -33.4543, -70.6290),
    ("Monseñor Eyzaguirre", "L3", -33.4535, -70.6164),
    ("Ñuñoa", "L3/L6", -33.4538, -70.6054),
    ("Chile España", "L3", -33.4542, -70.5964),
    ("Villa Frei", "L3", -33.4549, -70.5836),
    ("Plaza Egaña", "L3/L4", -33.4533, -70.5712),
    ("Fernando Castillo Velasco", "L3", -33.4532, -70.5561),
    # Línea 4
    ("Cristóbal Colón", "L4", -33.4265, -70.5912),
    ("Francisco Bilbao", "L4", -33.4317, -70.5851),
    ("Príncipe de Gales", "L4", -33.4393, -70.5784),
    ("Simón Bolívar", "L4", -33.4455, -70.5742),
    ("Los Orientales", "L4", -33.4622, -70.5728),
    ("Grecia", "L4", -33.4706, -70.5743),
    ("Los Presidentes", "L4", -33.4793, -70.5762),
    ("Quilín", "L4", -33.4892, -70.5778),
    ("Las Torres", "L4", -33.4981, -70.5825),
    ("Macul", "L4", -33.5089, -70.5897),
    ("Vicuña Mackenna", "L4/L4A", -33.5205, -70.5965),
    ("Vicente Valdés", "L4/L5", -33.5263, -70.5969),
    ("Rojas Magallanes", "L4", -33.5356, -70.5923),
    ("Trinidad", "L4", -33.5453, -70.5880),
    ("San José de la Estrella", "L4", -33.5535, -70.5844),
    ("Los Quillayes", "L4", -33.5618, -70.5826),
    ("Elisa Correa", "L4", -33.5701, -70.5818),
    ("Hospital Sótero del Río", "L4", -33.5778, -70.5815),
    ("Protectora de la Infancia", "L4", -33.5888, -70.5807),
    ("Las Mercedes", "L4", -33.6003, -70.5778),
    ("Plaza de Puente Alto", "L4", -33.6095, -70.5758),
    # Línea 4A
    ("Santa Julia", "L4A", -33.5316, -70.6054),
    ("La Granja", "L4A", -33.5364, -70.6197),
    ("Santa Rosa", "L4A", -33.5393, -70.6352),
    ("San Ramón", "L4A", -33.5408, -70.6486),
    # Línea 5
    ("Plaza de Maipú", "L5", -33.5105, -70.7575),
    ("Santiago Bueras", "L5", -33.5015, -70.7571),
    ("Del Sol", "L5", -33.4910, -70.7544),
    ("Monte Tabor", "L5", -33.4820, -70.7445),
    ("Las Parcelas", "L5", -33.4750, -70.7376),
    ("Laguna Sur", "L5", -33.4650, -70.7367),
    ("Barrancas", "L5", -33.4557, -70.7366),
    ("Pudahuel", "L5", -33.4447, -70.7368),
    ("Lo Prado", "L5", -33.4430, -70.7145),
    ("Blanqueado", "L5", -33.4414, -70.7068),
    ("Gruta de Lourdes", "L5", -33.4383, -70.6915),
    ("Quinta Normal", "L5", -33.4408, -70.6808),
    ("Cumming", "L5", -33.4393, -70.6687),
    ("Bellas Artes", "L5", -33.4375, -70.6442),
    ("Parque Bustamante", "L5", -33.4426, -70.6317),
    ("Santa Isabel", "L5", -33.4472, -70.6307),
    ("Ñuble", "L5/L6", -33.4673, -70.6295),
    ("Rodrigo de Araya", "L5", -33.4777, -70.6288),
    ("Carlos Valdovinos", "L5", -33.4864, -70.6251),
    ("Camino Agrícola", "L5", -33.4926, -70.6194),
    ("San Joaquín", "L5", -33.4981, -70.6156),
    ("Pedrero", "L5", -33.5078, -70.6119),
    ("Mirador", "L5", -33.5137, -70.6061),
    ("Bellavista de La Florida", "L5", -33.5206, -70.5987),
    # Línea 6
    ("Cerrillos", "L6", -33.4832, -70.6956),
    ("Lo Valledor", "L6", -33.4778, -70.6801),
    ("Presidente Pedro Aguirre Cerda", "L6", -33.4785, -70.6665),
    ("Bío Bío", "L6", -33.4762, -70.6416),
    ("Estadio Nacional", "L6", -33.4640, -70.6104),
    ("Inés de Suárez", "L6", -33.4437, -70.6075),
]

# Las 19 estaciones completas de la Próxima Línea 7 (Renca -> Vitacura)
FUTURE_L7_STATIONS: list[tuple[str, str, float, float]] = [
    # Renca
    ("Brasil (L7)", "L7", -33.4009, -70.7535),
    ("José Miguel Infante (L7)", "L7", -33.4058, -70.7365),
    # Cerro Navia
    ("Salvador Gutiérrez (L7)", "L7", -33.4136, -70.7285),
    ("Huelén (L7)", "L7", -33.4215, -70.7222),
    ("Neptuno Norte (L7)", "L7", -33.4235, -70.7130),
    # Quinta Normal
    ("Radal (L7)", "L7", -33.4256, -70.7010),
    ("Walker Martínez (L7)", "L7", -33.4275, -70.6902),
    ("Matucana (L7)", "L7", -33.4297, -70.6798),
    # Santiago
    ("Cumming / Balmaceda (L7)", "L7", -33.4317, -70.6669),
    ("Puente Cal y Canto (L7)", "L7", -33.4330, -70.6519),
    ("Baquedano (L7)", "L7", -33.4373, -70.6344),
    # Providencia
    ("Pedro de Valdivia (L7)", "L7", -33.4254, -70.6143),
    # Las Condes / Vitacura
    ("Isidora Goyenechea (L7)", "L7", -33.4160, -70.6005),
    ("Vitacura / Vespucio (L7)", "L7", -33.4060, -70.5920),
    ("Las Catalpas (L7)", "L7", -33.4015, -70.5805),
    ("Parque Araucano (L7)", "L7", -33.4015, -70.5740),
    ("Gerónimo de Alderete (L7)", "L7", -33.3925, -70.5625),
    ("Padre Hurtado (L7)", "L7", -33.3855, -70.5515),
    ("Estoril (L7)", "L7", -33.3818, -70.5390),
]


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _classify_dist(walk_m: int) -> str:
    if walk_m <= 800:
        return "muy_cerca"
    if walk_m <= 1200:
        return "cerca"
    return "lejos"


def _fmt_dist(walk_m: int) -> str:
    return f"{walk_m} m" if walk_m < 1000 else f"{walk_m / 1000:.1f} km"


def evaluate_metro_proximity(
    lat: float | None,
    lng: float | None,
    text_hint: str = "",
    l7_max_m: int = 800,
) -> dict[str, Any]:
    """
    Calcula distancia peatonal estimada a:
    - Estación de Metro operativa más cercana (L1–L6)
    - Estación de Próxima Línea 7 más cercana (las 19 estaciones)
    - Mejor cercanía combinada (L1–L6 o Próxima L7)
    """
    if lat is not None and lng is not None and (-33.85 <= float(lat) <= -33.15) and (-71.0 <= float(lng) <= -70.35):
        lat_f, lng_f = float(lat), float(lng)

        best = None
        best_d = 1e9
        for name, line, slat, slng in METRO_STATIONS:
            d = haversine_m(lat_f, lng_f, slat, slng)
            if d < best_d:
                best_d = d
                best = (name, line)

        walk_m = int(round(best_d * 1.22))
        walk_min = max(1, int(round(walk_m / 80.0)))
        actual_cat = _classify_dist(walk_m)

        # Próxima Línea 7
        best_l7 = None
        best_l7_d = 1e9
        for name, line, slat, slng in FUTURE_L7_STATIONS:
            d = haversine_m(lat_f, lng_f, slat, slng)
            if d < best_l7_d:
                best_l7_d = d
                best_l7 = name

        l7_walk_m = int(round(best_l7_d * 1.22)) if best_l7 else None
        l7_walk_min = max(1, int(round(l7_walk_m / 80.0))) if l7_walk_m is not None else None
        l7_near = l7_walk_m is not None and l7_walk_m <= l7_max_m
        l7_cat = "muy_cerca" if l7_near else "lejos"

        # Distancia efectiva considerando L1-L6 + Próxima L7 (solo si L7 está dentro de l7_max_m)
        eff_walk_m = min(walk_m, l7_walk_m) if (l7_near and l7_walk_m is not None) else walk_m
        eff_cat = _classify_dist(eff_walk_m)

        future_l7_label = (
            f"Próxima {best_l7} · {_fmt_dist(l7_walk_m)} ({l7_walk_min} min)"
            if (best_l7 and l7_near and l7_walk_m is not None)
            else None
        )

        station_name, station_line = best if best else ("", "")
        return {
            "metro_station": station_name,
            "metro_line": station_line,
            "metro_distance_m": walk_m,
            "metro_walk_min": walk_min,
            "metro_actual_category": actual_cat,
            "metro_category": eff_cat,
            "metro_effective_distance_m": eff_walk_m,
            "metro_source": "gps",
            "metro_label": f"{_fmt_dist(walk_m)} ({walk_min} min) · Metro {station_name} ({station_line})",
            "l7_station": best_l7 if l7_near else None,
            "l7_distance_m": l7_walk_m,
            "l7_walk_min": l7_walk_min,
            "l7_category": l7_cat,
            "metro_future_l7": future_l7_label,
        }

    # Respaldo por texto si no hay GPS
    low = (text_hint or "").lower()
    mentions_l7 = bool(re.search(r"\b(l[ií]nea\s*7|futura\s+l[ií]nea\s*7|futura\s+estaci[oó]n)\b", low))
    if mentions_l7 or re.search(
        r"\b(a\s+pasos\s+d?e?l?\s+metro|cercano\s+a\s+metro|cerca\s+d?e?l?\s+metro|cuadras?\s+d?e?l?\s+metro|metro\s+[a-z])\b",
        low,
    ):
        return {
            "metro_station": "Mencionado en aviso",
            "metro_line": "L7" if mentions_l7 else "",
            "metro_distance_m": 900,
            "metro_walk_min": 11,
            "metro_actual_category": "cerca" if not mentions_l7 else "sin_dato",
            "metro_category": "cerca",
            "metro_effective_distance_m": 900,
            "metro_source": "texto",
            "metro_label": "Menciona cercanía a Metro (sin GPS — ver Maps)",
            "l7_station": "Mencionada en aviso" if mentions_l7 else None,
            "l7_distance_m": 900 if mentions_l7 else None,
            "l7_walk_min": 11 if mentions_l7 else None,
            "l7_category": "cerca" if mentions_l7 else "sin_dato",
            "metro_future_l7": "Menciona Próxima Línea 7 en aviso" if mentions_l7 else None,
        }

    return {
        "metro_station": None,
        "metro_line": None,
        "metro_distance_m": None,
        "metro_walk_min": None,
        "metro_actual_category": "sin_dato",
        "metro_category": "sin_dato",
        "metro_effective_distance_m": None,
        "metro_source": "none",
        "metro_label": None,
        "l7_station": None,
        "l7_distance_m": None,
        "l7_walk_min": None,
        "l7_category": "sin_dato",
        "metro_future_l7": None,
    }
