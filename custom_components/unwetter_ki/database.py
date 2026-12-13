import sqlite3
import requests
import logging
from datetime import datetime, timedelta

_LOGGER = logging.getLogger(__name__)
DB_PATH = "/config/.storage/unwetter_ki_daten.db"

def init_db():
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA journal_mode=WAL;")
    # Wir löschen die Tabelle, falls sie durch einen früheren Test schon existiert
    con.execute("DROP TABLE IF EXISTS weather_data")
    con.execute("""
        CREATE TABLE IF NOT EXISTS weather_data (
            time TEXT,
            sector TEXT,
            precipitation REAL,
            soil_moisture_0 REAL,
            soil_moisture_7 REAL,
            icon_rain REAL,
            ecmwf_rain REAL,
            gfs_rain REAL,
            PRIMARY KEY (time, sector)
        )
    """)
    con.commit()
    con.close()

def update_database(lat, lon):
    init_db()
    con = sqlite3.connect(DB_PATH)
    
    jetzt = datetime.now()
    start_jahr = jetzt.year - 5
    
    d = 3.0 / 111.0
    sectors = {
        "Sünzhausen": (lat, lon),
        "West": (lat - d * 0.3, lon - d * 1.2),
        "Süd": (lat - d * 0.8, lon - d * 0.1)
    }

    # Wir laden die Daten Jahr für Jahr, um Timeouts zu vermeiden
    for jahr in range(start_jahr, jetzt.year + 1):
        start_date = f"{jahr}-01-01"
        end_date = f"{jahr}-12-31" if jahr < jetzt.year else jetzt.strftime("%Y-%m-%d")
        if start_date >= end_date: continue

        _LOGGER.warning(f"Lade historische Daten für das Jahr {jahr}...")
        
        for name, (plat, plon) in sectors.items():
            # 1. Echte Messdaten (Open-Meteo Archive)
            url_arch = f"https://archive-api.open-meteo.com/v1/archive?latitude={plat}&longitude={plon}&start_date={start_date}&end_date={end_date}&hourly=precipitation,soil_moisture_0_to_7cm,soil_moisture_7_to_28cm&timezone=Europe%2FBerlin"
            try:
                res_arch = requests.get(url_arch, timeout=60).json()
                if "hourly" not in res_arch: continue
                h_arch = res_arch["hourly"]
                len_data = len(h_arch["time"])
                
                # 2. Historische Vorhersagen (Open-Meteo Forecast)
                url_fc = f"https://historical-forecast-api.open-meteo.com/v1/forecast?latitude={plat}&longitude={plon}&start_date={start_date}&end_date={end_date}&hourly=precipitation&models=icon_d2,ecmwf_ifs025,gfs_seamless&timezone=Europe%2FBerlin"
                res_fc = requests.get(url_fc, timeout=60).json()
                h_fc = res_fc.get("hourly", {})
                
                # Wir bauen die Daten zusammen (Fallback auf 0.0, falls Modell für das Jahr keine Daten hat)
                for i, t in enumerate(h_arch["time"]):
                    p = h_arch["precipitation"][i] or 0.0
                    b0 = h_arch["soil_moisture_0_to_7cm"][i] or 0.0
                    b7 = h_arch["soil_moisture_7_to_28cm"][i] or 0.0
                    
                    ic = h_fc.get("precipitation_icon_d2", [0.0]*len_data)[i] or 0.0
                    ec = h_fc.get("precipitation_ecmwf_ifs025", [0.0]*len_data)[i] or 0.0
                    gf = h_fc.get("precipitation_gfs_seamless", [0.0]*len_data)[i] or 0.0
                    
                    con.execute(
                        "INSERT OR REPLACE INTO weather_data VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (t, name, p, b0, b7, ic, ec, gf)
                    )
                con.commit()
            except Exception as e:
                _LOGGER.error(f"Fehler beim Datenbank-Update für {name} ({jahr}): {e}")
            
    con.close()
    _LOGGER.warning("Datenbank-Update erfolgreich abgeschlossen!")
