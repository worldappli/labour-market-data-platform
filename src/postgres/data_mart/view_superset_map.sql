-- Superset-Karten-View (benötigt data_mart.geo_kreis aus load_geography_to_postgres.py).
-- Vormals Teil von view_superset.sql; ausgelagert, damit die übrigen Views
-- auch ohne Geometriedaten angelegt werden können.

-- view superset geography map
CREATE OR REPLACE VIEW data_mart.vw_superset_geography_map AS
SELECT
    ags_kreis,
    ags_ba_candidate,
    kreis_name,
    kreis_type,
    bundesland_code,
    reference_date,
    geojson_feature,
    1::INTEGER AS territoire_count
FROM data_mart.geo_kreis;

-- verification view map
SELECT
    COUNT(*) AS territoires,
    COUNT(DISTINCT ags_kreis) AS ags_uniques,
    COUNT(*) FILTER (
        WHERE geojson_feature IS NULL OR geojson_feature = ''
    ) AS geojson_manquants
FROM data_mart.vw_superset_geography_map;
