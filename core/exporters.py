"""Exportación de resultados a JSON y CSV (a texto o a archivo)."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path


def results_to_json(results: dict[str, list[dict]], url: str = "") -> str:
    return json.dumps({"url": url, "resultados": results}, ensure_ascii=False, indent=2)


def _flat(value) -> str:
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return "" if value is None else str(value)


def results_to_csv(results: dict[str, list[dict]]) -> str:
    """Un solo CSV con columna "elemento"; las columnas son la unión de todas las claves."""
    columns: list[str] = []
    for records in results.values():
        for rec in records:
            for k in rec:
                if k not in columns:
                    columns.append(k)
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["elemento"] + columns)
    for elemento, records in results.items():
        for rec in records:
            writer.writerow([elemento] + [_flat(rec.get(c)) for c in columns])
    return buf.getvalue()


def export_json(path: str | Path, results: dict[str, list[dict]], url: str = "") -> None:
    Path(path).write_text(results_to_json(results, url), encoding="utf-8")


def export_csv(path: str | Path, results: dict[str, list[dict]]) -> None:
    # utf-8-sig: Excel abre bien los acentos
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        fh.write(results_to_csv(results))
