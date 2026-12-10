-- =====================================================================
-- AF2 : registrierte Arbeitslosigkeit (BA, Kreis) vs.
--       harmonisierte Arbeitslosenquote (Eurostat, NUTS 2)
-- Lecture seule : aucune modification de la base.
-- =====================================================================

\pset footer off
\echo '=== Q0 : codes Eurostat disponibles (controle des filtres) ==='
SELECT f.sex, f.isced11, f.age, COUNT(*) AS n
FROM data_mart.fact_labour_market f
JOIN data_mart.dim_source ds ON ds.source_key = f.source_key
WHERE ds.source_code = 'EUROSTAT'
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3;

\echo '=== Q1 : annee de comparaison (derniere annee commune, BA complete) ==='
CREATE TEMP VIEW af2_eu AS
SELECT dg.geography_code AS nuts2,
       dg.geography_name AS region,
       dp.period_year    AS yr,
       f.indicator_value AS quote_eurostat
FROM data_mart.fact_labour_market f
JOIN data_mart.dim_source    ds ON ds.source_key    = f.source_key
JOIN data_mart.dim_geography dg ON dg.geography_key = f.geography_key
JOIN data_mart.dim_period    dp ON dp.period_key    = f.period_key
WHERE ds.source_code = 'EUROSTAT'
  AND length(dg.geography_code) = 4          -- niveau NUTS 2
  AND f.sex = 'T'
  AND f.isced11 = 'TOTAL';

CREATE TEMP VIEW af2_ba AS
SELECT dg.nuts2_code     AS nuts2,
       dg.geography_name AS kreis,
       dp.period_year    AS yr,
       f.indicator_value AS arbeitslose
FROM data_mart.fact_labour_market f
JOIN data_mart.dim_source    ds ON ds.source_key    = f.source_key
JOIN data_mart.dim_indicator di ON di.indicator_key = f.indicator_key
JOIN data_mart.dim_geography dg ON dg.geography_key = f.geography_key
JOIN data_mart.dim_period    dp ON dp.period_key    = f.period_key
WHERE ds.source_code = 'BA'
  AND di.indicator_code = 'BA_ARBEITSLOSE_AVG'
  AND f.is_complete;

CREATE TEMP VIEW af2_year AS
SELECT MAX(e.yr) AS yr
FROM (SELECT DISTINCT yr FROM af2_eu) e
JOIN (SELECT DISTINCT yr FROM af2_ba) b USING (yr);

SELECT yr AS vergleichsjahr FROM af2_year;

\echo '=== Q2 : couverture du rapprochement Kreis -> NUTS 2 ==='
SELECT
  (SELECT COUNT(DISTINCT nuts2) FROM af2_eu, af2_year y WHERE af2_eu.yr = y.yr)            AS nuts2_eurostat,
  (SELECT COUNT(DISTINCT nuts2) FROM af2_ba, af2_year y WHERE af2_ba.yr = y.yr)            AS nuts2_aus_ba_kreisen,
  (SELECT COUNT(*) FROM af2_ba, af2_year y WHERE af2_ba.yr = y.yr)                          AS kreise_mit_jahreswert,
  (SELECT COUNT(*) FROM af2_ba, af2_year y WHERE af2_ba.yr = y.yr AND af2_ba.nuts2 IS NULL) AS kreise_ohne_nuts2,
  (SELECT string_agg(e.nuts2, ', ') FROM af2_eu e, af2_year y
    WHERE e.yr = y.yr AND e.nuts2 NOT IN (SELECT nuts2 FROM af2_ba WHERE nuts2 IS NOT NULL)) AS nuts2_ohne_kreis;

\echo '=== Q3 : comparaison par region NUTS 2 (triee par quote Eurostat) ==='
WITH ba_agg AS (
  SELECT b.nuts2,
         COUNT(*)                                             AS kreise,
         ROUND(SUM(b.arbeitslose))                            AS arbeitslose_ba,
         (ARRAY_AGG(b.kreis ORDER BY b.arbeitslose DESC))[1]  AS groesster_kreis,
         ROUND(100 * MAX(b.arbeitslose) / SUM(b.arbeitslose), 1) AS anteil_groesster_kreis_pct,
         ROUND(MIN(b.arbeitslose))                            AS min_kreis,
         ROUND(MAX(b.arbeitslose))                            AS max_kreis,
         ROUND(STDDEV_POP(b.arbeitslose) / AVG(b.arbeitslose), 2) AS variationskoeff
  FROM af2_ba b, af2_year y
  WHERE b.yr = y.yr AND b.nuts2 IS NOT NULL
  GROUP BY b.nuts2
)
SELECT e.nuts2,
       e.region,
       e.quote_eurostat,
       RANK() OVER (ORDER BY e.quote_eurostat DESC)  AS rang_quote,
       a.kreise,
       a.arbeitslose_ba,
       RANK() OVER (ORDER BY a.arbeitslose_ba DESC)  AS rang_ba,
       a.groesster_kreis,
       a.anteil_groesster_kreis_pct,
       a.min_kreis,
       a.max_kreis,
       a.variationskoeff
FROM af2_eu e
JOIN af2_year y ON e.yr = y.yr
LEFT JOIN ba_agg a ON a.nuts2 = e.nuts2
ORDER BY e.quote_eurostat DESC;

\echo '=== Q4 : synthese ==='
WITH ba_agg AS (
  SELECT b.nuts2, SUM(b.arbeitslose) AS s, MAX(b.arbeitslose) / SUM(b.arbeitslose) AS top
  FROM af2_ba b, af2_year y WHERE b.yr = y.yr AND b.nuts2 IS NOT NULL GROUP BY b.nuts2
)
SELECT ROUND(MIN(e.quote_eurostat), 1)                  AS quote_min,
       ROUND(MAX(e.quote_eurostat), 1)                  AS quote_max,
       ROUND(MAX(e.quote_eurostat) / NULLIF(MIN(e.quote_eurostat), 0), 1) AS faktor_max_min,
       ROUND(100 * AVG(a.top), 1)                       AS mittl_anteil_groesster_kreis_pct,
       COUNT(*) FILTER (WHERE a.top >= 0.5)             AS regionen_mit_kreis_ueber_50pct,
       ROUND(CORR(e.quote_eurostat, a.s)::numeric, 2)   AS korrelation_quote_vs_anzahl
FROM af2_eu e JOIN af2_year y ON e.yr = y.yr
JOIN ba_agg a ON a.nuts2 = e.nuts2;
