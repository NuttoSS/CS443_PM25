from pathlib import Path
import os
import sqlite3

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
REAL_DB_PATH = ROOT / "data" / "warehouse" / "pm25_real.db"
DB_PATH = Path(os.environ.get("PM25_DB_PATH", str(REAL_DB_PATH))).resolve()

st.set_page_config(
    page_title="Smart City PM2.5 Intelligence",
    page_icon="AQ",
    layout="wide",
)

st.markdown(
    "<h1 style='margin-bottom:0'>SMART CITY PM2.5</h1>"
    "<p style='color:#64748b'>Air Quality Intelligence & Environmental Monitoring</p>",
    unsafe_allow_html=True,
)

if not DB_PATH.exists():
    st.error(
        "ยังไม่มีฐานข้อมูลจริง กรุณาตั้งค่า API keys และรัน "
        "`python run_project.py` ก่อน"
    )
    st.stop()

with sqlite3.connect(DB_PATH) as conn:
    fact = pd.read_sql_query(
        """
        SELECT f.fact_id, f.pm25_value, f.measurement_count,
               d.full_date, d.year, d.month, d.quarter, d.day,
               t.hour, t.time_period,
               s.station_id, s.station_name, s.station_type,
               l.province, l.district, l.latitude, l.longitude,
               w.temperature, w.humidity, w.wind_speed, w.rainfall
        FROM fact_air_quality f
        JOIN dim_date d ON f.date_key=d.date_key
        JOIN dim_time t ON f.time_key=t.time_key
        JOIN dim_station s ON f.station_key=s.station_key
        JOIN dim_location l ON f.location_key=l.location_key
        JOIN dim_weather w ON f.weather_key=w.weather_key
        """,
        conn,
    )
    dq = pd.read_sql_query("SELECT * FROM dq_log", conn)
    quarantine_count = pd.read_sql_query(
        "SELECT COUNT(*) AS count FROM quarantine", conn
    ).iloc[0, 0]

fact["full_date"] = pd.to_datetime(fact["full_date"])
st.caption("ข้อมูลจริงจาก OpenAQ; เชื่อมข้อมูลอากาศ Open-Meteo และใช้ Air4Thai/GISTDA เป็นข้อมูลเสริม")

gistda_history_path = ROOT / "data" / "raw" / "real" / "gistda_province_history.csv"
gistda_history = pd.read_csv(gistda_history_path) if gistda_history_path.exists() else pd.DataFrame()
if not gistda_history.empty:
    gistda_history["fetched_at"] = pd.to_datetime(
        gistda_history["fetched_at"], utc=True
    )
    latest_fetch = gistda_history["fetched_at"].max()
    latest_provinces = (
        gistda_history[gistda_history["fetched_at"] == latest_fetch]
        .sort_values("province")
        .drop_duplicates("province", keep="last")
    )
else:
    latest_fetch = None
    latest_provinces = pd.DataFrame(
        columns=["province", "province_th", "pm25", "pm25_avg_24h", "source_datetime"]
    )

province_options = sorted(latest_provinces["province"].dropna().unique().tolist())
if not province_options:
    province_options = sorted(fact["province"].dropna().unique().tolist())
thai_names = (
    latest_provinces.drop_duplicates("province")
    .set_index("province")["province_th"]
    .to_dict()
    if not latest_provinces.empty else {}
)

def province_key(value):
    return "".join(character.lower() for character in str(value) if character.isalnum())


fact_provinces = {
    province_key(name): name for name in fact["province"].dropna().unique()
}

def matching_fact_province(province_name):
    return fact_provinces.get(province_key(province_name))


st.sidebar.header("ตัวกรองข้อมูล")
selected_provinces = st.sidebar.multiselect(
    "ติ๊กเลือกจังหวัด (เลือกได้หลายจังหวัด)",
    options=province_options,
    default=[],
    format_func=lambda value: (
        f"{thai_names.get(value)} ({value})" if thai_names.get(value) else value
    ),
    placeholder="พิมพ์ค้นหาแล้วเลือกจังหวัด",
    help="เลือกหนึ่งจังหวัดหรือหลายจังหวัด แล้ว Dashboard จะแสดงเฉพาะจังหวัดที่เลือก",
)

