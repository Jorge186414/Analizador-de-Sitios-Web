"""Capa de pandas del proyecto: limpieza opcional de los datos extraídos y escritura tabular (CSV/Excel).

ÚNICO módulo que importa pandas (y openpyxl): el resto de la aplicación no depende de ellos.
Todo se importa de forma diferida, así que sin pandas la aplicación sigue funcionando
(la limpieza se omite, el CSV usa el módulo estándar y Excel avisa qué instalar).

Limpieza: se aplica sobre el resultado final de la extracción (después de recorrer las páginas), con las
opciones que el usuario marcó en `ExtractionOptions.clean`. Cada tipo de elemento se convierte en
un DataFrame, se limpia y se devuelve como lista de registros.

pandas se importa solo al limpiar: sin él, la aplicación sigue funcionando y la limpieza se omite.
"""
from __future__ import annotations

import io
import json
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


# ------------------------------------------------------------------ escritura tabular (CSV / Excel)
class ExportUnavailable(RuntimeError):
    """Falta una dependencia opcional (pandas / openpyxl) para este formato."""


_EXCEL_CELL_LIMIT = 32767
_ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def flat(value) -> str:
    """Valor como texto de celda: listas/dict como JSON, None y NaN como vacío."""
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    if value is None or (isinstance(value, float) and value != value):
        return ""
    return str(value)


def columns_of(results: dict[str, list[dict]]) -> list[str]:
    """Unión de las claves de todos los registros, en orden de aparición."""
    cols: list[str] = []
    for records in results.values():
        for rec in records:
            for k in rec:
                if k not in cols:
                    cols.append(k)
    return cols


def _frame(records: list[dict], columns: list[str], pd):
    """DataFrame de celdas: números tal cual, lo demás como texto."""
    rows = [{c: (rec[c] if isinstance(rec.get(c), (int, float)) and not isinstance(rec.get(c), bool)
                 else flat(rec.get(c))) for c in columns} for rec in records]
    return pd.DataFrame(rows, columns=columns, dtype=object)


def csv_text(results: dict[str, list[dict]]) -> str:
    """Un solo CSV con columna «elemento» (requiere pandas; lanza ImportError si falta)."""
    import pandas as pd

    columns = columns_of(results)
    frames = []
    for elemento, records in results.items():
        df = _frame(records, columns, pd)
        df.insert(0, "elemento", elemento)
        frames.append(df)
    out = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["elemento"] + columns)
    return out.to_csv(index=False, lineterminator="\r\n")


def sheet_names(keys: list[str]) -> list[str]:
    """Nombres de hoja válidos en Excel: máx. 31 caracteres, sin []:*?/\\ y sin repetir."""
    used = {"resumen"}
    names = []
    for key in keys:
        base = re.sub(r"[\[\]:*?/\\]", "_", key).strip("' ")[:31] or "hoja"
        name, n = base, 2
        while name.lower() in used:
            suffix = f"_{n}"
            name = base[:31 - len(suffix)] + suffix
            n += 1
        used.add(name.lower())
        names.append(name)
    return names


def xlsx_bytes(results: dict[str, list[dict]], url: str = "") -> bytes:
    """Libro de Excel: una hoja «Resumen» y una hoja por tipo de elemento."""
    try:
        import openpyxl
        import pandas as pd
    except ImportError as exc:
        raise ExportUnavailable("Para exportar a Excel instala pandas y openpyxl: "
                                "pip install pandas openpyxl") from exc

    def clean_cell(v):
        if isinstance(v, str):
            return _ILLEGAL_XML.sub("", v)[:_EXCEL_CELL_LIMIT]
        return v

    buf = io.BytesIO()
    names = sheet_names(list(results))
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        resumen = pd.DataFrame(
            [{"Elemento": k, "Hoja": n, "Registros": len(v)} for (k, v), n in zip(results.items(), names)],
            columns=["Elemento", "Hoja", "Registros"])
        resumen.to_excel(writer, sheet_name="Resumen", index=False, startrow=2)
        writer.sheets["Resumen"]["A1"] = f"Resultados de la extracción: {url}" if url else "Resultados de la extracción"
        for (key, records), name in zip(results.items(), names):
            cols = columns_of({key: records}) or ["(sin registros)"]
            df = _frame(records, cols, pd) if records else pd.DataFrame(columns=cols)
            df = df.map(clean_cell) if hasattr(df, "map") else df.applymap(clean_cell)
            df.to_excel(writer, sheet_name=name, index=False)
        for ws in writer.book.worksheets:
            header_row = 3 if ws.title == "Resumen" else 1
            ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
            for cell in ws[header_row]:
                cell.font = openpyxl.styles.Font(bold=True)
            for col in ws.columns:
                width = max((len(str(c.value)) for c in col[header_row - 1:] if c.value is not None), default=8)
                ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 10), 60)
    return buf.getvalue()
