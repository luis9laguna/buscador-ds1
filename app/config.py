"""Configuración general, rutas y catálogo de comunas de Chile."""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DATA_DIR", str(BASE_DIR / "data"))).resolve()
DB_PATH = DATA_DIR / "inmobiliaria.db"
SEED_DB_PATH = BASE_DIR / "seed_data" / "inmobiliaria.db"
BROWSER_PROFILE_DIR = DATA_DIR / "browser_profile"
EXPORTS_DIR = DATA_DIR / "exports"
CLOUD_MODE = os.environ.get("CLOUD_MODE", "").strip().lower() in ("1", "true", "yes")

DATA_DIR.mkdir(parents=True, exist_ok=True)
BROWSER_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
EXPORTS_DIR.mkdir(parents=True, exist_ok=True)

# Valor referencial de UF si no hay conexión a mindicador.cl
DEFAULT_UF_CLP = 39500.0

# Catálogo de comunas más buscadas en Chile con sus slugs exactos para ambos portales.
# Formato: slug -> {name, region_pi, region_toctoc, comuna_slug}
COMUNAS: list[dict[str, str]] = [
    # Región Metropolitana
    {"name": "Providencia", "slug": "providencia", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Ñuñoa", "slug": "nunoa", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Las Condes", "slug": "las-condes", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Santiago", "slug": "santiago", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Vitacura", "slug": "vitacura", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Lo Barnechea", "slug": "lo-barnechea", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "La Reina", "slug": "la-reina", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Macul", "slug": "macul", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "San Miguel", "slug": "san-miguel", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "La Florida", "slug": "la-florida", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Peñalolén", "slug": "penalolen", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Estación Central", "slug": "estacion-central", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Independencia", "slug": "independencia", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Recoleta", "slug": "recoleta", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Quinta Normal", "slug": "quinta-normal", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Maipú", "slug": "maipu", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Puente Alto", "slug": "puente-alto", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "San Joaquín", "slug": "san-joaquin", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "La Cisterna", "slug": "la-cisterna", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Huechuraba", "slug": "huechuraba", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Colina", "slug": "colina", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "San Bernardo", "slug": "san-bernardo", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Pudahuel", "slug": "pudahuel", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Quilicura", "slug": "quilicura", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Cerrillos", "slug": "cerrillos", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Conchalí", "slug": "conchali", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Renca", "slug": "renca", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Cerro Navia", "slug": "cerro-navia", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Buin", "slug": "buin", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Lampa", "slug": "lampa", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Padre Hurtado", "slug": "padre-hurtado", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Peñaflor", "slug": "penaflor", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    {"name": "Talagante", "slug": "talagante", "region_pi": "metropolitana", "region_toctoc": "metropolitana"},
    # Valparaíso
    {"name": "Viña del Mar", "slug": "vina-del-mar", "region_pi": "valparaiso", "region_toctoc": "valparaiso"},
    {"name": "Valparaíso", "slug": "valparaiso", "region_pi": "valparaiso", "region_toctoc": "valparaiso"},
    {"name": "Concón", "slug": "concon", "region_pi": "valparaiso", "region_toctoc": "valparaiso"},
    {"name": "Quilpué", "slug": "quilpue", "region_pi": "valparaiso", "region_toctoc": "valparaiso"},
    {"name": "Villa Alemana", "slug": "villa-alemana", "region_pi": "valparaiso", "region_toctoc": "valparaiso"},
    {"name": "San Antonio", "slug": "san-antonio", "region_pi": "valparaiso", "region_toctoc": "valparaiso"},
    {"name": "Quillota", "slug": "quillota", "region_pi": "valparaiso", "region_toctoc": "valparaiso"},
    # Biobío
    {"name": "Concepción", "slug": "concepcion", "region_pi": "biobio", "region_toctoc": "biobio"},
    {"name": "San Pedro de la Paz", "slug": "san-pedro-de-la-paz", "region_pi": "biobio", "region_toctoc": "biobio"},
    {"name": "Talcahuano", "slug": "talcahuano", "region_pi": "biobio", "region_toctoc": "biobio"},
    {"name": "Chiguayante", "slug": "chiguayante", "region_pi": "biobio", "region_toctoc": "biobio"},
    {"name": "Hualpén", "slug": "hualpen", "region_pi": "biobio", "region_toctoc": "biobio"},
    {"name": "Los Ángeles", "slug": "los-angeles", "region_pi": "biobio", "region_toctoc": "biobio"},
    # Otras regiones principales
    {"name": "La Serena", "slug": "la-serena", "region_pi": "coquimbo", "region_toctoc": "coquimbo"},
    {"name": "Coquimbo", "slug": "coquimbo", "region_pi": "coquimbo", "region_toctoc": "coquimbo"},
    {"name": "Antofagasta", "slug": "antofagasta", "region_pi": "antofagasta", "region_toctoc": "antofagasta"},
    {"name": "Rancagua", "slug": "rancagua", "region_pi": "bernardo-ohiggins", "region_toctoc": "libertador-general-bernardo-ohiggins"},
    {"name": "Machalí", "slug": "machali", "region_pi": "bernardo-ohiggins", "region_toctoc": "libertador-general-bernardo-ohiggins"},
    {"name": "Talca", "slug": "talca", "region_pi": "maule", "region_toctoc": "maule"},
    {"name": "Curicó", "slug": "curico", "region_pi": "maule", "region_toctoc": "maule"},
    {"name": "Chillán", "slug": "chillan", "region_pi": "nuble", "region_toctoc": "nuble"},
    {"name": "Temuco", "slug": "temuco", "region_pi": "la-araucania", "region_toctoc": "la-araucania"},
    {"name": "Pucón", "slug": "pucon", "region_pi": "la-araucania", "region_toctoc": "la-araucania"},
    {"name": "Valdivia", "slug": "valdivia", "region_pi": "los-rios", "region_toctoc": "los-rios"},
    {"name": "Puerto Montt", "slug": "puerto-montt", "region_pi": "los-lagos", "region_toctoc": "los-lagos"},
    {"name": "Puerto Varas", "slug": "puerto-varas", "region_pi": "los-lagos", "region_toctoc": "los-lagos"},
    {"name": "Osorno", "slug": "osorno", "region_pi": "los-lagos", "region_toctoc": "los-lagos"},
    {"name": "Iquique", "slug": "iquique", "region_pi": "tarapaca", "region_toctoc": "tarapaca"},
    {"name": "Arica", "slug": "arica", "region_pi": "arica-y-parinacota", "region_toctoc": "arica-y-parinacota"},
    {"name": "Copiapó", "slug": "copiapo", "region_pi": "atacama", "region_toctoc": "atacama"},
    {"name": "Punta Arenas", "slug": "punta-arenas", "region_pi": "magallanes", "region_toctoc": "magallanes-y-de-la-antartica-chilena"},
]

COMUNAS_BY_SLUG: dict[str, dict[str, str]] = {c["slug"]: c for c in COMUNAS}


def slugify(text: str) -> str:
    """Convierte texto con tildes/eñes en slug ASCII limpio."""
    if not text:
        return ""
    norm = unicodedata.normalize("NFKD", text.strip().lower())
    ascii_str = "".join(ch for ch in norm if not unicodedata.combining(ch))
    ascii_str = re.sub(r"[^a-z0-9]+", "-", ascii_str).strip("-")
    return ascii_str


def resolve_comuna(comuna_input: str) -> dict[str, str]:
    """Resuelve el nombre o slug de una comuna a sus slugs de portal."""
    slug = slugify(comuna_input)
    if slug in COMUNAS_BY_SLUG:
        return COMUNAS_BY_SLUG[slug]
    # Búsqueda parcial por nombre normalizado
    for c in COMUNAS:
        if slugify(c["name"]) == slug:
            return c
    # Fallback genérico asumiendo Región Metropolitana si no está en el catálogo
    return {
        "name": comuna_input.strip().title(),
        "slug": slug,
        "region_pi": "metropolitana",
        "region_toctoc": "metropolitana",
    }
