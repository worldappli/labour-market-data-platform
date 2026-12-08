# Change Log

Alle Änderungen zur Inbetriebnahme der Datenbewirtschaftung (lokale Umgebung, ohne Airflow).

## [Unreleased] – 2026-12-06

### Ausgangslage

- PostgreSQL-Container `datawarehouse-postgres` läuft (Port 5483), Datenbank `labour_market_dw` ist leer.
- Es gibt keinen durchgängigen Startbefehl. Der Airflow-DAG legt weder Schemas noch Geo-Mapping, Business Vault oder Superset-Views an.
- Python-Abhängigkeiten sind nicht installiert. Rohdaten (`data/raw/`) fehlen.

### Hinzugefügt

| Datei | Beschreibung |
|---|---|
| `scripts/run_pipeline.sh` | Startskript für die gesamte Bewirtschaftung mit den Phasen `extract`, `transform`, `qc`, `reference`, `load` und dem optionalen `geography`. Es führt alle SQL-Skripte in der richtigen Abhängigkeitsreihenfolge per `psql -v ON_ERROR_STOP=1` im Container aus, bricht beim ersten Fehler ab und zeigt am Ende den Ladestand des Data Mart. |
| `src/db_config.py` | Zentrale DB-Konfiguration aus Umgebungsvariablen bzw. `.env` (BOM-tolerant). Defaults sind `DW_HOST=127.0.0.1` und `DW_PORT=5483`. |
| `src/postgres/staging/staging_geo_mapping_update.sql` | Zweiter Teil des Geo-Mappings, herausgelöst aus `staging_ba_eurostat_mapping.sql` (siehe unten). |
| `src/postgres/data_mart/view_superset_map.sql` | Superset-Karten-View `vw_superset_geography_map`, herausgelöst aus `view_superset.sql` (siehe unten). |
| `CHANGELOG.md` | Dieses Dokument. |

### Geändert

#### Python

- **`src/extract/ba_api_ingest.py`** (Fehlerbehebung, wird vom DAG verwendet)
  - Die Schleife lief über die **Spaltennamen** des DataFrames (`kreis_name`, `ba_id`, `ags`) statt über die Kreise. Ergebnis war: 0 Dateien, 3 API-Fehler (HTTP 501). Jetzt iteriert sie über `KREISE["kreis_name"]`, und alle 401 Kreise werden geladen.
  - Pfade sind jetzt absolut über `PROJECT_ROOT` statt relativ zum Arbeitsverzeichnis.
  - `kreise_ba.csv` wird mit `encoding="utf-8-sig"` gelesen, weil die Datei ein BOM enthält.
  - Netzwerkfehler (`requests.RequestException`, z. B. Timeouts) brechen den Lauf nicht mehr ab, sondern werden als Fehler gezählt.
- **`src/transform/nuts_transform.py`, `src/transform/nuts3_lau_transform.py`**
  - Eurostat-Platzhaltercodes (`DEXXX` = nicht zugeordnete Fläche, `DEZZZ` = Extra-Regio) werden ausgefiltert. Die Datei `EU-27-LAU-2024-NUTS-2024.xlsx` enthält `DEXXX` (LAU 13000999). Dadurch scheiterte die Prüfung „400 NUTS3“ mit 401.
- **`src/transform/load_geography_to_postgres.py`, `src/transform/check_geography_mapping.py`**
  - Die fest codierten Zugangsdaten (`dataengineer`/`datawarehouse`) passten nicht zur `.env`. Sie sind durch `get_db_config()` aus `src/db_config.py` ersetzt.

#### SQL

- **`src/postgres/staging/staging_nuts_eurostat.sql`**
  - `nuts_transform.py` liefert 9 Spalten, das `COPY` erwartete 7. Die Spalten `nuts3_lau_names_national` und `nuts3_lau_names_latin` sind jetzt per `ALTER TABLE … ADD COLUMN IF NOT EXISTS` ergänzt und im `COPY` enthalten.
  - `TRUNCATE` vor dem `COPY` sorgt für Wiederholbarkeit (vorher Primärschlüsselverletzung beim zweiten Lauf).
  - Die Diagnoseabfrage `SELECT * … ORDER BY` (454 Zeilen Ausgabe) ist entfernt. Die Zählung je NUTS-Ebene bleibt erhalten.