if not selected_provinces:
    st.info("ติ๊กเลือกจังหวัดจากตัวกรองด้านซ้ายเพื่อดูข้อมูลเฉพาะพื้นที่")
    if latest_fetch is not None:
        st.caption(
            f"มีข้อมูล snapshot จาก GISTDA ให้เลือก {len(province_options)} จังหวัด "
            f"อัปเดตล่าสุด {latest_fetch.strftime('%Y-%m-%d %H:%M %Z')}"
        )
    st.stop()

selected_snapshot = latest_provinces[
    latest_provinces["province"].isin(selected_provinces)
]
selected_thai_names = [thai_names.get(name, name) for name in selected_provinces]
province_title = (
    " / ".join(selected_thai_names)
    if len(selected_thai_names) <= 3
    else f"{len(selected_provinces)} จังหวัดที่เลือก"
)
selected_fact_provinces = [
    match for name in selected_provinces
    if (match := matching_fact_province(name)) is not None
]
if latest_fetch is not None:
    st.subheader(f"ข้อมูล Snapshot: {province_title}")
    st.caption(
        f"เลือกอยู่ {len(selected_provinces)} จังหวัด; แสดงเฉพาะจังหวัดที่เลือกจาก GISTDA "
        "แยกจากประวัติรายสถานี OpenAQ "
        f"อัปเดตเมื่อ {latest_fetch.strftime('%Y-%m-%d %H:%M %Z')}"
    )
    if not selected_snapshot.empty:
        selected_snapshot = selected_snapshot.copy()
        selected_snapshot["province_display"] = selected_snapshot.apply(
            lambda row: f"{row['province_th']} ({row['province']})"
            if pd.notna(row["province_th"]) and row["province_th"]
            else row["province"],
            axis=1,
        )
        snapshot_cols = st.columns(2)
        snapshot_cols[0].metric("จังหวัดที่เลือก", f"{len(selected_provinces)}")
        snapshot_cols[1].metric(
            "จังหวัดที่มี Snapshot",
            f"{selected_snapshot['province'].nunique()}",
        )
        st.dataframe(
            selected_snapshot[
               ["province_display", "pm25", "pm25_avg_24h", "source_datetime"]
            ].rename(columns={
               "province_display": "จังหวัด",
               "pm25": "PM2.5 ล่าสุด (µg/m³)",
               "pm25_avg_24h": "เฉลี่ย 24 ชม. (µg/m³)",
               "source_datetime": "เวลาจากแหล่งข้อมูล",
            }),
            use_container_width=True,
            hide_index=True,
        )
        snapshot_chart = px.bar(
            selected_snapshot.sort_values("pm25_avg_24h", ascending=True),
            x="pm25_avg_24h",
            y="province_display",
            orientation="h",
            title="PM2.5 เฉลี่ย 24 ชั่วโมง: จังหวัดที่เลือก",
            hover_data={"province_th": True, "pm25": ":.1f"},
            labels={
               "pm25_avg_24h": "PM2.5 เฉลี่ย 24 ชม. (µg/m³)",
               "province_display": "จังหวัด",
            },
        )
        snapshot_chart.update_layout(height=max(300, len(selected_snapshot) * 32))
        st.plotly_chart(snapshot_chart, use_container_width=True)
        province_history = gistda_history[
            gistda_history["province"].isin(selected_provinces)
        ].sort_values("fetched_at")
        if province_history["fetched_at"].nunique() > 1:
            snapshot_trend = px.line(
                province_history,
                x="fetched_at",
                y="pm25_avg_24h",
               color="province_th",
                markers=True,
               title="แนวโน้ม GISTDA ของจังหวัดที่เลือก",
                labels={
                    "fetched_at": "เวลาที่ดึงข้อมูล",
                    "pm25_avg_24h": "PM2.5 เฉลี่ย 24 ชม. (µg/m³)",
                   "province_th": "จังหวัด",
                },
            )
            st.plotly_chart(snapshot_trend, use_container_width=True)
    else:
        st.warning("Snapshot ล่าสุดไม่มีข้อมูลของจังหวัดที่เลือก")

