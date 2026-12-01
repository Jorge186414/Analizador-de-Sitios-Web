"""Historial de análisis en memoria (se pierde al cerrar el programa)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .activity_log import MX_TZ
from .models import AnalysisReport


@dataclass
class HistoryEntry:
    id: int
    timestamp: datetime
    url: str
    report: AnalysisReport
    typed_url: str = ""   # URL escrita por el usuario (puede diferir de la final si hubo redirección o login)

    @property
    def stamp(self) -> str:
        return self.timestamp.strftime("%Y-%m-%d %H:%M:%S")

    @property
    def site_type_label(self) -> str:
        """Dinámico / Estático (vacío si el análisis no lo determinó)."""
        return self.report.site_type.capitalize() if self.report.site_type else "-"

    @property
    def rendering(self) -> str:
        """Tipo de renderizado detectado (CSR, SSR, estático...)."""
        for f in self.report.findings:
            if f.category == "Renderizado" and any(
                    k in f.name for k in ("CSR", "SSR", "estático")):
                return f.name.split(" (")[0]
        return "-"

    @property
    def frameworks(self) -> str:
        names = [f.name for f in self.report.findings if f.category == "Framework"]
        return ", ".join(names) if names else "-"


class AnalysisHistory:
    def __init__(self) -> None:
        self._entries: list[HistoryEntry] = []
        self._next_id = 1

    def add(self, report: AnalysisReport, typed_url: str = "") -> HistoryEntry:
        entry = HistoryEntry(self._next_id, datetime.now(MX_TZ), report.url, report, typed_url)
        self._next_id += 1
        self._entries.append(entry)
        return entry

    def get(self, entry_id: int) -> HistoryEntry | None:
        return next((e for e in self._entries if e.id == entry_id), None)

    def latest_for(self, url: str, norm=lambda u: u.strip().rstrip("/").lower()) -> HistoryEntry | None:
        """Análisis guardado más reciente de esta URL (la escrita o la final), o None."""
        wanted = norm(url)
        if not wanted:
            return None
        for e in reversed(self._entries):
            if wanted in (norm(e.url), norm(e.typed_url)):
                return e
        return None

    def remove(self, entry_id: int) -> None:
        self._entries = [e for e in self._entries if e.id != entry_id]

    def clear(self) -> None:
        self._entries.clear()

    def all(self) -> list[HistoryEntry]:
        return list(self._entries)

    def __len__(self) -> int:
        return len(self._entries)
