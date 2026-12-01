"""Excepciones compartidas (sin dependencias, para poder importarlas sin Selenium)."""
from __future__ import annotations


class ScrapingCancelled(Exception):
    """El usuario canceló la operación."""


class BrowserError(Exception):
    """No se pudo iniciar o controlar el navegador, o el sitio bloqueó el acceso."""
