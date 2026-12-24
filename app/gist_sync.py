"""Sincronización automática y 100% gratuita de favoritos, notas, perfiles y config DS1 con un GitHub Gist privado.

Permite usar hosting 100% gratuito sin disco persistente (como Render Free o Hugging Face Spaces)
sin perder jamás favoritos, notas ni configuración al reiniciarse el servidor.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from typing import Any

import httpx

from app import database

GIST_FILENAME = "buscador_ds1_user_state.json"
_sync_lock = threading.Lock()
_last_sync_status: dict[str, Any] = {"enabled": False, "last_ok": None, "error": None}


def _get_creds() -> tuple[str, str]:
    token = (os.environ.get("GITHUB_TOKEN") or "").strip()
    gist_id = (os.environ.get("GITHUB_GIST_ID") or "").strip()
    return token, gist_id


def is_sync_enabled() -> bool:
    token, gist_id = _get_creds()
    return bool(token and gist_id)


def get_sync_status() -> dict[str, Any]:
    return {
        "enabled": is_sync_enabled(),
        "last_ok": _last_sync_status.get("last_ok"),
        "error": _last_sync_status.get("error"),
    }


def export_user_state() -> dict[str, Any]:
    """Extrae solo los datos personales del usuario (liviano, pocos KB)."""
    with database.get_conn() as conn:
        user_props = conn.execute(
            """
            SELECT portal, external_id, is_favorite, is_hidden, notes, user_meta_json
            FROM properties
            WHERE is_favorite = 1
               OR is_hidden = 1
               OR (notes IS NOT NULL AND notes != '')
               OR (user_meta_json IS NOT NULL AND user_meta_json != '' AND user_meta_json != '{}')
            """
        ).fetchall()
        profiles = conn.execute(
            "SELECT name, params_json, created_at FROM search_profiles"
        ).fetchall()
        fin_meta = conn.execute(
            "SELECT value FROM app_meta WHERE key = 'finance_config'"
        ).fetchone()
        score_meta = conn.execute(
            "SELECT value FROM app_meta WHERE key = 'score_config'"
        ).fetchone()

    return {
        "version": 3,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "properties": [dict(r) for r in user_props],
        "profiles": [dict(r) for r in profiles],
        "finance_config": json.loads(fin_meta["value"]) if fin_meta else None,
        "score_config": json.loads(score_meta["value"]) if score_meta else None,
    }


def import_user_state(payload: dict[str, Any]) -> int:
    """Restaura favoritos, ocultos, notas, perfiles y config DS1 en SQLite."""
    if not isinstance(payload, dict):
        return 0
    restored = 0
    with database.get_conn() as conn:
        for p in payload.get("properties") or []:
            um = p.get("user_meta_json")
            if isinstance(um, dict):
                um = json.dumps(um, ensure_ascii=False)
            elif not um:
                um = "{}"
            cur = conn.execute(
                """
                UPDATE properties
                SET is_favorite = ?, is_hidden = ?, notes = ?, user_meta_json = ?
                WHERE portal = ? AND external_id = ?
                """,
                (
                    1 if p.get("is_favorite") else 0,
                    1 if p.get("is_hidden") else 0,
                    str(p.get("notes") or ""),
                    str(um),
                    p.get("portal"),
                    p.get("external_id"),
                ),
            )
            restored += cur.rowcount

        for pr in payload.get("profiles") or []:
            if pr.get("name") and pr.get("params_json"):
                conn.execute(
                    """
                    INSERT INTO search_profiles(name, params_json, created_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(name) DO UPDATE SET params_json = excluded.params_json
                    """,
                    (pr["name"], pr["params_json"], pr.get("created_at") or datetime.now(timezone.utc).isoformat()),
                )

        if payload.get("finance_config"):
            conn.execute(
                """
                INSERT INTO app_meta(key, value, updated_at) VALUES ('finance_config', ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (json.dumps(payload["finance_config"], ensure_ascii=False), datetime.now(timezone.utc).isoformat()),
            )

        if payload.get("score_config"):
            conn.execute(
                """
                INSERT INTO app_meta(key, value, updated_at) VALUES ('score_config', ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (json.dumps(payload["score_config"], ensure_ascii=False), datetime.now(timezone.utc).isoformat()),
            )
    return restored


def restore_from_gist() -> bool:
    """Descarga el estado del usuario desde su GitHub Gist privado al iniciar el servidor."""
    token, gist_id = _get_creds()
    if not (token and gist_id):
        return False

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
    }
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(f"https://api.github.com/gists/{gist_id}", headers=headers)
            resp.raise_for_status()
            files = resp.json().get("files") or {}
            file_obj = files.get(GIST_FILENAME)
            if not file_obj or not file_obj.get("content"):
                return False
            data = json.loads(file_obj["content"])
            import_user_state(data)
            _last_sync_status["last_ok"] = datetime.now(timezone.utc).isoformat()
            _last_sync_status["error"] = None
            return True
    except Exception as exc:
        _last_sync_status["error"] = str(exc)
        return False


def push_to_gist_async() -> None:
    """Guarda en segundo plano favoritos, notas, perfiles y config DS1 en el GitHub Gist privado."""
    if not is_sync_enabled():
        return

    def _worker() -> None:
        token, gist_id = _get_creds()
        if not (token and gist_id):
            return
        with _sync_lock:
            payload = export_user_state()
            headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            }
            try:
                with httpx.Client(timeout=15.0) as client:
                    resp = client.patch(
                        f"https://api.github.com/gists/{gist_id}",
                        headers=headers,
                        json={"files": {GIST_FILENAME: {"content": json.dumps(payload, ensure_ascii=False, indent=2)}}},
                    )
                    resp.raise_for_status()
                    _last_sync_status["last_ok"] = datetime.now(timezone.utc).isoformat()
                    _last_sync_status["error"] = None
            except Exception as exc:
                _last_sync_status["error"] = str(exc)

    threading.Thread(target=_worker, daemon=True).start()
