"""Exportación de resultados a JSON, CSV y Excel (a texto, bytes o archivo).

CSV y Excel usan pandas; si no está instalado, el CSV se genera con el módulo `csv` estándar y
la exportación a Excel avisa con un mensaje claro.
"""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_EXCEL_CELL_LIMIT = 32767
_ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class ExportUnavailable(RuntimeError):
    """Falta una dependencia opcional (pandas / openpyxl) para este formato."""


def results_to_json(results: dict[str, list[dict]], url: str = "") -> str:
    return json.dumps({"url": url, "resultados": results}, ensure_ascii=False, indent=2)


def _flat(value) -> str:
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    if value is None or (isinstance(value, float) and value != value):
        return ""
    return str(value)


def _columns(results: dict[str, list[dict]]) -> list[str]:
    cols: list[str] = []
    for records in results.values():
        for rec in records:
            for k in rec:
                if k not in cols:
                    cols.append(k)
    return cols


def _frame(records: list[dict], columns: list[str], pd):
    """DataFrame de texto: listas/dict como JSON, números tal cual, vacíos como ''."""
    rows = [{c: (rec[c] if isinstance(rec.get(c), (int, float)) and not isinstance(rec.get(c), bool)
                 else _flat(rec.get(c))) for c in columns} for rec in records]
    return pd.DataFrame(rows, columns=columns, dtype=object)


def results_to_csv(results: dict[str, list[dict]]) -> str:
    """Un solo CSV con columna "elemento"; las columnas son la unión de todas las claves."""
    columns = _columns(results)
    try:
        import pandas as pd
    except ImportError:
        buf = io.StringIO(newline="")
        writer = csv.writer(buf)
        writer.writerow(["elemento"] + columns)
        for elemento, records in results.items():
            for rec in records:
                writer.writerow([elemento] + [_flat(rec.get(c)) for c in columns])
        return buf.getvalue()

    frames = []
    for elemento, records in results.items():
        df = _frame(records, columns, pd)
        df.insert(0, "elemento", elemento)
        frames.append(df)
    out = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["elemento"] + columns)
    return out.to_csv(index=False, lineterminator="\r\n")


def _sheet_names(keys: list[str]) -> list[str]:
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


def results_to_xlsx(results: dict[str, list[dict]], url: str = "") -> bytes:
    """Libro de Excel: una hoja «Resumen» y una hoja por tipo de elemento."""
    try:
        import pandas as pd
        import openpyxl  # noqa: F401
    except ImportError as exc:
        raise ExportUnavailable("Para exportar a Excel instala pandas y openpyxl: "
                                "pip install pandas openpyxl") from exc

    def clean_cell(v):
        if isinstance(v, str):
            return _ILLEGAL_XML.sub("", v)[:_EXCEL_CELL_LIMIT]
        return v

    buf = io.BytesIO()
    names = _sheet_names(list(results))
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        resumen = pd.DataFrame(
            [{"Elemento": k, "Hoja": n, "Registros": len(v)} for (k, v), n in zip(results.items(), names)],
            columns=["Elemento", "Hoja", "Registros"])
        resumen.to_excel(writer, sheet_name="Resumen", index=False, startrow=2)
        writer.sheets["Resumen"]["A1"] = f"Resultados de la extracción: {url}" if url else "Resultados de la extracción"
        for (key, records), name in zip(results.items(), names):
            cols = _columns({key: records}) or ["(sin registros)"]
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


def export_json(path: str | Path, results: dict[str, list[dict]], url: str = "") -> None:
    Path(path).write_text(results_to_json(results, url), encoding="utf-8")


def export_csv(path: str | Path, results: dict[str, list[dict]]) -> None:
    # utf-8-sig: Excel abre bien los acentos
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        fh.write(results_to_csv(results))


def export_xlsx(path: str | Path, results: dict[str, list[dict]], url: str = "") -> None:
    Path(path).write_bytes(results_to_xlsx(results, url))
