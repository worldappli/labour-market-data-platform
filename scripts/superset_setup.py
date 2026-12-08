"""
Legt Datasets, Charts und das Dashboard "Arbeitsmarkt Deutschland" in Superset an.

Wiederholbar: vorhandene Objekte mit gleichem Namen werden aktualisiert bzw.
ersetzt, nicht dupliziert.

Voraussetzungen:
- Superset läuft (Standard: http://127.0.0.1:19000)
- In Superset existiert eine Datenbankverbindung zum DWH (Standardname:
  "Labour_Market_DWH", Host host.docker.internal:5483)
- Superset-Views sind angelegt (./scripts/run_pipeline.sh load)

Aufruf:
    SUPERSET_PASSWORD=... .venv/bin/python scripts/superset_setup.py

Umgebungsvariablen: SUPERSET_URL, SUPERSET_USER (admin), SUPERSET_PASSWORD,
SUPERSET_DB_NAME (Labour_Market_DWH).
"""
from __future__ import annotations

import json
import os
import sys

import requests

URL = os.environ.get("SUPERSET_URL", "http://127.0.0.1:19000").rstrip("/")
USER = os.environ.get("SUPERSET_USER", "admin")
PASSWORD = os.environ.get("SUPERSET_PASSWORD")
DB_NAME = os.environ.get("SUPERSET_DB_NAME", "Labour_Market_DWH")
SCHEMA = "data_mart"
DASHBOARD_TITLE = "Arbeitsmarkt Deutschland"
DASHBOARD_SLUG = "arbeitsmarkt-deutschland"


# ------------------------------------------------------------------
# API-Client
# ------------------------------------------------------------------
class Superset:
    def __init__(self) -> None:
        if not PASSWORD:
            sys.exit("SUPERSET_PASSWORD ist nicht gesetzt.")
        self.s = requests.Session()
        token = self.s.post(
            f"{URL}/api/v1/security/login",
            json={"username": USER, "password": PASSWORD, "provider": "db"},
            timeout=30,
        )
        token.raise_for_status()
        self.s.headers["Authorization"] = "Bearer " + token.json()["access_token"]
        self.s.headers["Referer"] = URL
        csrf = self.s.get(f"{URL}/api/v1/security/csrf_token/", timeout=30)
        csrf.raise_for_status()
        self.s.headers["X-CSRFToken"] = csrf.json()["result"]

    def call(self, method: str, path: str, **kwargs) -> dict:
        r = self.s.request(method, f"{URL}{path}", timeout=120, **kwargs)
        if not r.ok:
            raise RuntimeError(f"{method} {path} -> {r.status_code}: {r.text[:800]}")
        return r.json() if r.content else {}

    def find(self, resource: str, column: str, value: str) -> list[dict]:
        q = json.dumps(
            {"filters": [{"col": column, "opr": "eq", "value": value}], "page_size": 100}
        )
        return self.call("GET", f"/api/v1/{resource}/", params={"q": q})["result"]


# ------------------------------------------------------------------
# Bausteine für Chart-Parameter
# ------------------------------------------------------------------
def metric(agg: str, label: str, column: str = "indicator_value") -> dict:
    return {
        "expressionType": "SIMPLE",
        "column": {"column_name": column},
        "aggregate": agg,
        "label": label,
        "optionName": f"metric_{label}",
    }


def eq(column: str, value) -> dict:
    return {
        "clause": "WHERE",
        "expressionType": "SIMPLE",
        "subject": column,
        "operator": "==",
        "comparator": value,
    }


def in_(column: str, values: list) -> dict:
    return {
        "clause": "WHERE",
        "expressionType": "SIMPLE",
        "subject": column,
        "operator": "IN",
        "comparator": values,
    }


def sql_filter(expr: str) -> dict:
    return {"clause": "WHERE", "expressionType": "SQL", "sqlExpression": expr}


def time_filter(column: str, time_range: str = "No filter") -> dict:
    return {
        "clause": "WHERE",
        "expressionType": "SIMPLE",
        "subject": column,
        "operator": "TEMPORAL_RANGE",
        "comparator": time_range,
    }


# Eurostat-Gesamtwerte: keine Aufschlüsselung nach Bildung/Geschlecht.
EUROSTAT_TOTAL = [
    eq("source_code", "EUROSTAT"),
    eq("indicator_code", "EUROSTAT_UNEMPLOYMENT_RATE"),
    eq("isced11", "TOTAL"),
    eq("sex", "T"),
    eq("age", "Y15-74"),
]

ARBEITSLOSE = metric("SUM", "Arbeitslose")
QUOTE = metric("AVG", "Arbeitslosenquote (%)")

