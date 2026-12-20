from datetime import datetime, timedelta


def apply_station_snapshot(
    connection,
    station_id,
    station_name,
    station_type,
    location_key,
    effective_date,
):
    current = connection.execute(
        """
        SELECT station_key, station_name, station_type, location_key, valid_from
        FROM dim_station
        WHERE station_id=? AND is_current=1
        """,
        (station_id,),
    ).fetchone()

    attributes = (station_name, station_type, location_key)
    if current and current[1:4] == attributes:
        return current[0]

    if current:
        start = datetime.strptime(effective_date, "%Y-%m-%d").date()
        previous_start = datetime.strptime(current[4], "%Y-%m-%d").date()
        if start <= previous_start:
            raise ValueError("SCD snapshot date must follow the current version start date")
        connection.execute(
            "UPDATE dim_station SET valid_to=?, is_current=0 "
            "WHERE station_key=?",
            ((start - timedelta(days=1)).isoformat(), current[0]),
        )

    station_key = connection.execute(
        "SELECT COALESCE(MAX(station_key),0)+1 FROM dim_station"
    ).fetchone()[0]
    connection.execute(
        """
        INSERT INTO dim_station
        (station_key,station_id,station_name,station_type,location_key,
         valid_from,valid_to,is_current)
        VALUES (?,?,?,?,?,?,?,1)
        """,
        (
            station_key,
            station_id,
            station_name,
            station_type,
            location_key,
            effective_date,
            "9999-12-31",
        ),
    )
    return station_key
