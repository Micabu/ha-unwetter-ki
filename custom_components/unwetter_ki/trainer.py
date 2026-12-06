import os
import json
import math
from datetime import datetime, timedelta
import requests
import pandas as pd

ORDNER = os.path.dirname(os.path.abspath(__file__))
EVENTS_DATEI = os.path.join(ORDNER, "gelernte_ereignisse.json")
MODELL_DATEI = os.path.join(ORDNER, "ki_modell.py")

STANDARD_EREIGNISSE = [
    ["2023-08-26 12:00", "2023-08-27 06:00"],
    ["2024-05-31 18:00", "2024-06-02 18:00"],
    ["2024-09-01 18:00", "2024-09-02 06:00"]
]

def lade_ereignisse():
    if os.path.exists(EVENTS_DATEI):
        try:
            return json.load(open(EVENTS_DATEI, "r", encoding="utf-8"))
        except Exception:
            pass
    return list(STANDARD_EREIGNISSE)

def melde_kritischen_tag():
    events = lade_ereignisse()
    jetzt = datetime.now()
    start = (jetzt - timedelta(hours=6)).strftime("%Y-%m-%d %H:%M")
    ende = (jetzt + timedelta(hours=6)).strftime("%Y-%m-%d %H:%M")
    events.append([start, ende])
    with open(EVENTS_DATEI, "w", encoding="utf-8") as f:
        json.dump(events, f, indent=2)
    return len(events)

def trainiere_modell_neu(lat, lon):
    events = lade_ereignisse()
    host = "archive-api." + "open-meteo.com"
    ende_datum = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d")
    url = f"https://{host}/v1/archive?latitude={lat}&longitude={lon}&start_date=2023-07-01&end_date={ende_datum}&hourly=precipitation,soil_moisture_0_to_7cm,soil_moisture_7_to_28cm&timezone=Europe%2FBerlin&format=csv"
    df = pd.read_csv(url, skiprows=3)
    t = pd.to_datetime(df["time"])
    p = df["precipitation (mm)"].fillna(0)
    b1 = df["soil_moisture_0_to_7cm (m³/m³)"].fillna(0)
    b2 = df["soil_moisture_7_to_28cm (m³/m³)"].fillna(0)
    r3 = p.rolling(3).sum().fillna(0)
    r7 = p.rolling(168).sum().fillna(0)

    ziel = pd.Series(0, index=df.index)
    for s, e in events:
        ziel[(t >= s) & (t <= e) & (r3 > 6.0)] = 1

    krit = df[ziel == 1]
    schw_r3 = float(r3[ziel == 1].quantile(0.25)) if len(krit) > 0 else 12.0
    schw_b1 = float(b1[ziel == 1].quantile(0.25)) if len(krit) > 0 else 0.38

    code = f"""# Automatisch trainiertes KI-Modell ({datetime.now().strftime('%d.%m.%Y %H:%M')})
import math
def score(x):
    p_1h, r_3h, r_7d, b_oben, b_tief = x
    z = -6.0 + (r_3h / {max(1.0, schw_r3):.2f}) * 3.8 + (b_oben / {max(0.1, schw_b1):.3f}) * 2.5 + (p_1h * 0.15) + (r_7d * 0.01)
    prob = 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, z))))
    return [1.0 - prob, prob]
"""
    with open(MODELL_DATEI, "w", encoding="utf-8") as f:
        f.write(code)
    return len(events)
