"""Capa de base de datos SQLite local: propiedades, historial de precios, arriendos y perfiles."""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import statistics
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import DB_PATH, SEED_DB_PATH


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    # Si estamos en la nube con un volumen vacío y existe base semilla, copiarla al primer arranque
    if not DB_PATH.exists() and SEED_DB_PATH.exists():
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SEED_DB_PATH, DB_PATH)

    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS properties (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                portal TEXT NOT NULL,
                external_id TEXT NOT NULL,
                url TEXT NOT NULL,
                title TEXT NOT NULL,
                operation TEXT NOT NULL,
                condition TEXT NOT NULL DEFAULT 'desconocido',
                property_type TEXT NOT NULL DEFAULT 'departamento',
                comuna TEXT NOT NULL DEFAULT '',
                comuna_slug TEXT NOT NULL DEFAULT '',
                neighborhood TEXT DEFAULT '',
                address TEXT DEFAULT '',
                price_uf REAL,
                price_clp REAL,
                currency_original TEXT DEFAULT 'UF',
                surface_total_m2 REAL,
                surface_useful_m2 REAL,
                uf_per_m2 REAL,
                clp_per_m2 REAL,
                bedrooms INTEGER,
                bathrooms INTEGER,
                parking INTEGER,
                storage INTEGER,
                image_url TEXT DEFAULT '',
                seller TEXT DEFAULT '',
                description_snippet TEXT DEFAULT '',
                latitude REAL,
                longitude REAL,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                last_price_change_at TEXT,
                initial_price_uf REAL,
                initial_price_clp REAL,
                is_favorite INTEGER NOT NULL DEFAULT 0,
                is_hidden INTEGER NOT NULL DEFAULT 0,
                notes TEXT NOT NULL DEFAULT '',
                user_meta_json TEXT NOT NULL DEFAULT '{}',
                UNIQUE(portal, external_id)
            );

            CREATE INDEX IF NOT EXISTS idx_props_op_comuna
                ON properties(operation, comuna_slug, property_type);
            CREATE INDEX IF NOT EXISTS idx_props_fav
                ON properties(is_favorite, is_hidden);

            CREATE TABLE IF NOT EXISTS price_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                property_id INTEGER NOT NULL REFERENCES properties(id) ON DELETE CASCADE,
                price_uf REAL,
                price_clp REAL,
                recorded_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_history_prop
                ON price_history(property_id, recorded_at);

            CREATE TABLE IF NOT EXISTS rent_benchmarks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                comuna_slug TEXT NOT NULL,
                comuna_name TEXT NOT NULL,
                property_type TEXT NOT NULL,
                bedrooms INTEGER NOT NULL DEFAULT -1,
                median_rent_clp REAL,
                avg_rent_clp REAL,
                median_rent_uf REAL,
                median_clp_per_m2 REAL,
                sample_count INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                UNIQUE(comuna_slug, property_type, bedrooms)
            );

            CREATE TABLE IF NOT EXISTS search_profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                params_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                last_run_at TEXT
            );

            CREATE TABLE IF NOT EXISTS search_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                status TEXT NOT NULL,
                params_json TEXT NOT NULL,
                new_count INTEGER NOT NULL DEFAULT 0,
                updated_count INTEGER NOT NULL DEFAULT 0,
                price_drops_count INTEGER NOT NULL DEFAULT 0,
                total_scraped INTEGER NOT NULL DEFAULT 0,
                summary TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS app_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        # Migración segura para bases ya existentes
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(properties)").fetchall()}
        if "description_snippet" not in cols:
            conn.execute("ALTER TABLE properties ADD COLUMN description_snippet TEXT DEFAULT ''")
        if "latitude" not in cols:
            conn.execute("ALTER TABLE properties ADD COLUMN latitude REAL")
        if "longitude" not in cols:
            conn.execute("ALTER TABLE properties ADD COLUMN longitude REAL")
        if "user_meta_json" not in cols:
            conn.execute("ALTER TABLE properties ADD COLUMN user_meta_json TEXT NOT NULL DEFAULT '{}'")

        # Crear perfil predeterminado del plan DS1 si todavía no hay perfiles guardados
        prof_count = conn.execute("SELECT COUNT(*) FROM search_profiles").fetchone()[0]
        if prof_count == 0:
            default_profile = {
                "comunas": ["conchali", "quinta-normal", "recoleta", "la-florida", "santiago"],
                "operation": "venta",
                "condition": "todas",
                "property_types": ["departamento", "casa"],
                "portals": ["toctoc", "portalinmobiliario"],
                "include_rent_comparison": True,
                "max_pages_pi": 2,
                "headless": False,
            }
            conn.execute(
                "INSERT OR IGNORE INTO search_profiles(name, params_json, created_at) VALUES (?, ?, ?)",
                (
                    "Mi Plan DS1 (Conchalí, Quinta Normal, Recoleta, La Florida, Santiago)",
                    json.dumps(default_profile, ensure_ascii=False),
                    _now_iso(),
                ),
            )


