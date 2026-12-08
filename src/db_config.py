"""
Zentrale Datenbank-Konfiguration für alle Python-Skripte.

Reihenfolge der Quellen:
1. Umgebungsvariablen (z. B. in Airflow gesetzt)
2. .env im Projektstamm (gleiche Datei wie für docker compose)
3. Defaults für Host/Port (lokaler Docker-Container)

Ein UTF-8-BOM am Dateianfang der .env wird toleriert.
"""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = PROJECT_ROOT / ".env"

DEFAULTS = {
    "DW_HOST": "127.0.0.1",
    "DW_PORT": "5483",
}


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def get_db_config() -> dict:
    file_values = _read_env_file(ENV_FILE)

    def get(name: str) -> str:
        value = os.environ.get(name) or file_values.get(name) or DEFAULTS.get(name)
        if not value:
            raise RuntimeError(
                f"Variable {name} fehlt (weder Umgebung noch {ENV_FILE})."
            )
        return value

    return {
        "host": get("DW_HOST"),
        "port": int(get("DW_PORT")),
        "dbname": get("DW_DATABASE"),
        "user": get("DW_USER"),
        "password": get("DW_PASSWORD"),
    }