province_fact = fact[fact["province"].isin(selected_fact_provinces)]
unmonitored_provinces = [
    name for name in selected_provinces
    if matching_fact_province(name) is None
]
if unmonitored_provinces:
    unmonitored_labels = [thai_names.get(name, name) for name in unmonitored_provinces]
    st.info(
        "ไม่มีประวัติ OpenAQ สำหรับจังหวัดที่เลือกบางจังหวัด: "
        + ", ".join(unmonitored_labels)
        + " (ยังแสดง Snapshot GISTDA ด้านบน)"
    )
if province_fact.empty:
    st.info("จังหวัดที่เลือกยังไม่มีประวัติรายชั่วโมงจาก OpenAQ; ดู Snapshot GISTDA ด้านบน")
    st.stop()

st.caption(
    f"ประวัติ OpenAQ ครอบคลุม {province_fact['province'].nunique()} "
    f"จังหวัดที่เลือก: {province_fact['full_date'].min():%Y-%m-%d} ถึง "
    f"{province_fact['full_date'].max():%Y-%m-%d}"
)

st.sidebar.divider()
year_options = sorted(province_fact["year"].unique())
month_options = sorted(province_fact["month"].unique())
year = st.sidebar.multiselect("ปี", year_options, default=year_options)
month = st.sidebar.multiselect("เดือน", month_options, default=month_options)
station_options = sorted(province_fact["station_name"].unique())
station = st.sidebar.multiselect("สถานี", station_options)
level = st.sidebar.selectbox(
    "ระดับ PM2.5",
    ["ทั้งหมด", "ต่ำกว่า 37.5 µg/m³", "ตั้งแต่ 37.5 µg/m³"],
)

filtered = province_fact[
    province_fact["year"].isin(year)
    & province_fact["month"].isin(month)
]
if station:
    filtered = filtered[filtered["station_name"].isin(station)]
if level == "ต่ำกว่า 37.5 µg/m³":
    filtered = filtered[filtered["pm25_value"] < 37.5]
elif level == "ตั้งแต่ 37.5 µg/m³":
    filtered = filtered[filtered["pm25_value"] >= 37.5]

daily = (
    filtered.groupby(["full_date", "province"], as_index=False)
    .agg(avg_pm25=("pm25_value", "mean"))
)
exceedance_days = (
    daily[daily["avg_pm25"] >= 37.5]["full_date"].nunique()
)

metric_cols = st.columns(5)
metrics = [
    ("Average PM2.5", f"{filtered['pm25_value'].mean():.1f}" if len(filtered) else "0.0", "µg/m³"),
    ("Maximum PM2.5", f"{filtered['pm25_value'].max():.1f}" if len(filtered) else "0.0", "µg/m³"),
    ("Total Measurements", f"{len(filtered):,}", "records"),
    ("Exceedance Days", f"{exceedance_days:,}", "days"),
    ("Monitored Stations", f"{filtered['station_id'].nunique():,}", "stations"),
]
for column, (label, value, unit) in zip(metric_cols, metrics):
    column.metric(label, value, unit)

if filtered.empty:
    st.warning("ไม่มีข้อมูลตามตัวกรองที่เลือก")
    st.stop()

left, right = st.columns(2)

with left:
    trend = (
        filtered.groupby(
            [pd.Grouper(key="full_date", freq="ME"), "province"], as_index=False
        )
        .agg(avg_pm25=("pm25_value", "mean"))
    )
    fig = px.line(trend, x="full_date", y="avg_pm25",
                  color="province", markers=True, title="แนวโน้ม PM2.5 ตามจังหวัดที่เลือก")
    fig.update_layout(yaxis_title="µg/m³", xaxis_title="")
    st.plotly_chart(fig, use_container_width=True)