TIMESERIES_DEFAULTS = {
    "row_limit": 10000,
    "show_legend": True,
    "legendType": "scroll",
    "legendOrientation": "top",
    "rich_tooltip": True,
    "tooltipTimeFormat": "smart_date",
    "x_axis_time_format": "smart_date",
    "truncateXAxis": True,
    "zoomable": True,
    "markerEnabled": False,
    "order_desc": True,
}

DATASETS = {
    "ba_monthly": {"table": "vw_superset_ba_monthly"},
    "annual": {"table": "vw_superset_annual_indicators"},
    "geography": {"table": "vw_superset_geography"},
    "ba_monthly_land": {
        "table": "ba_monthly_bundesland",
        "sql": (
            "SELECT m.observation_date, m.year, m.month, m.indicator_code,\n"
            "       m.indicator_name, m.indicator_value, m.geography_name AS kreis,\n"
            "       m.nuts1_code, g.geography_name AS bundesland\n"
            "FROM data_mart.vw_superset_ba_monthly m\n"
            "JOIN data_mart.vw_superset_geography g\n"
            "  ON g.geography_code = m.nuts1_code\n"
            " AND g.geography_level = 'NUTS1'"
        ),
    },
    # Superset erlaubt keine Unterabfragen in Chart-Filtern, daher der
    # "letzte verfügbare Monat" als eigenes virtuelles Dataset.
    "ba_latest": {
        "table": "ba_kreise_letzter_monat",
        "sql": (
            "SELECT m.geography_name AS kreis, m.ags, m.observation_date,\n"
            "       m.indicator_code, m.indicator_name, m.indicator_value\n"
            "FROM data_mart.vw_superset_ba_monthly m\n"
            "WHERE m.observation_date = (\n"
            "    SELECT MAX(observation_date)\n"
            "    FROM data_mart.vw_superset_ba_monthly\n"
            "    WHERE indicator_code = 'BA_ARBEITSLOSE_MONTHLY')"
        ),
    },
}


