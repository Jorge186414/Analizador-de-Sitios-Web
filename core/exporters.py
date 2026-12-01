"""Exportación de resultados a JSON, CSV y Excel (a texto, bytes o archivo).

Este módulo NO usa pandas directamente: el CSV y el Excel los escribe `core/cleaning.py`
(la capa de pandas). Si pandas no está instalado, el CSV se genera con el módulo `csv` estándar
y la exportación a Excel lanza `ExportUnavailable` con un mensaje claro.
"""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from urllib.parse import urlparse

from .cleaning import ExportUnavailable, columns_of, csv_text, flat, xlsx_bytes

__all__ = ["ExportUnavailable", "export_filename", "XLSX_MIME", "results_to_json", "results_to_csv", "results_to_xlsx",
           "export_json", "export_csv", "export_xlsx"]

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def export_filename(url: str, ext: str) -> str:
    """Nombre del archivo exportado: «extraccion_<sitio>.<ext>» (sin importar el formato).

    <sitio> es el dominio sin «www.» y con los puntos como guion bajo (https://www.ejemplo.com/x
    -> extraccion_ejemplo_com.csv). Si no se puede deducir, se usa «sitio».
    """
    host = (urlparse(url if "//" in url else f"//{url}").hostname or "").lower()
    host = re.sub(r"^www\d*\.", "", host)
    name = re.sub(r"[^a-z0-9]+", "_", host).strip("_") or "sitio"
    return f"extraccion_{name}.{ext.lstrip('.')}"


def results_to_json(results: dict[str, list[dict]], url: str = "") -> str:
    return json.dumps({"url": url, "resultados": results}, ensure_ascii=False, indent=2)


def results_to_csv(results: dict[str, list[dict]]) -> str:
    """Un solo CSV con columna "elemento"; las columnas son la unión de todas las claves."""
    try:
        return csv_text(results)
    except ImportError:  # sin pandas: mismo resultado con el módulo estándar
        columns = columns_of(results)
        buf = io.StringIO(newline="")
        writer = csv.writer(buf)
        writer.writerow(["elemento"] + columns)
        for elemento, records in results.items():
            for rec in records:
                writer.writerow([elemento] + [flat(rec.get(c)) for c in columns])
        return buf.getvalue()


def results_to_xlsx(results: dict[str, list[dict]], url: str = "") -> bytes:
    """Libro de Excel (hoja «Resumen» + una hoja por tipo de elemento)."""
    return xlsx_bytes(results, url)


def export_json(path: str | Path, results: dict[str, list[dict]], url: str = "") -> None:
    Path(path).write_text(results_to_json(results, url), encoding="utf-8")


def export_csv(path: str | Path, results: dict[str, list[dict]]) -> None:
    # utf-8-sig: Excel abre bien los acentos
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        fh.write(results_to_csv(results))


def export_xlsx(path: str | Path, results: dict[str, list[dict]], url: str = "") -> None:
    Path(path).write_bytes(results_to_xlsx(results, url))
