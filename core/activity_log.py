"""Bitácora de actividad: registra cada acción con fecha/hora de Ciudad de México."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    MX_TZ = ZoneInfo("America/Mexico_City")
except Exception:  # sin base de datos de zonas horarias (p. ej. Windows sin tzdata)
    # México eliminó el horario de verano en 2022: UTC-6 fijo es correcto.
    MX_TZ = timezone(timedelta(hours=-6), "CST")

# Frases que describen el tipo de actividad
ANALISIS = "Análisis del sitio"
EXTRACCION = "Extracción de datos"
NAVEGADOR = "Control del navegador"
PAGINACION = "Paginación"
CAPTCHA = "Intervención por captcha"
AUTENTICACION = "Inicio de sesión"
EXPORTACION = "Exportación de resultados"
HISTORIAL = "Gestión del historial"
CANCELACION = "Cancelación"
ERROR = "Error"
SISTEMA = "Sistema"


@dataclass
class ActivityEntry:
    timestamp: datetime
    tipo: str
    mensaje: str

    @property
    def stamp(self) -> str:
        return self.timestamp.strftime("%Y-%m-%d %H:%M:%S")


def classify(text: str) -> str:
    """Deduce el tipo de actividad a partir de una línea de registro."""
    low = text.lower()
    if text.startswith("⚠") or "captcha" in low:
        return CAPTCHA
    if low.startswith("error"):
        return ERROR
    if "cancel" in low:
        return CANCELACION
    if "paginaci" in low:
        return PAGINACION
    if low.startswith("análisis"):
        return ANALISIS
    if low.startswith("extracción con") or low.startswith("limpieza"):
        return EXTRACCION
    if low.startswith("exportado"):
        return EXPORTACION
    if any(k in low for k in ("sesión", "login", "credencial", "contraseña")):
        return AUTENTICACION
    if any(k in low for k in ("navegador", "abriendo", "scroll")):
        return NAVEGADOR
    if "extrayendo" in low or "registro(s)" in low or "repetidos" in low:
        return EXTRACCION
    if "analiz" in low or "análisis" in low:
        return ANALISIS
    return SISTEMA


class ActivityLog:
    def __init__(self) -> None:
        self._entries: list[ActivityEntry] = []

    def add(self, tipo: str, mensaje: str) -> ActivityEntry:
        entry = ActivityEntry(datetime.now(MX_TZ), tipo, " ".join(mensaje.split()))
        self._entries.append(entry)
        return entry

    def clear(self) -> None:
        self._entries.clear()

    def all(self) -> list[ActivityEntry]:
        return list(self._entries)

    def to_text(self) -> str:
        return "\n".join(f"[{e.stamp}] [{e.tipo}] {e.mensaje}" for e in self._entries)

    def __len__(self) -> int:
        return len(self._entries)

    def __bool__(self) -> bool:  # un ActivityLog vacío sigue siendo "verdadero"
        return True