def chart_specs(ds: dict[str, int]) -> list[dict]:
    """Chart-Definitionen. 'layout' = (Zeile, Breite in 12er-Raster, Höhe)."""
    return [
        {
            "name": "Arbeitslose Deutschland (aktueller Monat)",
            "dataset": "ba_monthly",
            "layout": (1, 4, 50),
            "params": {
                "viz_type": "big_number",
                "x_axis": "observation_date",
                "time_grain_sqla": "P1M",
                "metric": ARBEITSLOSE,
                "adhoc_filters": [
                    time_filter("observation_date"),
                    eq("indicator_code", "BA_ARBEITSLOSE_MONTHLY"),
                ],
                "show_trend_line": True,
                "start_y_axis_at_zero": False,
                "compare_lag": 12,
                "compare_suffix": "ggü. Vorjahresmonat",
                "y_axis_format": ",d",
                "time_format": "%m/%Y",
                "header_font_size": 0.4,
                "subheader_font_size": 0.15,
            },
            "check": {
                "columns": ["observation_date"],
                "metrics": [ARBEITSLOSE],
                "filters": [eq("indicator_code", "BA_ARBEITSLOSE_MONTHLY")],
            },
        },
        {
            "name": "Arbeitslose und Unterbeschäftigung (monatlich)",
            "dataset": "ba_monthly",
            "layout": (1, 8, 50),
            "params": {
                **TIMESERIES_DEFAULTS,
                "viz_type": "echarts_timeseries_line",
                "x_axis": "observation_date",
                "time_grain_sqla": "P1M",
                "metrics": [metric("SUM", "Personen")],
                "groupby": ["indicator_name"],
                "adhoc_filters": [time_filter("observation_date")],
                "y_axis_format": "SMART_NUMBER",
            },
            "check": {
                "columns": ["observation_date", "indicator_name"],
                "metrics": [metric("SUM", "Personen")],
                "filters": [],
            },
        },
        {
            "name": "Arbeitslose nach Bundesland (monatlich)",
            "dataset": "ba_monthly_land",
            "layout": (2, 8, 60),
            "params": {
                **TIMESERIES_DEFAULTS,
                "viz_type": "echarts_timeseries_line",
                "x_axis": "observation_date",
                "time_grain_sqla": "P1M",
                "metrics": [ARBEITSLOSE],
                "groupby": ["bundesland"],
                "adhoc_filters": [
                    time_filter("observation_date"),
                    eq("indicator_code", "BA_ARBEITSLOSE_MONTHLY"),
                ],
                "y_axis_format": "SMART_NUMBER",
                "legendOrientation": "right",
            },
            "check": {
                "columns": ["observation_date", "bundesland"],
                "metrics": [ARBEITSLOSE],
                "filters": [eq("indicator_code", "BA_ARBEITSLOSE_MONTHLY")],
            },
        },
        {
            "name": "Top 15 Kreise nach Arbeitslosen (aktueller Monat)",
            "dataset": "ba_latest",
            "layout": (2, 4, 60),
            "params": {
                "viz_type": "table",
                "query_mode": "aggregate",
                "groupby": ["kreis"],
                "metrics": [ARBEITSLOSE],
                "adhoc_filters": [
                    time_filter("observation_date"),
                    eq("indicator_code", "BA_ARBEITSLOSE_MONTHLY"),
                ],
                "timeseries_limit_metric": ARBEITSLOSE,
                "order_desc": True,
                "row_limit": 15,
                "server_page_length": 15,
                "show_cell_bars": True,
                "table_timestamp_format": "smart_date",
                "column_config": {"Arbeitslose": {"d3NumberFormat": ",d"}},
            },
            "check": {
                "columns": ["kreis"],
                "metrics": [ARBEITSLOSE],
                "filters": [eq("indicator_code", "BA_ARBEITSLOSE_MONTHLY")],
                "row_limit": 15,
            },
        },
        {
            "name": "Eurostat-Arbeitslosenquote nach Bundesland (jährlich)",
            "dataset": "annual",
            "layout": (3, 7, 60),
            "params": {
                **TIMESERIES_DEFAULTS,
                "viz_type": "echarts_timeseries_line",
                "x_axis": "period_start_date",
                "time_grain_sqla": "P1Y",
                "metrics": [QUOTE],
                "groupby": ["geography_name"],
                "adhoc_filters": [
                    time_filter("period_start_date"),
                    *EUROSTAT_TOTAL,
                    in_("geography_level", ["NUTS1", "COUNTRY"]),
                ],
                "y_axis_format": ".1f",
                "x_axis_time_format": "%Y",
                "tooltipTimeFormat": "%Y",
                "legendOrientation": "right",
            },
            "check": {
                "columns": ["period_start_date", "geography_name"],
                "metrics": [QUOTE],
                "filters": [*EUROSTAT_TOTAL, in_("geography_level", ["NUTS1", "COUNTRY"])],
            },
        },
        {
            "name": "Eurostat-Arbeitslosenquote: Bundesland × Jahr",
            "dataset": "annual",
            "layout": (3, 5, 60),
            "params": {
                "viz_type": "pivot_table_v2",
                "groupbyRows": ["geography_name"],
                "groupbyColumns": ["year"],
                "metrics": [QUOTE],
                "metricsLayout": "COLUMNS",
                "aggregateFunction": "Average",
                "valueFormat": ".1f",
                "adhoc_filters": [
                    *EUROSTAT_TOTAL,
                    eq("geography_level", "NUTS1"),
                    sql_filter("year >= 2016"),
                ],
                "row_limit": 10000,
                "colOrder": "key_a_to_z",
                "rowOrder": "key_a_to_z",
                "conditional_formatting": [],
            },
            "check": {
                "columns": ["geography_name", "year"],
                "metrics": [QUOTE],
                "filters": [*EUROSTAT_TOTAL, eq("geography_level", "NUTS1"),
                            sql_filter("year >= 2016")],
            },
        },
    ]


# ------------------------------------------------------------------
# Ablauf
# ------------------------------------------------------------------
def ensure_dataset(api: Superset, db_id: int, key: str, spec: dict) -> int:
    existing = [
        d for d in api.find("dataset", "table_name", spec["table"])
        if d["database"]["id"] == db_id
    ]
    if existing:
        ds_id = existing[0]["id"]
        if "sql" in spec:
            api.call("PUT", f"/api/v1/dataset/{ds_id}", json={"sql": spec["sql"]})
    else:
        body = {"database": db_id, "schema": SCHEMA, "table_name": spec["table"]}
        if "sql" in spec:
            body["sql"] = spec["sql"]
        ds_id = api.call("POST", "/api/v1/dataset/", json=body)["id"]
    # Spalten aus der Datenbank übernehmen (Datentypen, Zeitspalten).
    api.call("PUT", f"/api/v1/dataset/{ds_id}/refresh")
    print(f"Dataset   {spec['table']:<32} id={ds_id}")
    return ds_id