with right:
    province_pm = (
        filtered.groupby("province", as_index=False)
        .agg(avg_pm25=("pm25_value", "mean"))
        .sort_values("avg_pm25", ascending=True)
    )
    province_pm["province_display"] = province_pm["province"].map(
        {
            matching_fact_province(name): thai_names.get(name, name)
            for name in selected_provinces
            if matching_fact_province(name) is not None
        }
    )
    fig = px.bar(
        province_pm,
        x="avg_pm25",
        y="province_display",
        orientation="h",
        title="ค่าเฉลี่ย PM2.5 แยกตามจังหวัดที่เลือก",
    )
    fig.update_layout(xaxis_title="µg/m³", yaxis_title="จังหวัด")
    st.plotly_chart(fig, use_container_width=True)

left, right = st.columns(2)

with left:
    hourly = (
        filtered.groupby(["hour", "province"], as_index=False)
        .agg(avg_pm25=("pm25_value", "mean"))
        .sort_values("hour")
    )
    fig = px.area(hourly, x="hour", y="avg_pm25",
                  color="province", title="PM2.5 รายชั่วโมงตามจังหวัดที่เลือก")
    fig.update_layout(yaxis_title="µg/m³", xaxis_title="Hour")
    st.plotly_chart(fig, use_container_width=True)

with right:
    fig = px.scatter(
        filtered,
        x="temperature",
        y="pm25_value",
        color="province",
        hover_data=["humidity", "wind_speed", "station_name"],
        title="Weather vs PM2.5",
        opacity=0.55,
    )
    fig.update_layout(xaxis_title="Temperature (°C)", yaxis_title="PM2.5 (µg/m³)")
    st.plotly_chart(fig, use_container_width=True)

left, right = st.columns(2)

with left:
    fig = px.scatter(
        filtered,
        x="humidity",
        y="pm25_value",
        color="province",
        hover_data=["station_name", "temperature", "wind_speed"],
        title="Humidity vs PM2.5 (descriptive)",
        opacity=0.55,
    )
    fig.update_layout(xaxis_title="Relative humidity (%)", yaxis_title="PM2.5 (µg/m³)")
    st.plotly_chart(fig, use_container_width=True)

with right:
    fig = px.scatter(
        filtered,
        x="wind_speed",
        y="pm25_value",
        color="province",
        hover_data=["station_name", "temperature", "humidity"],
        title="Wind Speed vs PM2.5 (descriptive)",
        opacity=0.55,
    )
    fig.update_layout(xaxis_title="Wind speed (km/h)", yaxis_title="PM2.5 (µg/m³)")
    st.plotly_chart(fig, use_container_width=True)

with st.container():
    fig = px.scatter(
        filtered,
        x="rainfall",
        y="pm25_value",
        color="province",
        hover_data=["station_name", "temperature", "humidity", "wind_speed"],
        title="Rainfall vs PM2.5 (descriptive)",
        opacity=0.55,
    )
    fig.update_layout(xaxis_title="Rainfall (mm/hour)", yaxis_title="PM2.5 (µg/m³)")
    st.plotly_chart(fig, use_container_width=True)

left, right = st.columns(2)

with left:
    station_map = (
        filtered.groupby(
            ["station_name", "province", "latitude", "longitude"], as_index=False
        )
        .agg(avg_pm25=("pm25_value", "mean"))
    )
    fig = px.scatter_map(
        station_map,
        lat="latitude",
        lon="longitude",
        color="avg_pm25",
        size="avg_pm25",
        hover_name="station_name",
        hover_data=["province", "avg_pm25"],
        color_continuous_scale="RdYlGn_r",
        title=f"สถานีตรวจวัด: {province_title}",
        zoom=5,
    )
    fig.update_layout(map_style="open-street-map")
    st.plotly_chart(fig, use_container_width=True)

with right:
    ranking = (
        filtered.groupby("station_name", as_index=False)
        .agg(avg_pm25=("pm25_value", "mean"))
        .sort_values("avg_pm25", ascending=False)
        .head(10)
    )
    fig = px.bar(ranking, x="avg_pm25", y="station_name", orientation="h",
                 title="สถานีที่มีค่า PM2.5 เฉลี่ยสูงสุด")
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(xaxis_title="Average µg/m³", yaxis_title="สถานี")
    st.plotly_chart(fig, use_container_width=True)

