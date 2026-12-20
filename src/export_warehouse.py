import csv
import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(
    os.environ.get(
        "PM25_DB_PATH",
        str(ROOT / "data" / "warehouse" / "pm25_real.db"),
    )
).resolve()
OUTPUT = ROOT / "data" / "processed"
OLAP_OUTPUT = OUTPUT / "olap_results"

TABLES = [
    "fact_air_quality",
    "dim_date",
    "dim_time",
    "dim_station",
    "dim_location",
    "dim_weather",
    "dim_source",
    "dq_log",
    "quarantine",
    "stg_openaq",
    "stg_weather",
    "stg_airthai",
    "stg_airthai_csv",
    "stg_gistda",
    "agg_daily_air_quality",
    "mart_monthly_air_quality",
]

def export_query(connection, query, path):
    cursor = connection.execute(query)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow([column[0] for column in cursor.description])
        writer.writerows(cursor.fetchall())


def main():
    if not DB_PATH.exists():
        raise SystemExit(f"Warehouse not found: {DB_PATH}")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    OLAP_OUTPUT.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(DB_PATH)
    try:
        for table in TABLES:
            path = OUTPUT / f"{table}.csv"
            export_query(connection, f'SELECT * FROM "{table}"', path)

        with (ROOT / "sql" / "05_olap_queries.sql").open(encoding="utf-8") as handle:
            statements = [item.strip() for item in handle.read().split(";") if item.strip()]
        for index, statement in enumerate(statements, start=1):
            query = "\n".join(
                line for line in statement.splitlines()
                if not line.lstrip().startswith("--")
            ).strip()
            if query:
                export_query(
                    connection,
                    query,
                    OLAP_OUTPUT / f"q{index:02d}_result.csv",
                )

    finally:
        connection.close()

    print(f"Exported Fact, Dimensions, Staging, Mart and OLAP results to {OUTPUT}")


if __name__ == "__main__":
    main()