- **`src/postgres/staging/staging.nuts3_lau.sql`**
  - Neu ist `CREATE SCHEMA IF NOT EXISTS staging`. Ein `TRUNCATE` vor dem `COPY` sorgt für Wiederholbarkeit.
- **`src/postgres/staging/staging_ba_eurostat_mapping.sql`**
  - Die Datei enthielt eine zirkuläre Abhängigkeit: Sie las aus `staging.ags_nuts_mapping`, das `ags_nuts_mapping.sql` erst aus `staging.geo_mapping` erzeugt. Sie ist deshalb aufgeteilt in
    1. `staging_ba_eurostat_mapping.sql`: `geo_mapping` anlegen und aus den BA-Staging-Daten befüllen,
    2. `ags_nuts_mapping.sql` (unverändert),
    3. `staging_geo_mapping_update.sql`: NUTS3/NUTS2 übernehmen und den Status setzen.
  - `CREATE TABLE IF NOT EXISTS` und `TRUNCATE` vor dem `INSERT` sorgen für Wiederholbarkeit.

- **`src/postgres/data_mart/view_superset.sql`**
  - Die Karten-View `vw_superset_geography_map` und ihre Kontrollabfrage sind nach `view_superset_map.sql` ausgelagert. Sie setzen `data_mart.geo_kreis` voraus, das bisher fehlt. Ohne die Auslagerung brach das ganze Skript ab.
- **`scripts/run_pipeline.sh`**
  - Die Phase `load` legt jetzt auch die Superset-Views an (`view_superset.sql`). Die Phase `geography` legt die Karten-View an (`view_superset_map.sql`).

#### Konfiguration und Dokumentation

- **`requirements.txt`**: `psycopg2` ist durch `psycopg2-binary` ersetzt (kein `pg_config` und kein Compiler nötig). Der Eintrag `airflow` ist entfernt, weil das falsche PyPI-Paket gemeint war; Airflow läuft in einer separaten Umgebung, ein Hinweis steht als Kommentar in der Datei.
- **`.env.example`**: Die optionalen Variablen `DW_HOST` und `DW_PORT` sind ergänzt, das BOM ist entfernt.
- **`README.md`**: Der Port ist von 5433 auf 5483 korrigiert. Neu sind die venv-Installation und ein Abschnitt „Run the data pipeline“.
- **`data/processed/ba_qc_report.json`, `data/processed/eurostat_qc_report.json`**: Diese Dateien wurden durch den neuen Pipeline-Lauf aktualisiert (sie sind versioniert).

### Bereits vor dieser Sitzung vorhanden (nicht von mir geändert)

- `docker-compose.yml`: Port `5433` → `5483`.
- `check_geography_mapping.py`, `load_geography_to_postgres.py`: Port `5433` → `5483` (inzwischen durch `db_config.py` ersetzt).

### Nicht geändert

- `.env`: Sie wird von `docker compose` korrekt gelesen. Python und das Startskript lesen sie BOM-tolerant.
- `dags/labour_market_pipeline.py`: Airflow ist nicht Teil von `docker-compose.yml` und wurde nicht eingerichtet.

### Verifikation (Lauf am 2026-12-06)

| Schritt | Ergebnis |
|---|---|
| Extraktion BA | 401/401 Kreise OK, 0 Fehler (ca. 7 min) |
| Extraktion Eurostat | 1 JSON-Datei, 55 Geografien |
| Transformation BA | 95.839 Beobachtungen, 0 Duplikate, 0 Konflikte |
| Transformation Eurostat | 13.243 Beobachtungen |
| QC BA / Eurostat | bestanden (BA: 14.436 fehlende Werte bei Unterbeschäftigung, nur Hinweis) |
| NUTS-Referenz | 454 Codes (NUTS1–3), davon 400 NUTS3. NUTS3-LAU: 10.979 Zeilen |
| Geo-Mapping | 401/401 Kreise `VALIDATED` mit NUTS3 und NUTS2 |
| Raw Vault | `hub_geography` 401, `hub_nuts` 454, `sat_ba_labour_market` 95.839, `sat_eurostat_unemployment` 13.243 |
| Data Mart | `dim_geography` 456, `dim_indicator` 7, `dim_period` 267, `dim_source` 2, `fact_labour_market` 218.555 |
| Idempotenz | Ein zweiter `load`-Lauf ergibt identische Zeilenzahlen in allen Raw-Vault- und Data-Mart-Tabellen |

