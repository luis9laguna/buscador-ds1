"""Servidor web FastAPI para el Buscador Inmobiliario Chile (Local + Nube 24/7 con contraseña privada)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import analytics, auth, database, exporter, gist_sync, uf_service
from app.config import CLOUD_MODE, COMUNAS, DB_PATH
from app.finance import FinanceConfig
from app.scrapers.base import PLAYWRIGHT_AVAILABLE
from app.scrapers.runner import scrape_manager

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="MiHogar — Buscador Inmobiliario Chile", version="2.3.0")


@app.on_event("startup")
def on_startup() -> None:
    database.init_db()
    gist_sync.restore_from_gist()


@app.middleware("http")
async def private_auth_middleware(request: Request, call_next):
    """Protege toda la app con cookie firmada cuando APP_PASSWORD está configurado."""
    path = request.url.path
    if not auth.is_auth_enabled() or path in (
        "/login",
        "/api/auth/login",
        "/api/auth/logout",
        "/healthz",
        "/static/manifest.json",
        "/static/icon.svg",
    ):
        return await call_next(request)

    token = request.cookies.get(auth.COOKIE_NAME)
    if auth.verify_session_token(token):
        return await call_next(request)

    if path.startswith("/api/"):
        return JSONResponse({"detail": "Autenticación requerida"}, status_code=401)
    return RedirectResponse(url="/login", status_code=302)


def _load_finance_config() -> FinanceConfig:
    meta = database.get_meta("finance_config")
    if meta:
        try:
            return FinanceConfig.from_dict(json.loads(meta["value"]))
        except Exception:
            pass
    return FinanceConfig()


def _load_score_config() -> analytics.ScoreConfig:
    meta = database.get_meta("score_config")
    if meta:
        try:
            return analytics.ScoreConfig.from_dict(json.loads(meta["value"]))
        except Exception:
            pass
    return analytics.ScoreConfig()


class LoginRequest(BaseModel):
    password: str


class ScrapeRequest(BaseModel):
    comunas: list[str] = Field(
        default_factory=lambda: [
            "conchali", "quinta-normal", "la-florida", "san-miguel", "penalolen",
            "recoleta", "independencia", "renca", "quilicura", "maipu",
            "santiago", "macul", "nunoa", "la-reina",
        ]
    )
    operation: str = "venta"
    property_types: list[str] = Field(default_factory=lambda: ["departamento", "casa"])
    condition: str = "todas"
    portals: list[str] = Field(default_factory=lambda: ["toctoc", "portalinmobiliario"])
    include_rent_comparison: bool = True
    max_pages_pi: int = Field(default=2, ge=1, le=5)
    pi_ds1_filter: bool = True
    headless: bool = False


class PropertyUpdateRequest(BaseModel):
    is_favorite: bool | None = None
    is_hidden: bool | None = None
    notes: str | None = None
    user_meta: dict[str, Any] | None = None


class ProfileSaveRequest(BaseModel):
    name: str
    params: dict[str, Any]


class ManualUfRequest(BaseModel):
    value: float = Field(..., gt=10000, lt=200000)


class FinanceConfigRequest(BaseModel):
    savings_uf: float = 200.0
    subsidy_mode: str = "auto"
    t2_max_uf: float = 1600.0
    t2_base_uf: float = 850.0
    t2_slope: float = 0.375
    t2_min_uf: float = 250.0
    t2_cap_uf: float = 550.0
    t3_max_uf: float = 2200.0
    t3_subsidy_uf: float = 250.0
    t4_max_uf: float = 4000.0
    t4_subsidy_uf: float = 400.0
    rate_used_pct: float = 5.0
    new_rate_discount_pct: float = 1.0
    loan_years: int = 30
    include_insurance: bool = False
    max_dividend_depto_clp: float = 400000.0
    ideal_dividend_depto_clp: float = 350000.0
    max_dividend_casa_clp: float = 470000.0
    est_ggcc_depto_clp: float = 75000.0
    min_price_uf: float = 1400.0
    min_bedrooms_default: int = 3
    allow_2d_under_t2: bool = True
    require_parking_strict: bool = True
    exclude_blocks: bool = True
    maipu_require_metro: bool = False
    l7_max_distance_m: int = 800


class ScoreConfigRequest(BaseModel):
    w_bedrooms: int = Field(default=21, ge=0, le=50)
    w_parking: int = Field(default=16, ge=0, le=50)
    w_metro: int = Field(default=19, ge=0, le=50)
    w_type_ggcc: int = Field(default=11, ge=0, le=50)
    w_surface: int = Field(default=6, ge=0, le=50)
    w_price: int = Field(default=17, ge=0, le=50)
    comuna_weights: dict[str, int] = Field(
        default_factory=lambda: {"conchali": 10, "quinta-normal": 6, "la-florida": 3}
    )


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/login")
def serve_login() -> FileResponse:
    return FileResponse(STATIC_DIR / "login.html")


@app.post("/api/auth/login")
def api_login(body: LoginRequest, request: Request) -> JSONResponse:
    if not auth.verify_password(body.password):
        raise HTTPException(status_code=401, detail="Contraseña incorrecta")
    resp = JSONResponse({"ok": True})
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    resp.set_cookie(
        key=auth.COOKIE_NAME,
        value=auth.create_session_token(),
        max_age=auth.SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=is_https,
    )
    return resp


@app.post("/api/auth/logout")
def api_logout() -> JSONResponse:
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE_NAME)
    return resp


@app.get("/api/meta")
def api_meta(refresh_uf: bool = False) -> dict[str, Any]:
    uf_info = uf_service.get_uf_value(force_refresh=refresh_uf)
    stats = database.get_db_stats()
    benchmarks = database.get_rent_benchmarks()
    return {
        "uf": uf_info,
        "stats": stats,
        "comunas": COMUNAS,
        "rent_benchmarks": benchmarks,
        "finance_config": _load_finance_config().to_dict(),
        "score_config": _load_score_config().to_dict(),
        "scrape": scrape_manager.get_status(),
        "cloud_mode": CLOUD_MODE,
        "auth_enabled": auth.is_auth_enabled(),
        "playwright_available": PLAYWRIGHT_AVAILABLE,
        "gist_sync": gist_sync.get_sync_status(),
    }


@app.get("/api/finance-config")
def api_get_finance_config() -> dict[str, Any]:
    return _load_finance_config().to_dict()


@app.post("/api/finance-config")
def api_save_finance_config(body: FinanceConfigRequest) -> dict[str, Any]:
    cfg = FinanceConfig.from_dict(body.model_dump())
    database.set_meta("finance_config", json.dumps(cfg.to_dict(), ensure_ascii=False))
    gist_sync.push_to_gist_async()
    return cfg.to_dict()


@app.get("/api/score-config")
def api_get_score_config() -> dict[str, Any]:
    return _load_score_config().to_dict()


@app.post("/api/score-config")
def api_save_score_config(body: ScoreConfigRequest) -> dict[str, Any]:
    scfg = analytics.ScoreConfig.from_dict(body.model_dump())
    database.set_meta("score_config", json.dumps(scfg.to_dict(), ensure_ascii=False))
    gist_sync.push_to_gist_async()
    return scfg.to_dict()


@app.post("/api/score-config/reset")
def api_reset_score_config() -> dict[str, Any]:
    scfg = analytics.ScoreConfig()
    database.set_meta("score_config", json.dumps(scfg.to_dict(), ensure_ascii=False))
    gist_sync.push_to_gist_async()
    return scfg.to_dict()


@app.post("/api/uf")
def api_set_uf(body: ManualUfRequest) -> dict[str, Any]:
    return uf_service.set_manual_uf_value(body.value)


@app.get("/api/backup/download")
def api_backup_download() -> FileResponse:
    if not DB_PATH.exists():
        raise HTTPException(status_code=404, detail="Base de datos no encontrada")
    return FileResponse(
        path=DB_PATH,
        filename="inmobiliaria.db",
        media_type="application/octet-stream",
    )


@app.post("/api/backup/upload")
async def api_backup_upload(file: UploadFile = File(...)) -> dict[str, Any]:
    raw = await file.read()
    try:
        stats = database.replace_database_from_bytes(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "stats": stats}


@app.get("/api/properties/hidden")
def api_list_hidden_properties() -> dict[str, Any]:
    return {"items": database.list_hidden_properties()}


@app.get("/api/properties")
def api_list_properties(
    operation: str = "venta",
    condition: str = "todas",
    property_type: str = "todos",
    portal: str = "todos",
    comuna_slug: str = "",
    comuna_slugs: str = "",
    only_favorites: bool = False,
    only_price_drops: bool = False,
    only_meets_plan: bool = False,
    only_auctions: bool = False,
    metro_proximity: str = "todas",
    subsidy_tramo: str = "todos",
    max_dividend_clp: float | None = None,
    exclude_comunas: str = "",
    deduplicate: bool = True,
    min_price_uf: float | None = None,
    max_price_uf: float | None = None,
    min_bedrooms: int | None = None,
    min_bathrooms: int | None = None,
    min_surface: float | None = None,
    require_parking: bool = False,
    search_text: str = "",
    status_filter: str = "",
    only_accepts_ds1: bool = False,
    sort_by: str = "score_desc",
) -> dict[str, Any]:
    slug_list = [s.strip() for s in comuna_slugs.split(",") if s.strip()] if comuna_slugs else []
    filters = {
        "operation": operation,
        "condition": condition,
        "property_type": property_type,
        "portal": portal,
        "comuna_slug": comuna_slug,
        "comuna_slugs": slug_list,
        "only_favorites": only_favorites,
        "only_price_drops": only_price_drops,
        "min_price_uf": min_price_uf,
        "max_price_uf": max_price_uf,
        "min_bedrooms": min_bedrooms,
        "min_bathrooms": min_bathrooms,
        "min_surface": min_surface,
        "require_parking": require_parking,
        "search_text": search_text,
    }
    raw_props = database.list_properties(filters)
    uf_clp = float(uf_service.get_uf_value()["value"])
    benchmarks = database.get_rent_benchmarks()
    fin_cfg = _load_finance_config()
    score_cfg = _load_score_config()

    enriched, _ = analytics.enrich_properties(raw_props, benchmarks, uf_clp, finance_cfg=fin_cfg, score_cfg=score_cfg)
    excl_list = [c.strip() for c in exclude_comunas.split(",") if c.strip()] if exclude_comunas else None
    filtered, summary = analytics.apply_post_filters(
        enriched,
        only_meets_plan=only_meets_plan,
        only_auctions=only_auctions,
        metro_proximity=metro_proximity,
        subsidy_tramo=subsidy_tramo,
        max_dividend_clp=max_dividend_clp,
        exclude_comunas=excl_list,
        deduplicate=deduplicate,
        status_filter=status_filter,
        only_accepts_ds1=only_accepts_ds1,
    )
    ordered = analytics.sort_properties(filtered, sort_by)
    return {
        "uf_clp": uf_clp,
        "finance_config": fin_cfg.to_dict(),
        "score_config": score_cfg.to_dict(),
        "summary": summary,
        "items": ordered,
    }


@app.get("/api/properties/{property_id}/history")
def api_property_history(property_id: int) -> dict[str, Any]:
    return {"history": database.get_property_history(property_id)}


@app.patch("/api/properties/{property_id}")
def api_update_property(property_id: int, body: PropertyUpdateRequest) -> dict[str, Any]:
    updated = database.update_property_user_fields(
        property_id,
        is_favorite=body.is_favorite,
        is_hidden=body.is_hidden,
        notes=body.notes,
        user_meta=body.user_meta,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Propiedad no encontrada")
    gist_sync.push_to_gist_async()
    return updated


@app.get("/api/export")
def api_export_excel(
    operation: str = "venta",
    condition: str = "todas",
    property_type: str = "todos",
    portal: str = "todos",
    comuna_slug: str = "",
    comuna_slugs: str = "",
    only_favorites: bool = False,
    only_price_drops: bool = False,
    only_meets_plan: bool = False,
    only_auctions: bool = False,
    metro_proximity: str = "todas",
    subsidy_tramo: str = "todos",
    max_dividend_clp: float | None = None,
    exclude_comunas: str = "",
    deduplicate: bool = True,
    min_price_uf: float | None = None,
    max_price_uf: float | None = None,
    min_bedrooms: int | None = None,
    min_bathrooms: int | None = None,
    min_surface: float | None = None,
    require_parking: bool = False,
    search_text: str = "",
    status_filter: str = "",
    only_accepts_ds1: bool = False,
    sort_by: str = "score_desc",
) -> Response:
    data = api_list_properties(
        operation=operation,
        condition=condition,
        property_type=property_type,
        portal=portal,
        comuna_slug=comuna_slug,
        comuna_slugs=comuna_slugs,
        only_favorites=only_favorites,
        only_price_drops=only_price_drops,
        only_meets_plan=only_meets_plan,
        only_auctions=only_auctions,
        metro_proximity=metro_proximity,
        subsidy_tramo=subsidy_tramo,
        max_dividend_clp=max_dividend_clp,
        exclude_comunas=exclude_comunas,
        deduplicate=deduplicate,
        min_price_uf=min_price_uf,
        max_price_uf=max_price_uf,
        min_bedrooms=min_bedrooms,
        min_bathrooms=min_bathrooms,
        min_surface=min_surface,
        require_parking=require_parking,
        search_text=search_text,
        status_filter=status_filter,
        only_accepts_ds1=only_accepts_ds1,
        sort_by=sort_by,
    )
    xlsx_bytes = exporter.export_to_xlsx_bytes(data["items"])
    filename = exporter.default_export_filename()
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/scrape/start")
def api_scrape_start(body: ScrapeRequest) -> dict[str, Any]:
    try:
        return scrape_manager.start(body.model_dump())
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@app.get("/api/scrape/status")
def api_scrape_status() -> dict[str, Any]:
    return scrape_manager.get_status()


@app.post("/api/scrape/resume")
def api_scrape_resume() -> dict[str, Any]:
    ok = scrape_manager.resume_user_verification()
    return {"resumed": ok, "status": scrape_manager.get_status()}


@app.post("/api/scrape/cancel")
def api_scrape_cancel() -> dict[str, Any]:
    ok = scrape_manager.cancel()
    return {"cancelled": ok, "status": scrape_manager.get_status()}


@app.get("/api/runs")
def api_search_runs(limit: int = Query(default=15, ge=1, le=50)) -> dict[str, Any]:
    return {"runs": database.list_search_runs(limit=limit)}


@app.get("/api/profiles")
def api_list_profiles() -> dict[str, Any]:
    return {"profiles": database.list_search_profiles()}


@app.post("/api/profiles")
def api_save_profile(body: ProfileSaveRequest) -> dict[str, Any]:
    if not body.name.strip():
        raise HTTPException(status_code=400, detail="El nombre del perfil no puede estar vacío")
    res = database.save_search_profile(body.name, body.params)
    gist_sync.push_to_gist_async()
    return res


@app.delete("/api/profiles/{profile_id}")
def api_delete_profile(profile_id: int) -> dict[str, bool]:
    database.delete_search_profile(profile_id)
    gist_sync.push_to_gist_async()
    return {"ok": True}


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