def check_chart_query(api: Superset, ds_id: int, check: dict) -> int:
    """Führt die Kernabfrage eines Charts aus, um SQL-Fehler früh zu erkennen."""
    body = {
        "datasource": {"id": ds_id, "type": "table"},
        "queries": [{
            "columns": check["columns"],
            "metrics": check["metrics"],
            "filters": [],
            "extras": {"where": " AND ".join(
                f["sqlExpression"] for f in check["filters"] if f["expressionType"] == "SQL"
            )},
            "row_limit": check.get("row_limit", 100000),
        }],
        "result_format": "json",
        "result_type": "full",
    }
    simple = [f for f in check["filters"] if f["expressionType"] == "SIMPLE"]
    body["queries"][0]["filters"] = [
        {"col": f["subject"], "op": f["operator"], "val": f["comparator"]} for f in simple
    ]
    result = api.call("POST", "/api/v1/chart/data", json=body)["result"][0]
    if result.get("error"):
        raise RuntimeError(result["error"])
    return result["rowcount"]


def build_position(charts: list[tuple[int, dict]]) -> dict:
    pos: dict = {
        "DASHBOARD_VERSION_KEY": "v2",
        "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["GRID_ID"]},
        "GRID_ID": {"type": "GRID", "id": "GRID_ID", "children": [], "parents": ["ROOT_ID"]},
        "HEADER_ID": {"id": "HEADER_ID", "type": "HEADER", "meta": {"text": DASHBOARD_TITLE}},
    }
    rows: dict[int, list] = {}
    for chart_id, spec in charts:
        rows.setdefault(spec["layout"][0], []).append((chart_id, spec))
    for row_no in sorted(rows):
        row_id = f"ROW-{row_no}"
        pos["GRID_ID"]["children"].append(row_id)
        pos[row_id] = {
            "type": "ROW", "id": row_id, "children": [],
            "parents": ["ROOT_ID", "GRID_ID"],
            "meta": {"background": "BACKGROUND_TRANSPARENT"},
        }
        for chart_id, spec in rows[row_no]:
            cid = f"CHART-{chart_id}"
            pos[row_id]["children"].append(cid)
            _, width, height = spec["layout"]
            pos[cid] = {
                "type": "CHART", "id": cid, "children": [],
                "parents": ["ROOT_ID", "GRID_ID", row_id],
                "meta": {"chartId": chart_id, "width": width, "height": height,
                         "sliceName": spec["name"]},
            }
    return pos


def main() -> None:
    api = Superset()

    dbs = api.find("database", "database_name", DB_NAME)
    if not dbs:
        sys.exit(f"Datenbankverbindung '{DB_NAME}' nicht gefunden.")
    db_id = dbs[0]["id"]
    print(f"Datenbank {DB_NAME} id={db_id}")

    ds = {key: ensure_dataset(api, db_id, key, spec) for key, spec in DATASETS.items()}

    # Dashboard anlegen bzw. wiederverwenden
    dash = api.find("dashboard", "slug", DASHBOARD_SLUG)
    if dash:
        dash_id = dash[0]["id"]
    else:
        dash_id = api.call("POST", "/api/v1/dashboard/", json={
            "dashboard_title": DASHBOARD_TITLE, "slug": DASHBOARD_SLUG,
        })["id"]

    created: list[tuple[int, dict]] = []
    for spec in chart_specs(ds):
        ds_id = ds[spec["dataset"]]
        rows = check_chart_query(api, ds_id, spec["check"])
        params = {**spec["params"], "datasource": f"{ds_id}__table"}
        body = {
            "slice_name": spec["name"],
            "viz_type": params["viz_type"],
            "datasource_id": ds_id,
            "datasource_type": "table",
            "params": json.dumps(params),
            "dashboards": [dash_id],
        }
        existing = api.find("chart", "slice_name", spec["name"])
        if existing:
            chart_id = existing[0]["id"]
            api.call("PUT", f"/api/v1/chart/{chart_id}", json=body)
        else:
            chart_id = api.call("POST", "/api/v1/chart/", json=body)["id"]
        print(f"Chart     {spec['name']:<55} id={chart_id} ({rows} Zeilen)")
        created.append((chart_id, spec))

    api.call("PUT", f"/api/v1/dashboard/{dash_id}", json={
        "dashboard_title": DASHBOARD_TITLE,
        "slug": DASHBOARD_SLUG,
        "position_json": json.dumps(build_position(created)),
        "json_metadata": json.dumps({
            "color_scheme": "supersetColors",
            "refresh_frequency": 0,
            "native_filter_configuration": [],
            "timed_refresh_immune_slices": [],
            "expanded_slices": {},
            "label_colors": {},
            "shared_label_colors": [],
            "cross_filters_enabled": True,
        }),
        "published": True,
    })
    print(f"\nDashboard: {URL}/superset/dashboard/{DASHBOARD_SLUG}/")


if __name__ == "__main__":
    main()