def get_meta(key: str) -> dict[str, str] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT key, value, updated_at FROM app_meta WHERE key = ?", (key,)).fetchone()
        return dict(row) if row else None


def set_meta(key: str, value: str, updated_at: str | None = None) -> None:
    ts = updated_at or _now_iso()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO app_meta(key, value, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (key, value, ts),
        )


def upsert_property(item: dict[str, Any], uf_clp: float) -> str:
    """
    Inserta o actualiza una propiedad y registra cambios de precio en price_history.
    Retorna: 'new' | 'price_drop' | 'price_up' | 'updated'
    """
    now = _now_iso()

    price_uf = item.get("price_uf")
    price_clp = item.get("price_clp")
    if price_uf is not None and price_clp is None and uf_clp > 0:
        price_clp = round(float(price_uf) * uf_clp)
    elif price_clp is not None and price_uf is None and uf_clp > 0:
        price_uf = round(float(price_clp) / uf_clp, 2)

    surface_useful = item.get("surface_useful_m2")
    surface_total = item.get("surface_total_m2")
    ref_surface = surface_useful or surface_total
    uf_per_m2 = None
    clp_per_m2 = None
    if ref_surface and ref_surface > 5:
        if price_uf and price_uf > 0:
            uf_per_m2 = round(float(price_uf) / float(ref_surface), 2)
        if price_clp and price_clp > 0:
            clp_per_m2 = round(float(price_clp) / float(ref_surface), 0)

    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM properties WHERE portal = ? AND external_id = ?",
            (item["portal"], item["external_id"]),
        ).fetchone()

        if existing is None:
            cur = conn.execute(
                """
                INSERT INTO properties (
                    portal, external_id, url, title, operation, condition, property_type,
                    comuna, comuna_slug, neighborhood, address,
                    price_uf, price_clp, currency_original,
                    surface_total_m2, surface_useful_m2, uf_per_m2, clp_per_m2,
                    bedrooms, bathrooms, parking, storage,
                    image_url, seller, description_snippet, latitude, longitude,
                    first_seen_at, last_seen_at, last_price_change_at,
                    initial_price_uf, initial_price_clp
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?
                )
                """,
                (
                    item["portal"],
                    item["external_id"],
                    item["url"],
                    item.get("title") or "Sin título",
                    item.get("operation") or "venta",
                    item.get("condition") or "desconocido",
                    item.get("property_type") or "departamento",
                    item.get("comuna") or "",
                    item.get("comuna_slug") or "",
                    item.get("neighborhood") or "",
                    item.get("address") or "",
                    price_uf,
                    price_clp,
                    item.get("currency_original") or "UF",
                    surface_total,
                    surface_useful,
                    uf_per_m2,
                    clp_per_m2,
                    item.get("bedrooms"),
                    item.get("bathrooms"),
                    item.get("parking"),
                    item.get("storage"),
                    item.get("image_url") or "",
                    item.get("seller") or "",
                    (item.get("description_snippet") or "")[:600],
                    item.get("latitude"),
                    item.get("longitude"),
                    now,
                    now,
                    None,
                    price_uf,
                    price_clp,
                ),
            )
            prop_id = cur.lastrowid
            if price_uf is not None or price_clp is not None:
                conn.execute(
                    "INSERT INTO price_history(property_id, price_uf, price_clp, recorded_at) VALUES (?, ?, ?, ?)",
                    (prop_id, price_uf, price_clp, now),
                )
            return "new"

        prop_id = existing["id"]
        old_uf = existing["price_uf"]
        old_clp = existing["price_clp"]
        price_changed = False
        result_status = "updated"

        # Detectar cambio real de precio (> 0.5% para evitar ruido por fluctuación diaria de UF)
        if existing["currency_original"] == "CLP" or item.get("currency_original") == "CLP":
            if old_clp and price_clp and abs(price_clp - old_clp) / max(old_clp, 1) > 0.005:
                price_changed = True
                result_status = "price_drop" if price_clp < old_clp else "price_up"
        else:
            if old_uf and price_uf and abs(price_uf - old_uf) / max(old_uf, 0.01) > 0.005:
                price_changed = True
                result_status = "price_drop" if price_uf < old_uf else "price_up"

        # Preservar datos previos si el nuevo scrape trajo vacíos
        new_condition = item.get("condition")
        if not new_condition or new_condition == "desconocido":
            new_condition = existing["condition"]

        conn.execute(
            """
            UPDATE properties SET
                url = ?,
                title = COALESCE(NULLIF(?, ''), title),
                condition = ?,
                property_type = COALESCE(NULLIF(?, ''), property_type),
                comuna = COALESCE(NULLIF(?, ''), comuna),
                comuna_slug = COALESCE(NULLIF(?, ''), comuna_slug),
                neighborhood = COALESCE(NULLIF(?, ''), neighborhood),
                address = COALESCE(NULLIF(?, ''), address),
                price_uf = COALESCE(?, price_uf),
                price_clp = COALESCE(?, price_clp),
                currency_original = COALESCE(NULLIF(?, ''), currency_original),
                surface_total_m2 = COALESCE(?, surface_total_m2),
                surface_useful_m2 = COALESCE(?, surface_useful_m2),
                uf_per_m2 = COALESCE(?, uf_per_m2),
                clp_per_m2 = COALESCE(?, clp_per_m2),
                bedrooms = COALESCE(?, bedrooms),
                bathrooms = COALESCE(?, bathrooms),
                parking = COALESCE(?, parking),
                storage = COALESCE(?, storage),
                image_url = COALESCE(NULLIF(?, ''), image_url),
                seller = COALESCE(NULLIF(?, ''), seller),
                description_snippet = COALESCE(NULLIF(?, ''), description_snippet),
                latitude = COALESCE(?, latitude),
                longitude = COALESCE(?, longitude),
                last_seen_at = ?,
                last_price_change_at = CASE WHEN ? THEN ? ELSE last_price_change_at END
            WHERE id = ?
            """,
            (
                item["url"],
                item.get("title") or "",
                new_condition,
                item.get("property_type") or "",
                item.get("comuna") or "",
                item.get("comuna_slug") or "",
                item.get("neighborhood") or "",
                item.get("address") or "",
                price_uf,
                price_clp,
                item.get("currency_original") or "",
                surface_total,
                surface_useful,
                uf_per_m2,
                clp_per_m2,
                item.get("bedrooms"),
                item.get("bathrooms"),
                item.get("parking"),
                item.get("storage"),
                item.get("image_url") or "",
                item.get("seller") or "",
                (item.get("description_snippet") or "")[:600],
                item.get("latitude"),
                item.get("longitude"),
                now,
                1 if price_changed else 0,
                now,
                prop_id,
            ),
        )

        if price_changed:
            conn.execute(
                "INSERT INTO price_history(property_id, price_uf, price_clp, recorded_at) VALUES (?, ?, ?, ?)",
                (prop_id, price_uf, price_clp, now),
            )

        return result_status


