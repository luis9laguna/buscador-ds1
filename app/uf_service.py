"""Servicio para obtener el valor actualizado de la UF en pesos chilenos."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import httpx

from app.config import DEFAULT_UF_CLP
from app import database


def get_uf_value(force_refresh: bool = False) -> dict[str, object]:
    """Retorna {value: float, source: str, updated_at: str} con caché de 12 horas en SQLite."""
    cached = database.get_meta("uf_clp")
    if cached and not force_refresh:
        try:
            updated_at = datetime.fromisoformat(cached["updated_at"])
            if datetime.now(timezone.utc) - updated_at < timedelta(hours=12):
                return {
                    "value": float(cached["value"]),
                    "source": "cache (mindicador.cl)",
                    "updated_at": cached["updated_at"],
                }
        except Exception:
            pass

    # Consultar API pública oficial mindicador.cl
    try:
        with httpx.Client(timeout=8.0) as client:
            resp = client.get("https://mindicador.cl/api/uf")
            resp.raise_for_status()
            data = resp.json()
            serie = data.get("serie") or []
            if serie and serie[0].get("valor"):
                val = float(serie[0]["valor"])
                now_iso = datetime.now(timezone.utc).isoformat()
                database.set_meta("uf_clp", str(val), now_iso)
                return {
                    "value": val,
                    "source": "mindicador.cl (en vivo)",
                    "updated_at": now_iso,
                }
    except Exception:
        pass

    if cached:
        try:
            return {
                "value": float(cached["value"]),
                "source": "cache local",
                "updated_at": cached["updated_at"],
            }
        except Exception:
            pass

    return {
        "value": DEFAULT_UF_CLP,
        "source": "referencial (sin conexión)",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def set_inferred_uf_value(value: float, source: str = "inferida desde TOCTOC") -> dict[str, object]:
    """Actualiza el caché de UF cuando se infiere con precisión desde avisos con UF y CLP."""
    if not (25000 <= value <= 90000):
        return get_uf_value()
    now_iso = datetime.now(timezone.utc).isoformat()
    val = round(float(value), 2)
    database.set_meta("uf_clp", str(val), now_iso)
    return {"value": val, "source": source, "updated_at": now_iso}


def set_manual_uf_value(value: float) -> dict[str, object]:
    """Permite al usuario fijar manualmente el valor de la UF."""
    now_iso = datetime.now(timezone.utc).isoformat()
    database.set_meta("uf_clp", str(float(value)), now_iso)
    return {
        "value": float(value),
        "source": "manual",
        "updated_at": now_iso,
    }