### Superset-Anbindung (2026-12-06)

- Das vorhandene Superset-6.0-Setup unter `~/Development/docker/superset/apache-superset` wurde unverändert gestartet (`docker compose up -d`). Es ist erreichbar unter http://127.0.0.1:19000.
- Superset erreicht den DWH-Postgres über `host.docker.internal:5483`. Das ist aus dem Container `superset_app` verifiziert. An beiden Compose-Dateien war dafür keine Änderung nötig.
- Ein eigener DB-User für Superset ist nicht vorgesehen, weil es nur eine lokale Testinstallation ist. Die Verbindung läuft mit `dwh_test`.
- SQLAlchemy-URI: `postgresql+psycopg2://dwh_test:<DW_PASSWORD>@host.docker.internal:5483/labour_market_dw`
- Angelegte Views: `vw_superset_ba_monthly` (177.242 Zeilen), `vw_superset_annual_indicators` (41.313), `vw_superset_geography` (456).

### Superset-Dashboard (2026-12-06)

- **Neu: `scripts/superset_setup.py`.** Das Skript legt per Superset-REST-API Datasets, Charts und das Dashboard „Arbeitsmarkt Deutschland“ an (`/superset/dashboard/arbeitsmarkt-deutschland/`). Es ist wiederholbar: Vorhandene Objekte werden aktualisiert, nicht dupliziert. Vor dem Anlegen führt es die Kernabfrage jedes Charts aus und prüft sie.
  Aufruf: `SUPERSET_PASSWORD=… .venv/bin/python scripts/superset_setup.py`
- Die DB-Verbindung `Labour_Market_DWH` wurde manuell in Superset angelegt (Host `host.docker.internal`, Port 5483).
- **Datasets:**
  - physisch: `vw_superset_ba_monthly`, `vw_superset_annual_indicators`, `vw_superset_geography`
  - virtuell: `ba_monthly_bundesland` (Monatsdaten mit Bundeslandname) und `ba_kreise_letzter_monat` (letzter verfügbarer Monat). Das zweite ist nötig, weil Superset keine Unterabfragen in Chart-Filtern zulässt (Fehler `ADHOC_SUBQUERY_NOT_ALLOWED_ERROR`).
- **Charts:**
  - Arbeitslose bundesweit als Kennzahl mit Trend und Vorjahresvergleich
  - Arbeitslose und Unterbeschäftigung im Monatsverlauf
  - Arbeitslose nach Bundesland
  - Top 15 Kreise nach Arbeitslosen
  - Eurostat-Arbeitslosenquote nach Bundesland, als Zeitreihe und als Pivot „Bundesland × Jahr“ ab 2016
- Die Eurostat-Charts filtern auf Gesamtwerte (`isced11 = TOTAL`, `sex = T`, `age = Y15-74`), damit keine Teilgruppen aufsummiert werden. BA-Werte (Personen) und Eurostat-Werte (Quote in %) werden nie in einem Chart gemischt.

### Offene Punkte

- **Phase `geography` / Superset-Views**: Dafür wird `data/processed/geography/germany_kreise_2026.geojson` benötigt. Diese Datei entsteht aus BKG VG250 (GeoPackage) über `geography_transform.py` und aus den Hessen-Grenzen über `update_hessen_geography.py`. Die Quelldateien müssen manuell bezogen werden. Danach: `./scripts/run_pipeline.sh geography`.
- **Airflow**: Der DAG deckt nur einen Teil der Ladekette ab (ohne Referenzdaten, Geo-Mapping, Business-Vault-Views) und erwartet `/opt/airflow/labour-market-dwh` sowie `DW_HOST`/`DW_PORT`/… als Umgebungsvariablen.
- `src/extract/build_kreise_csv.py` schreibt nach `config/kreise_ba.csv` statt nach `data/reference/kreise_ba.csv`. Das ist für den aktuellen Lauf nicht relevant und wurde nicht geändert.