_PROMO_OR_ROOM_RE = re.compile(
    r"(\[promo\]|primer\s+mes\s+.*(dscto|descuento|50%|rebaja)|precio\s+v[aá]lido\s+el\s+primer\s+mes|"
    r"1[°º]?\s*mes\s+.*(50%|dscto|descuento)|promoci[oó]n\s+.*(1[°º]?\s*arr|primer\s+mes|50%)|"
    r"arriendo\s+(de\s+)?(pieza|habitaci[oó]n)|\bpieza\s+en\b|"
    r"local\s+comercial|habitacional\s+o\s+comercial|destino\s+comercial|uso\s+comercial|oficina\s+o\s+casa)",
    re.IGNORECASE,
)


def _normalize_rent_dedup_key(title: str, price_clp: float) -> tuple[str, int]:
    """Normaliza título quitando códigos de unidad '[4130.5]' para evitar que un mismo edificio spammee la mediana."""
    base = re.sub(r"\[[^\]]+\]", "", (title or "").lower())
    base = re.sub(r"\bpiso\s*\d+\b", "", base)
    base = re.sub(r"\s+", " ", base).strip()[:50]
    return (base, int(round(price_clp / 5000.0) * 5000))


def rebuild_rent_benchmarks(comuna_slug: str | None = None, uf_clp: float = 41600.0) -> int:
    """
    Recalcula benchmarks de arriendo reales desde las propiedades de operación='arriendo' guardadas en SQLite.
    Excluye precios gancho [PROMO]/primer mes 50%, arriendos de piezas, outliers extremos y avisos duplicados
    del mismo edificio multifamily para que la mediana refleje arriendos reales de mercado.
    """
    now = _now_iso()
    with get_conn() as conn:
        if comuna_slug:
            rows = conn.execute(
                """
                SELECT comuna, comuna_slug, property_type, bedrooms, price_clp, price_uf, clp_per_m2, title, description_snippet
                FROM properties
                WHERE operation = 'arriendo' AND is_hidden = 0 AND price_clp IS NOT NULL
                  AND price_clp BETWEEN 260000 AND 4500000
                  AND comuna_slug = ?
                """,
                (comuna_slug,),
            ).fetchall()
            conn.execute("DELETE FROM rent_benchmarks WHERE comuna_slug = ?", (comuna_slug,))
        else:
            rows = conn.execute(
                """
                SELECT comuna, comuna_slug, property_type, bedrooms, price_clp, price_uf, clp_per_m2, title, description_snippet
                FROM properties
                WHERE operation = 'arriendo' AND is_hidden = 0 AND price_clp IS NOT NULL
                  AND price_clp BETWEEN 260000 AND 4500000
                """
            ).fetchall()
            conn.execute("DELETE FROM rent_benchmarks")

        # Filtrar promos engañosas, piezas y deduplicar edificios repetidos
        groups: dict[tuple[str, str, int], list[sqlite3.Row]] = {}
        seen_per_group: dict[tuple[str, str, int], set[tuple[str, int]]] = {}
        comuna_names: dict[str, str] = {}

        for r in rows:
            c_slug = r["comuna_slug"]
            if not c_slug:
                continue
            text_check = f"{r['title'] or ''} {r['description_snippet'] or ''}"
            if _PROMO_OR_ROOM_RE.search(text_check):
                continue

            p_type = r["property_type"] or "departamento"
            beds = r["bedrooms"]
            price = float(r["price_clp"])

            # Piso realista según dormitorios para evitar piezas o precios gancho sin etiquetar
            if beds is not None:
                b_int = int(beds)
                if b_int >= 3 and price < 340000:
                    continue
                if b_int == 2 and price < 300000:
                    continue
                if p_type == "casa" and b_int >= 2 and price < 400000:
                    continue

            comuna_names[c_slug] = r["comuna"] or c_slug.title()
            dedup_k = _normalize_rent_dedup_key(r["title"] or "", price)

            target_keys = [(c_slug, p_type, -1)]
            if beds is not None and 0 <= int(beds) <= 10:
                target_keys.append((c_slug, p_type, int(beds)))

            for gkey in target_keys:
                seen = seen_per_group.setdefault(gkey, set())
                if dedup_k in seen:
                    continue
                seen.add(dedup_k)
                groups.setdefault(gkey, []).append(r)

        # Calcular estadísticas limpias por grupo
        computed: dict[tuple[str, str, int], dict[str, Any]] = {}
        for (c_slug, p_type, beds), items in groups.items():
            clps = [float(i["price_clp"]) for i in items if i["price_clp"]]
            if not clps:
                continue
            clps_sorted = sorted(clps)
            if len(clps_sorted) >= 6:
                cut = max(1, len(clps_sorted) // 10)
                clps_clean = clps_sorted[cut:-cut] or clps_sorted
            else:
                clps_clean = clps_sorted

            median_clp = round(statistics.median(clps_clean))
            avg_clp = round(statistics.mean(clps_clean))
            m2_vals = [float(i["clp_per_m2"]) for i in items if i["clp_per_m2"] and 4500 <= i["clp_per_m2"] <= 25000]
            median_m2 = round(statistics.median(m2_vals)) if m2_vals else None
            computed[(c_slug, p_type, beds)] = {
                "comuna_name": comuna_names.get(c_slug, c_slug.title()),
                "median_clp": median_clp,
                "avg_clp": avg_clp,
                "median_m2": median_m2,
                "sample_count": len(items),
            }

        # Consistencia económica: evitar que 2D con muestra chica (<5) quede sobre 3D en la misma comuna
        for (c_slug, p_type, beds), st in list(computed.items()):
            if beds == 2 and st["sample_count"] < 5:
                d3 = computed.get((c_slug, p_type, 3))
                if d3 and d3["sample_count"] >= 5 and st["median_clp"] > d3["median_clp"]:
                    st["median_clp"] = round(d3["median_clp"] * 0.88)
                    st["avg_clp"] = st["median_clp"]

        count = 0
        for (c_slug, p_type, beds), st in computed.items():
            median_clp = st["median_clp"]
            avg_clp = st["avg_clp"]
            median_uf = round(median_clp / uf_clp, 2) if uf_clp > 0 else None
            median_m2 = st["median_m2"]

            conn.execute(
                """
                INSERT INTO rent_benchmarks (
                    comuna_slug, comuna_name, property_type, bedrooms,
                    median_rent_clp, avg_rent_clp, median_rent_uf, median_clp_per_m2,
                    sample_count, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(comuna_slug, property_type, bedrooms) DO UPDATE SET
                    comuna_name = excluded.comuna_name,
                    median_rent_clp = excluded.median_rent_clp,
                    avg_rent_clp = excluded.avg_rent_clp,
                    median_rent_uf = excluded.median_rent_uf,
                    median_clp_per_m2 = excluded.median_clp_per_m2,
                    sample_count = excluded.sample_count,
                    updated_at = excluded.updated_at
                """,
                (
                    c_slug,
                    st["comuna_name"],
                    p_type,
                    beds,
                    median_clp,
                    avg_clp,
                    median_uf,
                    median_m2,
                    st["sample_count"],
                    now,
                ),
            )
            count += 1
        return count


def get_rent_benchmarks() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM rent_benchmarks ORDER BY comuna_name, property_type, bedrooms"
        ).fetchall()
        return [dict(r) for r in rows]


