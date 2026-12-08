-- Schritt 1/2 des Geo-Mappings: staging.geo_mapping anlegen und befüllen.
-- Danach ags_nuts_mapping.sql, danach staging_geo_mapping_update.sql ausführen.

CREATE TABLE IF NOT EXISTS staging.geo_mapping (
    ags             VARCHAR(20) NOT NULL,
    ba_id           VARCHAR(50),
    kreis           VARCHAR(255) NOT NULL,

    nuts2_code      VARCHAR(10),
    nuts2_region    VARCHAR(255),

    mapping_status  VARCHAR(30) NOT NULL DEFAULT 'TO_VALIDATE',
    mapping_source  VARCHAR(100),

    created_at      TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (ags)
);

ALTER TABLE staging.geo_mapping
ADD COLUMN IF NOT EXISTS nuts3_code VARCHAR(10);

-- Wiederholbarkeit: Mapping bei jedem Lauf neu aufbauen.
TRUNCATE TABLE staging.geo_mapping;

INSERT INTO staging.geo_mapping (
    ags,
    ba_id,
    kreis
)
SELECT
    ags,
    ba_id,
    kreis
FROM staging.ba_arbeitslosigkeit
GROUP BY
    ags,
    ba_id,
    kreis;
