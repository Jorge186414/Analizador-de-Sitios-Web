"""Comparación entre dos análisis del mismo sitio (el guardado y uno nuevo)."""
from __future__ import annotations

from dataclasses import dataclass, field

from .models import METHOD_LABELS, AnalysisReport


def _num(n: int | None) -> str:
    return "sin dato" if n is None else f"{n:,}".replace(",", " ")


def _methods(rep: AnalysisReport) -> str:
    return " y ".join(METHOD_LABELS[m].split(" (")[0] for m in rep.extraction_methods)


def _pagination(rep: AnalysisReport) -> str:
    if not rep.pagination_checked and rep.pagination is None:
        return "no revisada"
    return rep.pagination.label if rep.pagination is not None else "sin paginación"


def _official(rep: AnalysisReport) -> dict[str, str]:
    """Vías verificadas de datos (API o feed): {url: tipo}."""
    return {s.url: s.kind for s in rep.official_sources if s.verified and s.category in ("api", "feed")}


@dataclass
class Comparison:
    """Diferencias entre dos análisis del mismo sitio."""
    old_stamp: str = ""
    changed: list[tuple[str, str, str]] = field(default_factory=list)   # (campo, antes, ahora)
    same: list[str] = field(default_factory=list)                        # campos sin cambios
    appeared: list[tuple[str, str]] = field(default_factory=list)       # mecanismos nuevos (categoría, nombre)
    gone: list[tuple[str, str]] = field(default_factory=list)           # mecanismos que ya no se detectan
    sources_new: list[tuple[str, str]] = field(default_factory=list)    # vías oficiales nuevas (tipo, url)
    sources_gone: list[tuple[str, str]] = field(default_factory=list)   # vías que dejaron de responder

    @property
    def total(self) -> int:
        return (len(self.changed) + len(self.appeared) + len(self.gone)
                + len(self.sources_new) + len(self.sources_gone))

    def to_text(self) -> str:
        head = "COMPARACIÓN CON EL ANÁLISIS ANTERIOR" + (f" ({self.old_stamp})" if self.old_stamp else "")
        lines = [head, "=" * len(head)]
        if self.total == 0:
            lines.append("Sin cambios: el sitio se ve igual que en el análisis anterior.")
        else:
            lines.append(f"Diferencias encontradas: {self.total}")
        if self.changed:
            lines += ["", "Cambios:"]
            lines += [f"  * {label}: {a}  ->  {b}" for label, a, b in self.changed]
        if self.appeared or self.gone:
            lines += ["", "Mecanismos de carga:"]
            lines += [f"  + Nuevo: [{c}] {n}" for c, n in self.appeared]
            lines += [f"  - Ya no se detecta: [{c}] {n}" for c, n in self.gone]
        if self.sources_new or self.sources_gone:
            lines += ["", "Vías oficiales verificadas (API/feed):"]
            lines += [f"  + Nueva: {k} - {u}" for k, u in self.sources_new]
            lines += [f"  - Ya no responde: {k} - {u}" for k, u in self.sources_gone]
        if self.same:
            lines += ["", "Sin cambios en: " + ", ".join(self.same)]
        return "\n".join(lines)


def diff_reports(old: AnalysisReport, new: AnalysisReport, old_stamp: str = "") -> Comparison:
    rows: list[tuple[str, str, str]] = []

    def add(label: str, before, after) -> None:
        rows.append((label, str(before), str(after)))

    add("Tipo de sitio", old.site_type or "sin determinar", new.site_type or "sin determinar")
    add("Extracción disponible", _methods(old), _methods(new))
    add("Inicio de sesión", "sí" if old.login_detected else "no", "sí" if new.login_detected else "no")
    add("Código HTTP", old.status_code or "sin dato", new.status_code or "sin dato")
    add("Texto visible (HTML inicial)", _num(old.static_text_len), _num(new.static_text_len))
    add("Texto visible (renderizado)", _num(old.rendered_text_len), _num(new.rendered_text_len))
    add("Nodos del DOM (renderizado)", _num(old.rendered_node_count), _num(new.rendered_node_count))
    add("Paginación", _pagination(old), _pagination(new))

    old_f = {(f.category, f.name) for f in old.findings}
    new_f = {(f.category, f.name) for f in new.findings}
    old_o, new_o = _official(old), _official(new)
    return Comparison(
        old_stamp=old_stamp,
        changed=[r for r in rows if r[1] != r[2]],
        same=[r[0] for r in rows if r[1] == r[2]],
        appeared=sorted(new_f - old_f), gone=sorted(old_f - new_f),
        sources_new=[(new_o[u], u) for u in sorted(set(new_o) - set(old_o))],
        sources_gone=[(old_o[u], u) for u in sorted(set(old_o) - set(new_o))],
    )


def compare_reports(old: AnalysisReport, new: AnalysisReport, old_stamp: str = "") -> tuple[str, int]:
    """Devuelve (texto de la comparación, cantidad de diferencias)."""
    cmp = diff_reports(old, new, old_stamp)
    return cmp.to_text(), cmp.total