def list_properties(filters: dict[str, Any]) -> list[dict[str, Any]]:
    clauses = ["is_hidden = 0"]
    params: list[Any] = []

    if filters.get("operation") and filters["operation"] != "todas":
        clauses.append("operation = ?")
        params.append(filters["operation"])

    if filters.get("condition") and filters["condition"] != "todas":
        clauses.append("condition = ?")
        params.append(filters["condition"])

    if filters.get("property_type") and filters["property_type"] != "todos":
        clauses.append("property_type = ?")
        params.append(filters["property_type"])

    if filters.get("portal") and filters["portal"] != "todos":
        clauses.append("portal = ?")
        params.append(filters["portal"])

    if filters.get("comuna_slugs"):
        slugs = [s.strip() for s in filters["comuna_slugs"] if s.strip()]
        if slugs:
            placeholders = ",".join("?" for _ in slugs)
            clauses.append(f"comuna_slug IN ({placeholders})")
            params.extend(slugs)
    elif filters.get("comuna_slug"):
        clauses.append("comuna_slug = ?")
        params.append(filters["comuna_slug"])

    if filters.get("only_favorites"):
        clauses.append("is_favorite = 1")

    if filters.get("only_price_drops"):
        clauses.append("initial_price_uf IS NOT NULL AND price_uf IS NOT NULL AND price_uf < initial_price_uf * 0.995")

    if filters.get("min_price_uf") is not None:
        clauses.append("price_uf >= ?")
        params.append(float(filters["min_price_uf"]))

    if filters.get("max_price_uf") is not None:
        clauses.append("price_uf <= ?")
        params.append(float(filters["max_price_uf"]))

    if filters.get("min_bedrooms") is not None:
        clauses.append("bedrooms >= ?")
        params.append(int(filters["min_bedrooms"]))

    if filters.get("min_bathrooms") is not None:
        clauses.append("bathrooms >= ?")
        params.append(int(filters["min_bathrooms"]))

    if filters.get("min_surface") is not None:
        clauses.append("COALESCE(surface_useful_m2, surface_total_m2, 0) >= ?")
        params.append(float(filters["min_surface"]))

    if filters.get("require_parking"):
        clauses.append("COALESCE(parking, 0) >= 1")

    if filters.get("search_text"):
        q = f"%{filters['search_text'].strip().lower()}%"
        clauses.append("(LOWER(title) LIKE ? OR LOWER(address) LIKE ? OR LOWER(neighborhood) LIKE ? OR LOWER(notes) LIKE ?)")
        params.extend([q, q, q, q])

    where_sql = " AND ".join(clauses)
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM properties WHERE {where_sql} ORDER BY last_seen_at DESC",
            params,
        ).fetchall()
        return [dict(r) for r in rows]


