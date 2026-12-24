"""Infraestructura común de scrapers: navegador persistente opcional, pausas corteses y pausa manual."""

from __future__ import annotations

import random
import re
import threading
import time
from typing import Any, Callable

try:
    from playwright.sync_api import BrowserContext, Page, Playwright  # type: ignore

    PLAYWRIGHT_AVAILABLE = True
except Exception:
    BrowserContext = Any  # type: ignore
    Page = Any  # type: ignore
    Playwright = Any  # type: ignore
    PLAYWRIGHT_AVAILABLE = False

from app.config import BROWSER_PROFILE_DIR


class ScrapeCancelled(Exception):
    """Lanzada cuando el usuario cancela una búsqueda en curso."""


class ScrapeController:
    """Controla logs en vivo, cancelación y pausa para verificación humana en el navegador."""

    def __init__(self, on_event: Callable[[str, dict], None] | None = None):
        self.on_event = on_event
        self.cancel_event = threading.Event()
        self.resume_event = threading.Event()
        self.waiting_for_user = False
        self.waiting_message = ""
        self.logs: list[str] = []

    def log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        self.logs.append(line)
        if len(self.logs) > 200:
            self.logs = self.logs[-200:]
        if self.on_event:
            self.on_event("log", {"message": line})

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise ScrapeCancelled("Búsqueda cancelada por el usuario.")

    def cancel(self) -> None:
        self.cancel_event.set()
        self.resume_event.set()

    def resume_from_user(self) -> None:
        self.waiting_for_user = False
        self.waiting_message = ""
        self.resume_event.set()
        if self.on_event:
            self.on_event("resumed", {})

    def wait_for_manual_verification(self, portal_name: str, reason: str, timeout_sec: int = 300) -> bool:
        self.check_cancelled()
        self.resume_event.clear()
        self.waiting_for_user = True
        self.waiting_message = (
            f"{portal_name} mostró una pantalla de verificación ({reason}). "
            "Complétala directamente en la ventana del navegador que se abrió y luego haz clic en 'Continuar búsqueda'."
        )
        self.log(f"⚠️ PAUSA MANUAL: {self.waiting_message}")
        if self.on_event:
            self.on_event("waiting_user", {"portal": portal_name, "message": self.waiting_message})

        completed = self.resume_event.wait(timeout=timeout_sec)
        self.waiting_for_user = False
        self.waiting_message = ""
        self.check_cancelled()
        return completed


def is_verification_page(page: Page) -> tuple[bool, str]:
    url = (page.url or "").lower()
    if any(k in url for k in ["/captcha", "web-risk-verification", "challenge", "gz/account-verification"]):
        return True, "verificación de seguridad"
    try:
        title = (page.title() or "").lower()
    except Exception:
        title = ""
    if any(k in title for k in ["just a moment", "attention required", "verifica que eres humano", "captcha"]):
        return True, "verificación anti-bot"
    return False, ""


def polite_delay(controller: ScrapeController, min_s: float = 1.2, max_s: float = 2.5) -> None:
    total = random.uniform(min_s, max_s)
    end = time.time() + total
    while time.time() < end:
        controller.check_cancelled()
        time.sleep(0.2)


def parse_chilean_number(text: str | None) -> float | None:
    if not text:
        return None
    s = text.strip()
    m = re.search(r"(\d[\d\.,]*)", s)
    if not m:
        return None
    raw = m.group(1)
    if "." in raw and "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    elif "," in raw:
        parts = raw.split(",")
        if len(parts) == 2 and len(parts[1]) <= 2:
            raw = raw.replace(",", ".")
        else:
            raw = raw.replace(",", "")
    elif "." in raw:
        parts = raw.split(".")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3):
            raw = raw.replace(".", "")
    try:
        return float(raw)
    except ValueError:
        return None


def parse_range_first_or_avg(text: str | None) -> float | None:
    if not text:
        return None
    m = re.search(r"(\d[\d\.,]*)", text)
    if not m:
        return None
    return parse_chilean_number(m.group(1))


def launch_persistent_context(
    pw: Playwright,
    headless: bool = False,
) -> BrowserContext:
    ctx = pw.chromium.launch_persistent_context(
        user_data_dir=str(BROWSER_PROFILE_DIR),
        headless=headless,
        viewport={"width": 1366, "height": 880},
        locale="es-CL",
        timezone_id="America/Santiago",
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
        ],
    )
    ctx.set_default_timeout(25000)
    return ctx
