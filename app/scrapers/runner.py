"""Orquestador de ejecuciones de scraping en segundo plano (compatible con PC local y nube 24/7)."""

from __future__ import annotations

import threading
from typing import Any

from app import database, uf_service
from app.config import CLOUD_MODE, resolve_comuna
from app.scrapers.base import (
    PLAYWRIGHT_AVAILABLE,
    ScrapeCancelled,
    ScrapeController,
    launch_persistent_context,
)
from app.scrapers.portalinmobiliario import scrape_portalinmobiliario
from app.scrapers.toctoc import scrape_toctoc, scrape_toctoc_http

if PLAYWRIGHT_AVAILABLE:
    from playwright.sync_api import sync_playwright  # type: ignore


class ScrapeManager:
    """Administra una ejecución activa de scraping a la vez."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.running = False
        self.run_id: int | None = None
        self.controller: ScrapeController | None = None
        self.progress: dict[str, Any] = {
            "running": False,
            "run_id": None,
            "status": "idle",
            "waiting_for_user": False,
            "waiting_message": "",
            "current_step": "",
            "steps_done": 0,
            "steps_total": 0,
            "stats": {"total": 0, "new": 0, "updated": 0, "price_drops": 0},
            "logs": [],
            "error": None,
        }

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            snap = dict(self.progress)
            if self.controller:
                snap["logs"] = list(self.controller.logs[-80:])
                snap["waiting_for_user"] = self.controller.waiting_for_user
                snap["waiting_message"] = self.controller.waiting_message
            return snap

    def resume_user_verification(self) -> bool:
        if self.controller and self.controller.waiting_for_user:
            self.controller.resume_from_user()
            return True
        return False

    def cancel(self) -> bool:
        if self.running and self.controller:
            self.controller.cancel()
            return True
        return False

    def start(self, params: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if self.running:
                raise RuntimeError("Ya hay una búsqueda ejecutándose. Espere a que termine o cancélela.")
            self.running = True
            self.controller = ScrapeController()
            self.run_id = database.create_search_run(params)
            self.progress = {
                "running": True,
                "run_id": self.run_id,
                "status": "running",
                "waiting_for_user": False,
                "waiting_message": "",
                "current_step": "Preparando búsqueda...",
                "steps_done": 0,
                "steps_total": 1,
                "stats": {"total": 0, "new": 0, "updated": 0, "price_drops": 0},
                "logs": [],
                "error": None,
            }

        t = threading.Thread(target=self._run_worker, args=(self.run_id, params), daemon=True)
        t.start()
        return self.get_status()

    def _run_worker(self, run_id: int, params: dict[str, Any]) -> None:
        ctrl = self.controller
        assert ctrl is not None

        comunas_raw = params.get("comunas") or ["quinta-normal"]
        if isinstance(comunas_raw, str):
            comunas_raw = [c.strip() for c in comunas_raw.split(",") if c.strip()]
        comunas = [resolve_comuna(c) for c in comunas_raw if c.strip()]

        operation = params.get("operation") or "venta"
        property_types = params.get("property_types") or ["departamento"]
        condition = params.get("condition") or "usado"
        portals = list(params.get("portals") or ["toctoc"])
        include_rent = bool(params.get("include_rent_comparison", True)) and operation == "venta"
        max_pages_pi = int(params.get("max_pages_pi") or 2)
        pi_ds1_filter = bool(params.get("pi_ds1_filter", True))
        headless = True if CLOUD_MODE else bool(params.get("headless", False))

        if "portalinmobiliario" in portals and not PLAYWRIGHT_AVAILABLE:
            ctrl.log(
                "ℹ️ Modo Nube ligero: Portal Inmobiliario requiere Playwright en PC local. "
                "Continuando automáticamente con TOCTOC en modo rápido."
            )
            portals = [p for p in portals if p != "portalinmobiliario"]
            if not portals:
                portals = ["toctoc"]

        tasks: list[dict[str, Any]] = []
        for c in comunas:
            for p_type in property_types:
                if "toctoc" in portals:
                    tasks.append({"portal": "toctoc", "comuna": c, "operation": operation, "property_type": p_type, "condition": condition})
                if "portalinmobiliario" in portals:
                    tasks.append({"portal": "portalinmobiliario", "comuna": c, "operation": operation, "property_type": p_type, "condition": condition})
                if include_rent:
                    if "toctoc" in portals:
                        tasks.append({"portal": "toctoc", "comuna": c, "operation": "arriendo", "property_type": p_type, "condition": "usado", "is_benchmark": True})
                    elif "portalinmobiliario" in portals:
                        tasks.append({"portal": "portalinmobiliario", "comuna": c, "operation": "arriendo", "property_type": p_type, "condition": "usado", "is_benchmark": True})

        with self._lock:
            self.progress["steps_total"] = max(1, len(tasks))

        uf_info = uf_service.get_uf_value()
        uf_clp = float(uf_info["value"])
        ctrl.log(f"Valor UF vigente: ${uf_clp:,.0f} ({uf_info['source']})")

        total_scraped = 0
        new_count = 0
        updated_count = 0
        price_drops_count = 0
        final_status = "completed"
        error_msg = None

        needs_browser = any(t["portal"] == "portalinmobiliario" for t in tasks) and PLAYWRIGHT_AVAILABLE

        def _save_items(items: list[dict[str, Any]], step_idx: int) -> None:
            nonlocal total_scraped, new_count, updated_count, price_drops_count
            for it in items:
                res = database.upsert_property(it, uf_clp=uf_clp)
                total_scraped += 1
                if res == "new":
                    new_count += 1
                elif res == "price_drop":
                    price_drops_count += 1
                    updated_count += 1
                else:
                    updated_count += 1
            with self._lock:
                self.progress["steps_done"] = step_idx
                self.progress["stats"] = {
                    "total": total_scraped,
                    "new": new_count,
                    "updated": updated_count,
                    "price_drops": price_drops_count,
                }

        try:
            # 1. Ejecutar primero tareas TOCTOC en modo HTTP ultrarrápido (sin abrir Chromium)
            pw_tasks: list[tuple[int, dict[str, Any]]] = []
            for idx, task in enumerate(tasks, start=1):
                ctrl.check_cancelled()
                c_name = task["comuna"]["name"]
                label = f"{'Referencia Arriendo' if task.get('is_benchmark') else task['operation'].title()} {task['property_type']} en {c_name} ({task['portal']})"

                if task["portal"] == "toctoc":
                    with self._lock:
                        self.progress["current_step"] = f"Paso {idx}/{len(tasks)}: {label}"
                    fast_items = scrape_toctoc_http(
                        comuna=task["comuna"]["slug"],
                        operation=task["operation"],
                        property_type=task["property_type"],
                        condition=task["condition"],
                        uf_clp=uf_clp,
                        controller=ctrl,
                    )
                    if fast_items is not None:
                        _save_items(fast_items, idx)
                        continue
                    # Si falló HTTP simple y tenemos Playwright, encolar como respaldo
                    if PLAYWRIGHT_AVAILABLE:
                        pw_tasks.append((idx, task))
                        needs_browser = True
                else:
                    pw_tasks.append((idx, task))

            # 2. Abrir Playwright solo si hace falta (Portal Inmobiliario o respaldo TOCTOC)
            if pw_tasks and PLAYWRIGHT_AVAILABLE:
                with sync_playwright() as pw:
                    ctrl.log(f"Abriendo Chromium ({'oculto' if headless else 'visible'}) para {len(pw_tasks)} paso(s)...")
                    ctx = launch_persistent_context(pw, headless=headless)
                    try:
                        page = ctx.pages[0] if ctx.pages else ctx.new_page()
                        for idx, task in pw_tasks:
                            ctrl.check_cancelled()
                            c_name = task["comuna"]["name"]
                            label = f"{'Referencia Arriendo' if task.get('is_benchmark') else task['operation'].title()} {task['property_type']} en {c_name} ({task['portal']})"
                            with self._lock:
                                self.progress["current_step"] = f"Paso {idx}/{len(tasks)}: {label}"

                            if task["portal"] == "toctoc":
                                items = scrape_toctoc(
                                    page=page,
                                    comuna=task["comuna"]["slug"],
                                    operation=task["operation"],
                                    property_type=task["property_type"],
                                    condition=task["condition"],
                                    uf_clp=uf_clp,
                                    controller=ctrl,
                                )
                            else:
                                pages_to_fetch = 1 if task.get("is_benchmark") else max_pages_pi
                                apply_pi_ds1 = (
                                    pi_ds1_filter
                                    and not task.get("is_benchmark")
                                    and task["operation"] == "venta"
                                )
                                items = scrape_portalinmobiliario(
                                    page=page,
                                    comuna=task["comuna"]["slug"],
                                    operation=task["operation"],
                                    property_type=task["property_type"],
                                    condition=task["condition"],
                                    max_pages=pages_to_fetch,
                                    uf_clp=uf_clp,
                                    controller=ctrl,
                                    bedrooms_filter=3 if apply_pi_ds1 else None,
                                    sort_price_asc=apply_pi_ds1,
                                    require_parking=apply_pi_ds1,
                                )
                            _save_items(items, idx)
                    finally:
                        try:
                            ctx.close()
                        except Exception:
                            pass

            ctrl.log("Recalculando benchmarks de arriendo y rentabilidad por comuna...")
            uf_clp = float(uf_service.get_uf_value()["value"])
            bench_count = database.rebuild_rent_benchmarks(uf_clp=uf_clp)
            ctrl.log(f"Listo: {bench_count} referencias de arriendo actualizadas.")

        except ScrapeCancelled:
            final_status = "cancelled"
            ctrl.log("Búsqueda cancelada por el usuario.")
        except Exception as exc:
            final_status = "error"
            error_msg = str(exc)
            ctrl.log(f"Error inesperado durante la búsqueda: {exc}")

        summary = (
            f"{total_scraped} avisos procesados ({new_count} nuevos, "
            f"{price_drops_count} bajas de precio, {updated_count} actualizados)."
        )
        ctrl.log(f"✅ Finalizado: {summary}")
        database.finish_search_run(
            run_id=run_id,
            status=final_status,
            new_count=new_count,
            updated_count=updated_count,
            price_drops_count=price_drops_count,
            total_scraped=total_scraped,
            summary=summary if not error_msg else f"Error: {error_msg}",
        )

        with self._lock:
            self.running = False
            self.progress["running"] = False
            self.progress["status"] = final_status
            self.progress["current_step"] = "Completado" if final_status == "completed" else final_status
            self.progress["error"] = error_msg


scrape_manager = ScrapeManager()
