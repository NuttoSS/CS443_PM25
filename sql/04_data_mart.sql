DROP VIEW IF EXISTS mart_monthly_air_quality;
CREATE VIEW mart_monthly_air_quality AS
SELECT d.year, d.month, l.province,
       ROUND(AVG(f.pm25_value), 2) AS avg_pm25,
       MAX(f.pm25_value) AS max_pm25,
       COUNT(*) AS total_measurements
FROM fact_air_quality f
JOIN dim_date d ON f.date_key = d.date_key
JOIN dim_location l ON f.location_key = l.location_key
GROUP BY d.year, d.month, l.province;

DROP TABLE IF EXISTS agg_daily_air_quality;
CREATE TABLE agg_daily_air_quality AS
SELECT d.full_date, l.province,
       AVG(f.pm25_value) AS avg_pm25,
       MAX(f.pm25_value) AS max_pm25,
       MIN(f.pm25_value) AS min_pm25,
       COUNT(*) AS measurement_count
FROM fact_air_quality f
JOIN dim_date d ON f.date_key = d.date_key
JOIN dim_location l ON f.location_key = l.location_key
GROUP BY d.full_date, l.province;
