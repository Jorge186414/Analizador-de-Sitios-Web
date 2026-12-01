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

    def add(self, report: AnalysisReport) -> HistoryEntry:
        entry = HistoryEntry(self._next_id, datetime.now(MX_TZ), report.url, report)
        self._next_id += 1
        self._entries.append(entry)
        return entry

    def get(self, entry_id: int) -> HistoryEntry | None:
        return next((e for e in self._entries if e.id == entry_id), None)

    def remove(self, entry_id: int) -> None:
        self._entries = [e for e in self._entries if e.id != entry_id]

    def clear(self) -> None:
        self._entries.clear()

    def all(self) -> list[HistoryEntry]:
        return list(self._entries)

    def __len__(self) -> int:
        return len(self._entries)
