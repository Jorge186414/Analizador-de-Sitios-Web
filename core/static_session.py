"""Sesión de extracción con requests + BeautifulSoup (sin navegador).

Expone la misma interfaz mínima que BrowserSession para que el recorrido de
páginas de core/pipeline.py funcione igual con ambos métodos. Solo es válida
para sitios ESTÁTICOS: no ejecuta JavaScript, no resuelve captchas y no inicia
sesión. Si el sitio bloquea la petición, falla con un mensaje que recomienda
usar Selenium.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

import requests
from bs4 import BeautifulSoup

from .analyzer import HEADERS
from .blocking import detect_block
from .errors import BrowserError, ScrapingCancelled

LogFn = Callable[[str], None]
BLOCK_STATUSES = (401, 403, 429, 503)


class RequestsSession:
    login_performed = False

    def __init__(self, log: LogFn = print, cancel_event: threading.Event | None = None,
                 timeout: int = 20) -> None:
        self.log = log
        self.cancel_event = cancel_event or threading.Event()
        self.timeout = timeout
        self._http = requests.Session()
        self._http.headers.update(HEADERS)
        self._html = ""
        self._url = ""

    # ---------------------------------------------------------------- ciclo
    def __enter__(self) -> "RequestsSession":
        return self

    def __exit__(self, *exc) -> None:
        self._http.close()

    # ----------------------------------------------------------- interfaz común
    @property
    def current_url(self) -> str:
        return self._url

    def page_html(self) -> str:
        return self._html

    def _check_cancel(self) -> None:
        if self.cancel_event.is_set():
            raise ScrapingCancelled("Operación cancelada por el usuario.")

    def pause(self, seconds: float) -> None:
        end = time.time() + seconds
        while time.time() < end:
            self._check_cancel()
            time.sleep(0.2)

    def open(self, url: str, wait: float = 0.0) -> None:
        """Descarga la página. `wait` es una pausa de cortesía después de la petición."""
        self._check_cancel()
        self.log(f"Descargando {url} (requests)...")
        try:
            resp = self._http.get(url, timeout=self.timeout)
        except requests.RequestException as exc:
            raise BrowserError(f"No se pudo descargar la URL: {exc}") from exc
        if resp.status_code in BLOCK_STATUSES:
            raise BrowserError(
                f"El sitio respondió HTTP {resp.status_code}: bloquea las peticiones directas. "
                "Usa Selenium como método de extracción.")
        if resp.status_code >= 400:
            raise BrowserError(f"El sitio respondió HTTP {resp.status_code}.")
        html = resp.text
        soup = BeautifulSoup(html, "html.parser")
        title = soup.title.get_text(strip=True) if soup.title else ""
        reason = detect_block(title, soup.get_text(" ", strip=True)[:3000])
        if reason:
            raise BrowserError(f"{reason}. BeautifulSoup no puede resolver desafíos o captchas: "
                               "usa Selenium como método de extracción.")
        self._html, self._url = html, str(resp.url)
        if wait > 0:
            self.pause(wait)

    # Operaciones que solo tienen sentido con un navegador: aquí no hacen nada.
    def scroll(self, *_a, **_k) -> None:
        return None

    def ensure_no_captcha(self, *_a, **_k) -> None:
        return None

    def click_matching(self, *_a, **_k) -> bool:
        return False
