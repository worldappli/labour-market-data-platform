#!/usr/bin/env bash
# ============================================================
# Datenbewirtschaftung Labour Market DWH (lokal, ohne Airflow)
#
# Aufruf:  ./scripts/run_pipeline.sh [phase ...]
#
# Phasen (Standard: all = extract transform qc reference load):
#   extract    BA-API + Eurostat-API  -> data/raw/
#   transform  BA/Eurostat-CSV        -> data/processed/
#   qc         Qualitätsprüfungen     -> data/processed/*_qc_report.json
#   reference  NUTS/LAU-Referenz (Eurostat-Excel, wird bei Bedarf geladen)
#   load       Alle SQL-Skripte: Staging -> Raw Vault -> Business Vault -> Data Mart
#   geography  Optional: Kreisgeometrien + Superset-Karten-View
#              (benötigt data/processed/geography/germany_kreise_2026.geojson)
#
# Voraussetzungen: docker compose up -d, .venv mit requirements.txt
# ============================================================
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

PYTHON="${PYTHON:-$PROJECT_ROOT/.venv/bin/python}"
CONTAINER="${DW_CONTAINER:-datawarehouse-postgres}"
NUTS_XLSX="data/raw/nuts/EU-27-LAU-2024-NUTS-2024.xlsx"
NUTS_URL="https://ec.europa.eu/eurostat/documents/345175/501971/EU-27-LAU-2024-NUTS-2024.xlsx"

# DW_DATABASE / DW_USER aus .env lesen (BOM-tolerant, ohne die Datei zu "sourcen").
env_value() {
  local key="$1"
  if [[ -n "${!key:-}" ]]; then echo "${!key}"; return; fi
  sed '1s/^\xEF\xBB\xBF//' .env | grep -E "^${key}=" | tail -1 | cut -d= -f2- | tr -d '\r"'"'"
}
DW_DATABASE="$(env_value DW_DATABASE)"
DW_USER="$(env_value DW_USER)"

log() { printf '\n\033[1;34m==> %s\033[0m\n' "$*" >&2; }

run_sql() {
  local file="$1"
  log "SQL: $file"
  docker exec -i -e PGOPTIONS="-c client_min_messages=warning" "$CONTAINER" \
    psql -q -v ON_ERROR_STOP=1 -U "$DW_USER" -d "$DW_DATABASE" < "$file"
}

latest_eurostat_json() {
  ls -t data/raw/eurostat/lfst_r_lfu3rt_DE_regions_*.json 2>/dev/null \
    | grep -v '_metadata\.json$' | head -1
}

phase_extract() {
  log "Extraktion BA (401 Kreise, ca. 7 Minuten)"
  "$PYTHON" src/extract/ba_api_ingest.py
  log "Extraktion Eurostat"
  "$PYTHON" src/extract/eurostat_ingest.py
}

phase_transform() {
  log "Transformation BA"
  "$PYTHON" src/transform/ba_transform.py \
    --input data/raw/ba_arbeitslosigkeit \
    --reference data/reference/kreise_ba.csv \
    --output data/processed/ba_arbeitslosigkeit.csv
  local ef; ef="$(latest_eurostat_json)"
  [[ -n "$ef" ]] || { echo "Keine Eurostat-Rohdatei gefunden." >&2; exit 1; }
  log "Transformation Eurostat ($ef)"
  "$PYTHON" src/transform/eurostat_transform.py \
    --input "$ef" --output data/processed/eurostat_allemagne.csv
}

phase_qc() {
  log "Qualitätsprüfung BA"
  "$PYTHON" src/validation/ba_quality_check.py \
    --input data/processed/ba_arbeitslosigkeit.csv \
    --report data/processed/ba_qc_report.json
  log "Qualitätsprüfung Eurostat"
  "$PYTHON" src/validation/eurostat_quality_check.py \
    --input data/processed/eurostat_allemagne.csv \
    --report data/processed/eurostat_qc_report.json
}

phase_reference() {
  if [[ ! -s "$NUTS_XLSX" ]]; then
    log "Download NUTS/LAU-Referenz von Eurostat"
    mkdir -p "$(dirname "$NUTS_XLSX")"
    curl -fsSL -o "$NUTS_XLSX" "$NUTS_URL"
  fi
  log "NUTS-Referenz"
  "$PYTHON" src/transform/nuts_transform.py \
    --input "$NUTS_XLSX" --output data/processed/nuts_germany.csv
  log "NUTS3-LAU-Zuordnung"
  "$PYTHON" src/transform/nuts3_lau_transform.py \
    --input "$NUTS_XLSX" --output data/processed/nuts_lau_germany.csv
}

phase_load() {
  local files=(
    # Staging
    src/postgres/staging/ba.sql
    src/postgres/staging/eurostat.sql
    src/postgres/staging/staging_nuts_eurostat.sql
    src/postgres/staging/staging.nuts3_lau.sql
    src/postgres/staging/staging_ba_eurostat_mapping.sql
    src/postgres/staging/ags_nuts_mapping.sql
    src/postgres/staging/staging_geo_mapping_update.sql
    # Raw Vault
    src/postgres/data_vault/raw_vault.sql
    src/postgres/data_vault/fonction_sha256.sql
    src/postgres/data_vault/chargement.sql
    src/postgres/data_vault/chargement_sat.sql
    # Business Vault
    src/postgres/data_vault/business_vault.sql
    src/postgres/data_vault/view.sql
    # Data Mart
    src/postgres/data_mart/data_mart_dim.sql
    src/postgres/data_mart/chargement_data_mart.sql
    src/postgres/data_mart/data_mart_fact.sql
    # Superset-Views (ohne Karte)
    src/postgres/data_mart/view_superset.sql
  )
  for f in "${files[@]}"; do run_sql "$f" > /dev/null; done
  log "Ladestand Data Mart"
  docker exec -i "$CONTAINER" psql -U "$DW_USER" -d "$DW_DATABASE" -c "
    SELECT 'dim_geography' AS tabelle, COUNT(*) FROM data_mart.dim_geography
    UNION ALL SELECT 'dim_indicator', COUNT(*) FROM data_mart.dim_indicator
    UNION ALL SELECT 'dim_period', COUNT(*) FROM data_mart.dim_period
    UNION ALL SELECT 'dim_source', COUNT(*) FROM data_mart.dim_source
    UNION ALL SELECT 'fact_labour_market', COUNT(*) FROM data_mart.fact_labour_market;"
}

phase_geography() {
  local geojson=data/processed/geography/germany_kreise_2026.geojson
  if [[ ! -s "$geojson" ]]; then
    echo "Übersprungen: $geojson fehlt (siehe README, Abschnitt Geografie)." >&2
    return 0
  fi
  log "Kreisgeometrien laden"
  "$PYTHON" src/transform/load_geography_to_postgres.py
  "$PYTHON" src/transform/check_geography_mapping.py
  run_sql src/postgres/data_mart/view_superset_map.sql > /dev/null
}

phases=("$@")
[[ ${#phases[@]} -eq 0 || "${phases[0]}" == "all" ]] && phases=(extract transform qc reference load)

for phase in "${phases[@]}"; do
  case "$phase" in
    extract|transform|qc|reference|load|geography) "phase_$phase" ;;
    *) echo "Unbekannte Phase: $phase" >&2; exit 2 ;;
  esac
done
log "Fertig: ${phases[*]}"
