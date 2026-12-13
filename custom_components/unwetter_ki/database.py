import sqlite3, requests, logging
from datetime import datetime

_LOGGER = logging.getLogger(__name__)
DB_PATH = "/config/.storage/unwetter_ki_daten.db"

def _ensure_schema(con):
    con.execute("PRAGMA journal_mode=WAL;")
    con.execute("""
        CREATE TABLE IF NOT EXISTS weather_data (
            time TEXT, sector TEXT, precipitation REAL,
            soil_moisture_0 REAL, soil_moisture_7 REAL,
            icon_rain REAL, ecmwf_rain REAL, gfs_rain REAL,
            wind_gusts REAL, pressure_msl REAL,
            PRIMARY KEY (time, sector)
        )
    """)
    cols = [r[1] for r in con.execute("PRAGMA table_info(weather_data)").fetchall()]
    for col in ("wind_gusts", "pressure_msl"):
        if col not in cols:
            con.execute(f"ALTER TABLE weather_data ADD COLUMN {col} REAL DEFAULT 0.0")
    con.commit()

def init_db(db_path=DB_PATH):
    con = sqlite3.connect(db_path)
    _ensure_schema(con)
    con.close()

def _get_sectors(lat, lon):
    d = 3.0 / 111.0
    return {"Sünzhausen": (lat, lon), "West": (lat - d * 0.3, lon - d * 1.2), "Süd": (lat - d * 0.8, lon - d * 0.1)}

def log_live_observation(t_str, sector, precip, sm0, sm7, ic, ec, gf, gusts, press, db_path=DB_PATH):
    con = sqlite3.connect(db_path)
    _ensure_schema(con)
    con.execute("INSERT OR REPLACE INTO weather_data VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (t_str, sector, precip, sm0, sm7, ic, ec, gf, gusts, press))
    con.commit()
    con.close()

def backfill_wind_pressure(lat, lon, db_path=DB_PATH):
    con = sqlite3.connect(db_path)
    _ensure_schema(con)
    jetzt = datetime.now()
    arch_base = "https://archive-api." + "open-meteo." + "com/v1/archive"
    for jahr in range(jetzt.year - 5, jetzt.year + 1):
        s_dt, e_dt = f"{jahr}-01-01", f"{jahr}-12-31" if jahr < jetzt.year else jetzt.strftime("%Y-%m-%d")
        if s_dt >= e_dt: continue
        for name, (plat, plon) in _get_sectors(lat, lon).items():
            try:
                r = requests.get(arch_base, params={"latitude": plat, "longitude": plon, "start_date": s_dt, "end_date": e_dt, "hourly": "wind_gusts_10m,pressure_msl", "timezone": "Europe/Berlin"}, timeout=60).json().get("hourly", {})
                rows = [(r["wind_gusts_10m"][i] or 0.0, r["pressure_msl"][i] or 1013.2, t, name) for i, t in enumerate(r.get("time", []))]
                con.executemany("UPDATE weather_data SET wind_gusts=?, pressure_msl=? WHERE time=? AND sector=?", rows)
                con.commit()
            except Exception as e:
                _LOGGER.error(f"Backfill Fehler {name} ({jahr}): {e}")
    con.close()

def update_database(lat, lon, db_path=DB_PATH):
    con = sqlite3.connect(db_path)
    _ensure_schema(con)
    jetzt = datetime.now()
    arch_base = "https://archive-api." + "open-meteo." + "com/v1/archive"
    fc_base = "https://historical-forecast-api." + "open-meteo." + "com/v1/forecast"
    for jahr in range(jetzt.year - 5, jetzt.year + 1):
        s_dt, e_dt = f"{jahr}-01-01", f"{jahr}-12-31" if jahr < jetzt.year else jetzt.strftime("%Y-%m-%d")
        if s_dt >= e_dt: continue
        for name, (plat, plon) in _get_sectors(lat, lon).items():
            try:
                ha = requests.get(arch_base, params={"latitude": plat, "longitude": plon, "start_date": s_dt, "end_date": e_dt, "hourly": "precipitation,soil_moisture_0_to_7cm,soil_moisture_7_to_28cm,wind_gusts_10m,pressure_msl", "timezone": "Europe/Berlin"}, timeout=60).json().get("hourly", {})
                if not ha: continue
                hf = requests.get(fc_base, params={"latitude": plat, "longitude": plon, "start_date": s_dt, "end_date": e_dt, "hourly": "precipitation", "models": "icon_d2,ecmwf_ifs025,gfs_seamless", "timezone": "Europe/Berlin"}, timeout=60).json().get("hourly", {})
                n = len(ha["time"])
                rows = [(t, name, ha["precipitation"][i] or 0.0, ha["soil_moisture_0_to_7cm"][i] or 0.0, ha["soil_moisture_7_to_28cm"][i] or 0.0, hf.get("precipitation_icon_d2", [0.0]*n)[i] or 0.0, hf.get("precipitation_ecmwf_ifs025", [0.0]*n)[i] or 0.0, hf.get("precipitation_gfs_seamless", [0.0]*n)[i] or 0.0, ha["wind_gusts_10m"][i] or 0.0, ha["pressure_msl"][i] or 1013.2) for i, t in enumerate(ha["time"])]
                con.executemany("INSERT OR REPLACE INTO weather_data VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
                con.commit()
            except Exception as e:
                _LOGGER.error(f"DB-Update Fehler {name} ({jahr}): {e}")
    con.close()