st.subheader("Data-driven insights and suggested actions")
if len(filtered):
    station_means = filtered.groupby("station_name")["pm25_value"].mean().sort_values(ascending=False)
    province_means = filtered.groupby("province")["pm25_value"].mean().sort_values(ascending=False)
    monthly_means = filtered.groupby("month")["pm25_value"].mean().sort_values(ascending=False)
    highest_station = station_means.index[0]
    highest_province = province_means.index[0]
    province_display = {
        matching_fact_province(name): thai_names.get(name, name)
        for name in selected_provinces
        if matching_fact_province(name) is not None
    }.get(highest_province, highest_province)
    peak_month = int(monthly_means.index[0])
    high_rate = float((filtered["pm25_value"] >= 37.5).mean() * 100)
    st.markdown(
        f"- **จังหวัดที่มีค่าเฉลี่ยสูงสุดในกลุ่มที่เลือก:** {province_display} "
        f"({province_means.iloc[0]:.1f} µg/m³); "
        f"สถานีเฉลี่ยสูงสุดคือ {highest_station} ({station_means.iloc[0]:.1f} µg/m³).\n"
        f"- **เดือนที่มีค่าเฉลี่ยสูงสุด:** เดือน {peak_month} "
        f"({monthly_means.iloc[0]:.1f} µg/m³); prioritize seasonal readiness "
        "and verify against additional monitoring stations.\n"
        f"- **ค่าที่ตั้งแต่ 37.5 µg/m³:** {high_rate:.1f}% ของข้อมูลที่เลือก. "
        "Review public alerts and mitigation actions when the rate rises."
    )
    st.caption(
        "These are descriptive observations from the selected OpenAQ stations, "
        "not causal conclusions or a complete estimate for all of Thailand."
    )

st.subheader("Data Quality Log")
dq_chart = dq
fig = px.bar(dq_chart, x="rule_id", y="failed_rows", color="action",
             title="Failed Rows by Data Quality Rule")
st.plotly_chart(fig, use_container_width=True)
st.metric("Quarantined source records", f"{quarantine_count:,}")

coverage_scope = province_fact[
    province_fact["year"].isin(year)
    & province_fact["month"].isin(month)
]
if station:
    coverage_scope = coverage_scope[coverage_scope["station_name"].isin(station)]
date_scope = fact[
    fact["province"].isin(selected_fact_provinces)
    & fact["year"].isin(year)
    & fact["month"].isin(month)
]["full_date"].drop_duplicates()
station_scope = coverage_scope[
    ["station_id", "station_name", "province"]
].drop_duplicates()
if not coverage_scope.empty and not date_scope.empty and not station_scope.empty:
    station_days = pd.MultiIndex.from_product(
        [station_scope["station_id"].unique(), date_scope],
        names=["station_id", "full_date"],
    ).to_frame(index=False)
    observed = (
        coverage_scope.groupby(["station_id", "full_date"])
        .size()
        .rename("observed_hours")
        .reset_index()
    )
    completeness = station_days.merge(observed, how="left", on=["station_id", "full_date"])
    completeness["observed_hours"] = completeness["observed_hours"].fillna(0)
    completeness["missing_rate_percent"] = (
        (24 - completeness["observed_hours"]).clip(lower=0) / 24 * 100
    )
    completeness = completeness.merge(
        station_scope, how="left", on="station_id"
    )
    st.metric(
        "Estimated mean missing-hour rate",
        f"{completeness['missing_rate_percent'].mean():.1f}%",
        help="Compares observed station readings with 24 expected hourly slots per day.",
    )
    completeness_by_station = (
        completeness.groupby(["station_name", "province"], as_index=False)
        .agg(missing_rate_percent=("missing_rate_percent", "mean"))
        .sort_values("missing_rate_percent", ascending=True)
    )
    fig = px.bar(
        completeness_by_station,
        x="missing_rate_percent",
        y="station_name",
        color="province",
        orientation="h",
        title="Estimated Missing-hour Rate by Station",
    )
    fig.update_layout(xaxis_title="Estimated missing hours (%)", yaxis_title="")
    st.plotly_chart(fig, use_container_width=True)
