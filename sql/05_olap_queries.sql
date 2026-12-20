-- Q1 Roll-up
SELECT d.year, AVG(f.pm25_value) AS avg_pm25
FROM fact_air_quality f JOIN dim_date d ON f.date_key=d.date_key
GROUP BY d.year ORDER BY d.year;

-- Q2 Drill-down
SELECT d.year, d.month, l.province, AVG(f.pm25_value) AS avg_pm25
FROM fact_air_quality f
JOIN dim_date d ON f.date_key=d.date_key
JOIN dim_location l ON f.location_key=l.location_key
GROUP BY d.year,d.month,l.province
ORDER BY d.year,d.month,avg_pm25 DESC;

-- Q3 Slice
SELECT l.province, AVG(f.pm25_value) AS avg_pm25
FROM fact_air_quality f
JOIN dim_date d ON f.date_key=d.date_key
JOIN dim_location l ON f.location_key=l.location_key
WHERE d.year=2025 GROUP BY l.province ORDER BY avg_pm25 DESC;

-- Q4 Dice
SELECT d.month,l.province,AVG(f.pm25_value) AS avg_pm25
FROM fact_air_quality f
JOIN dim_date d ON f.date_key=d.date_key
JOIN dim_location l ON f.location_key=l.location_key
WHERE l.province IN ('Bangkok','Samut Sakhon') AND d.month IN (1,2,3)
GROUP BY d.month,l.province;

-- Q5 Pivot
SELECT l.province,
 AVG(CASE WHEN t.hour BETWEEN 6 AND 11 THEN f.pm25_value END) AS morning,
 AVG(CASE WHEN t.hour BETWEEN 12 AND 17 THEN f.pm25_value END) AS afternoon,
 AVG(CASE WHEN t.hour BETWEEN 18 AND 23 THEN f.pm25_value END) AS evening
FROM fact_air_quality f
JOIN dim_location l ON f.location_key=l.location_key
JOIN dim_time t ON f.time_key=t.time_key
GROUP BY l.province;

-- Q6 Temperature and humidity groups (descriptive, not causal)
SELECT CAST(w.temperature AS INTEGER) AS temp_group,
       CAST(w.humidity/10 AS INTEGER)*10 AS humidity_group,
       AVG(f.pm25_value) AS avg_pm25,
       COUNT(*) AS measurements
FROM fact_air_quality f
JOIN dim_weather w ON f.weather_key=w.weather_key
GROUP BY temp_group,humidity_group
ORDER BY temp_group,humidity_group;

-- Q7 Ranking window
WITH province_data AS (
 SELECT l.province,AVG(f.pm25_value) AS avg_pm25
 FROM fact_air_quality f JOIN dim_location l ON f.location_key=l.location_key
 GROUP BY l.province
)
SELECT province,ROUND(avg_pm25,2) AS avg_pm25,
 RANK() OVER (ORDER BY avg_pm25 DESC) AS pollution_rank
FROM province_data;

-- Q8 Exceedance days
WITH daily AS (
 SELECT d.full_date,l.province,AVG(f.pm25_value) AS avg_pm25
 FROM fact_air_quality f
 JOIN dim_date d ON f.date_key=d.date_key
 JOIN dim_location l ON f.location_key=l.location_key
 GROUP BY d.full_date,l.province
)
SELECT province,COUNT(*) AS exceedance_days
FROM daily WHERE avg_pm25 > 37.5
GROUP BY province ORDER BY exceedance_days DESC;

-- Q9 Wind-speed relationship (descriptive, not causal)
SELECT CAST(w.wind_speed AS INTEGER) AS wind_speed_group,
       AVG(f.pm25_value) AS avg_pm25,
       COUNT(*) AS measurements
FROM fact_air_quality f
JOIN dim_weather w ON f.weather_key=w.weather_key
GROUP BY wind_speed_group
ORDER BY wind_speed_group;

-- Q10 Station data completeness and invalid measurements by day
WITH station_days AS (
    SELECT s.station_key,s.station_id,d.date_key,d.full_date,
           COUNT(f.fact_id) AS observed_count
    FROM dim_station s
    CROSS JOIN dim_date d
    LEFT JOIN fact_air_quality f
      ON f.station_key=s.station_key AND f.date_key=d.date_key
    WHERE s.station_key>0 AND s.is_current=1
      AND d.date_key>0
    GROUP BY s.station_key,s.station_id,d.date_key,d.full_date
),
invalid_counts AS (
    SELECT station_id,SUBSTR(measurement_timestamp,1,10) AS full_date,
           COUNT(DISTINCT source_record_id) AS invalid_count
    FROM quarantine
    WHERE station_id IS NOT NULL AND measurement_timestamp IS NOT NULL
    GROUP BY station_id,SUBSTR(measurement_timestamp,1,10)
)
SELECT d.station_id,d.full_date,
       MAX(0,24-d.observed_count) AS missing_hours,
       ROUND(MAX(0,24-d.observed_count)*100.0/24,2) AS missing_rate_percent,
       COALESCE(i.invalid_count,0) AS invalid_count
FROM station_days d
LEFT JOIN invalid_counts i
  ON i.station_id=d.station_id AND i.full_date=d.full_date
ORDER BY missing_rate_percent DESC,d.station_id,d.full_date;

-- Q11 Rainfall relationship (descriptive, not causal)
SELECT CASE
           WHEN w.rainfall IS NULL THEN 'Unknown'
           WHEN w.rainfall=0 THEN '0 mm'
           WHEN w.rainfall<1 THEN '0-1 mm'
           WHEN w.rainfall<5 THEN '1-5 mm'
           ELSE '5+ mm'
       END AS rainfall_group,
       AVG(f.pm25_value) AS avg_pm25,
       COUNT(*) AS measurements
FROM fact_air_quality f
JOIN dim_weather w ON f.weather_key=w.weather_key
GROUP BY rainfall_group
ORDER BY rainfall_group;
