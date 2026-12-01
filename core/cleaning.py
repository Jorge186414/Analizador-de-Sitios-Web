"""Limpieza opcional de los datos extraídos, con pandas.

Se aplica sobre el resultado final de la extracción (después de recorrer las páginas), con las
opciones que el usuario marcó en `ExtractionOptions.clean`. Cada tipo de elemento se convierte en
un DataFrame, se limpia y se devuelve como lista de registros.

pandas se importa solo al limpiar: sin él, la aplicación sigue funcionando y la limpieza se omite.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .extractor import ORDER_FIELDS, record_signature

# clave -> descripción (la usan ambas interfaces)
CLEANING_CATALOG: dict[str, str] = {
    "trim": "Recortar espacios y normalizar saltos de línea",
    "drop_empty_rows": "Quitar registros vacíos",
    "drop_empty_cols": "Quitar columnas vacías",
    "numbers": "Convertir textos numéricos a números",
    "dedupe": "Quitar repetidos que aparezcan tras la limpieza",
}

_NUMBER = re.compile(r"^-?(0|[1-9]\d*)(\.\d+)?$")  # sin ceros a la izquierda (códigos como «007» no se tocan)


def pandas_available() -> bool:
    try:
        import pandas  # noqa: F401
    except ImportError:
        return False
    return True


@dataclass
class CleaningReport:
    """Qué cambió la limpieza (para el registro y la bitácora)."""
    values_trimmed: int = 0
    empty_rows: int = 0
    empty_cols: int = 0
    numbers: int = 0
    duplicates: int = 0
    skipped: str = ""          # motivo si no se pudo limpiar
    details: list[str] = field(default_factory=list)

    def summary(self) -> str:
        if self.skipped:
            return f"se omitió ({self.skipped})"
        parts = [f"{self.values_trimmed} valor(es) normalizado(s)", f"{self.empty_rows} registro(s) vacío(s) quitado(s)",
                 f"{self.empty_cols} columna(s) vacía(s) quitada(s)", f"{self.numbers} valor(es) convertido(s) a número",
                 f"{self.duplicates} repetido(s) quitado(s)"]
        return "; ".join(parts)


def _is_empty(v) -> bool:
    if v is None or (isinstance(v, float) and v != v):   # None o NaN
        return True
    if isinstance(v, str):
        return not v.strip()
    if isinstance(v, (list, tuple, dict, set)):
        return len(v) == 0
    return False


def _trim(v):
    """Quita espacios en los extremos, colapsa espacios y saltos de línea repetidos."""
    if isinstance(v, str):
        return re.sub(r"\s+", " ", v.replace("\xa0", " ")).strip()
    return v


def _to_number(v):
    if isinstance(v, str) and _NUMBER.match(v.strip()):
        s = v.strip()
        return float(s) if "." in s else int(s)
    return v


# Campos que describen el elemento (dónde está, cómo se marcó), no su contenido: un registro que solo
# tiene esto se considera vacío
STRUCTURAL = {"padre", "tag", "nivel", "clase", "id", "total_filas", "total_items", "lazy", "async",
              "defer", "target", "rel", "method"}


def _meta(col: str) -> bool:
    """Columnas de numeración o metadatos de la extracción: no cuentan como datos."""
    return col in ORDER_FIELDS


def clean_results(results: dict[str, list[dict]], options: list[str]) -> tuple[dict[str, list[dict]], CleaningReport]:
    """Devuelve (resultados limpios, informe). No modifica `results`."""
    report = CleaningReport()
    options = [o for o in options if o in CLEANING_CATALOG]
    if not options:
        return results, report
    try:
        import pandas as pd
    except ImportError:
        report.skipped = "pandas no está instalado"
        return results, report

    cell_map = (lambda df, f: df.map(f)) if hasattr(pd.DataFrame, "map") else (lambda df, f: df.applymap(f))
    cleaned: dict[str, list[dict]] = {}
    for key, records in results.items():
        if not records:
            cleaned[key] = []
            continue
        df = pd.DataFrame(records, dtype=object)
        original = [dict(r) for r in records]                       # alineados con df.index
        df = df.astype(object).where(df.notna(), None)

        if "trim" in options:
            before = df.copy()
            df = cell_map(df, _trim).astype(object)   # object: que pandas no cambie los tipos
            report.values_trimmed += int(sum(
                1 for c in df.columns for a, b in zip(before[c], df[c]) if isinstance(a, str) and a != b))

        data_cols = [c for c in df.columns if not _meta(c) and c not in STRUCTURAL]
        if "drop_empty_rows" in options and data_cols:
            empty = df[data_cols].map(_is_empty) if hasattr(pd.DataFrame, "map") else df[data_cols].applymap(_is_empty)
            mask = empty.all(axis=1)
            report.empty_rows += int(mask.sum())
            df = df[~mask]

        if "drop_empty_cols" in options:
            keep = [c for c in df.columns if _meta(c) or not all(_is_empty(v) for v in df[c])]
            report.empty_cols += len(df.columns) - len(keep)
            df = df[keep]

        if "numbers" in options:
            for c in df.columns:
                if _meta(c):
                    continue
                values = [v for v in df[c] if not _is_empty(v)]
                if values and all(isinstance(v, str) and _NUMBER.match(v.strip()) for v in values):
                    report.numbers += len(values)
                    df[c] = pd.Series([_to_number(v) for v in df[c]], index=df.index, dtype=object)

        # De vuelta a registros: solo las claves que ya tenía cada registro y no se quitaron
        records_out: list[dict] = []
        for idx, row in zip(df.index, df.to_dict("records")):
            rec = {k: (None if _is_empty(row[k]) and not isinstance(row[k], (str, list, tuple, dict, set)) else row[k])
                   for k in original[idx] if k in row}
            records_out.append(rec)

        if "dedupe" in options:
            seen: set[str] = set()
            unique: list[dict] = []
            for rec in records_out:
                sig = record_signature(rec)
                if sig in seen:
                    report.duplicates += 1
                    continue
                seen.add(sig)
                unique.append(rec)
            records_out = unique
        cleaned[key] = records_out
    return cleaned, report