def get_property_history(property_id: int) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, price_uf, price_clp, recorded_at FROM price_history WHERE property_id = ? ORDER BY recorded_at ASC",
            (property_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def update_property_user_fields(
    property_id: int,
    is_favorite: bool | None = None,
    is_hidden: bool | None = None,
    notes: str | None = None,
    user_meta: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    updates: list[str] = []
    params: list[Any] = []
    if is_favorite is not None:
        updates.append("is_favorite = ?")
        params.append(1 if is_favorite else 0)
    if is_hidden is not None:
        updates.append("is_hidden = ?")
        params.append(1 if is_hidden else 0)
    if notes is not None:
        updates.append("notes = ?")
        params.append(notes)
    if user_meta is not None:
        updates.append("user_meta_json = ?")
        params.append(json.dumps(user_meta, ensure_ascii=False))

    if not updates:
        return None

    params.append(property_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE properties SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM properties WHERE id = ?", (property_id,)).fetchone()
        return dict(row) if row else None


def save_search_profile(name: str, params: dict[str, Any]) -> dict[str, Any]:
    now = _now_iso()
    payload = json.dumps(params, ensure_ascii=False)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO search_profiles(name, params_json, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET params_json = excluded.params_json
            """,
            (name.strip(), payload, now),
        )
        row = conn.execute("SELECT * FROM search_profiles WHERE name = ?", (name.strip(),)).fetchone()
        d = dict(row)
        d["params"] = json.loads(d["params_json"])
        return d


def list_search_profiles() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM search_profiles ORDER BY created_at DESC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["params"] = json.loads(d["params_json"])
            out.append(d)
        return out


def delete_search_profile(profile_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM search_profiles WHERE id = ?", (profile_id,))


def create_search_run(params: dict[str, Any]) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO search_runs(started_at, status, params_json) VALUES (?, 'running', ?)",
            (_now_iso(), json.dumps(params, ensure_ascii=False)),
        )
        return int(cur.lastrowid)


def finish_search_run(
    run_id: int,
    status: str,
    new_count: int = 0,
    updated_count: int = 0,
    price_drops_count: int = 0,
    total_scraped: int = 0,
    summary: str = "",
) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE search_runs SET
                finished_at = ?, status = ?, new_count = ?, updated_count = ?,
                price_drops_count = ?, total_scraped = ?, summary = ?
            WHERE id = ?
            """,
            (_now_iso(), status, new_count, updated_count, price_drops_count, total_scraped, summary, run_id),
        )


def list_search_runs(limit: int = 20) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM search_runs ORDER BY started_at DESC LIMIT ?", (limit,)
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["params"] = json.loads(d["params_json"])
            except Exception:
                d["params"] = {}
            out.append(d)
        return out


def list_hidden_properties() -> list[dict[str, Any]]:
    """Retorna todas las propiedades tachadas/descartadas por el usuario para poder reponerlas."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM properties WHERE is_hidden = 1 ORDER BY last_seen_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]


def get_db_stats() -> dict[str, Any]:
    with get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) FROM properties WHERE is_hidden = 0").fetchone()[0]
        hidden = conn.execute("SELECT COUNT(*) FROM properties WHERE is_hidden = 1").fetchone()[0]
        ventas = conn.execute("SELECT COUNT(*) FROM properties WHERE is_hidden = 0 AND operation = 'venta'").fetchone()[0]
        arriendos = conn.execute("SELECT COUNT(*) FROM properties WHERE is_hidden = 0 AND operation = 'arriendo'").fetchone()[0]
        favs = conn.execute("SELECT COUNT(*) FROM properties WHERE is_hidden = 0 AND is_favorite = 1").fetchone()[0]
        drops = conn.execute(
            "SELECT COUNT(*) FROM properties WHERE is_hidden = 0 AND initial_price_uf IS NOT NULL AND price_uf < initial_price_uf * 0.995"
        ).fetchone()[0]
        benchmarks = conn.execute("SELECT COUNT(*) FROM rent_benchmarks").fetchone()[0]
        comunas = conn.execute(
            "SELECT DISTINCT comuna_slug, comuna FROM properties WHERE is_hidden = 0 AND comuna_slug != '' ORDER BY comuna"
        ).fetchall()
        return {
            "total": total,
            "hidden": hidden,
            "ventas": ventas,
            "arriendos": arriendos,
            "favorites": favs,
            "price_drops": drops,
            "rent_benchmarks": benchmarks,
            "comunas_in_db": [{"slug": r["comuna_slug"], "name": r["comuna"] or r["comuna_slug"].title()} for r in comunas],
        }


def replace_database_from_bytes(raw_bytes: bytes) -> dict[str, Any]:
    """Valida que el archivo subido sea un SQLite válido con tabla properties y lo instala de forma segura."""
    if len(raw_bytes) < 100 or not raw_bytes.startswith(b"SQLite format 3\x00"):
        raise ValueError("El archivo no es una base de datos SQLite válida.")

    with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as tmp:
        tmp.write(raw_bytes)
        tmp_path = Path(tmp.name)

    try:
        test_conn = sqlite3.connect(tmp_path)
        tables = {r[0] for r in test_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        test_conn.close()
        if "properties" not in tables:
            raise ValueError("La base de datos no contiene la tabla 'properties'.")

        # Limpiar WAL previos si existen antes de reemplazar
        for suffix in ("-wal", "-shm"):
            side = Path(str(DB_PATH) + suffix)
            if side.exists():
                try:
                    side.unlink()
                except Exception:
                    pass

        shutil.copy2(tmp_path, DB_PATH)
    finally:
        try:
            tmp_path.unlink()
        except Exception:
            pass

    init_db()
    return get_db_stats()

