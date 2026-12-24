"""Punto de entrada del Buscador Inmobiliario Chile."""

from __future__ import annotations

import socket
import threading
import time
import webbrowser

import uvicorn

from app.database import init_db


def _find_free_port(preferred: int = 8765) -> int:
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return preferred


def main() -> None:
    init_db()
    port = _find_free_port(8765)
    url = f"http://127.0.0.1:{port}"

    def _open_browser() -> None:
        time.sleep(1.3)
        webbrowser.open(url)

    threading.Thread(target=_open_browser, daemon=True).start()
    print("=" * 60)
    print("  Buscador Inmobiliario Chile (TOCTOC + Portal Inmobiliario)")
    print(f"  Abriendo panel en: {url}")
    print("  Cierra esta ventana para detener el aplicativo.")
    print("=" * 60)
    uvicorn.run("app.server:app", host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
