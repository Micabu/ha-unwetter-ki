"""v2.8.0 Wächter-KI: Prognose-Archiv, Modellgüte gegen echte Messung, schnelles Radar,
Obergrenzen für unmögliche Werte und täglicher Prüfbericht. Nur numpy/pandas/sqlite3.
Grundregel: Der Wächter darf eine Warnung verstärken (nur mit Schalter) oder kommentieren,
aber nie einen Alarm abschwächen."""
import base64, json, logging, os, sqlite3, zlib
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
import requests
from .const import DATEN_DIR

_LOGGER = logging.getLogger(__name__)
TZ = ZoneInfo("Europe/Berlin")
ARCHIV_DB = os.path.join(DATEN_DIR, "pruef_archiv.db")
BERICHT_DIR = os.path.join(DATEN_DIR, "berichte")
GEWICHTE_DATEI = os.path.join(DATEN_DIR, "modellgewichte.json")
BERICHT_DATEI = os.path.join(DATEN_DIR, "pruefbericht.json")
WETTER_DB = "/config/.storage/unwetter_ki_daten.db"
MODELLE = ("icon_d2", "ecmwf_ifs025", "gfs_seamless")
MODELL_NAME = {"icon_d2": "ICON-D2", "ecmwf_ifs025": "ECMWF", "gfs_seamless": "GFS"}
VORLAUF_MAX = 48
AUFBEWAHRUNG_TAGE = None  # Michael 22.12.: KI-Daten nie löschen (vorher 400 Tage); Zahl = Tage bis zur Löschung

# ---------------------------------------------------------------- Obergrenzen (Punkt 4)
GRENZEN = {"regen": (0.0, 150.0), "temp": (-40.0, 45.0), "druck": (900.0, 1080.0), "boeen": (0.0, 250.0),
           "wind": (0.0, 200.0), "feuchte": (0.0, 100.0), "taupunkt": (-50.0, 35.0)}


def begrenze(wert, art, protokoll=None, name=""):
    """Gibt den Wert zurück, wenn er physikalisch möglich ist, sonst None (und notiert den Ausreißer).
    Beispiel 11.12.2026: Regen 6553,5 mm (Fehlwert 65535 des Radars) wurde ungeprüft übernommen."""
    if wert is None:
        return None
    try:
        v = float(wert)
    except (TypeError, ValueError):
        return None
    lo, hi = GRENZEN.get(art, (-1e9, 1e9))
    if np.isnan(v) or v < lo or v > hi:
        if protokoll is not None:
            protokoll.append(f"{name or art}={v:g}")
        return None
    return v


# ---------------------------------------------------------------- Schnelles Radar (Punkt 3)
BS_RADAR = "https://api." + "brightsky." + "dev/radar"


def _radar_matrix(rec, hoehe, breite):
    """precipitation_5 (Einheit 0,01 mm je 5 min) -> numpy-Matrix; 'compressed' = base64+zlib, 2-Byte-Werte."""
    roh = rec.get("precipitation_5")
    if isinstance(roh, list):
        return np.asarray(roh, dtype=float)
    buf = zlib.decompress(base64.b64decode(roh))
    a = np.frombuffer(buf, dtype="<u2").astype(float)
    if a.size != hoehe * breite:
        return None
    a = a.reshape(hoehe, breite)
    if a.max() > 20000:  # falsche Byte-Reihenfolge erkennen
        a = np.frombuffer(buf, dtype=">u2").astype(float).reshape(hoehe, breite)
    return a


def radar_brightsky(punkte, abstand_m=6000, timeout=15):
    """DWD-Radar RV über Bright Sky: 5-Minuten-Werte der letzten Stunde + Vorschau 2 h, je Punkt.
    Rückgabe: ({name: mm/h}, ok, {name: vorschau}). mm/h = max(Summe letzte 60 min, aktuelle Rate)."""
    werte, vorschau, ok_n = {n: 0.0 for n in punkte}, {}, 0
    jetzt = datetime.now(timezone.utc)
    von = (jetzt - timedelta(minutes=65)).strftime("%Y-%m-%dT%H:%M:%SZ")
    bis = (jetzt + timedelta(minutes=125)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for name, (lat, lon) in punkte.items():
        try:
            r = requests.get(BS_RADAR, params={"lat": lat, "lon": lon, "distance": abstand_m, "date": von, "last_date": bis,
                                               "format": "compressed"}, timeout=timeout)
            r.raise_for_status()
            j = r.json()
            bb, pos, recs = j.get("bbox"), j.get("latlon_position"), j.get("radar") or []
            if not (bb and pos and recs):
                continue
            hoehe, breite = bb[2] - bb[0] + 1, bb[3] - bb[1] + 1
            # latlon_position ist relativ zur bbox (z. B. bbox [901,675,907,681], pos x=2.55 y=3.27).
            # Bis v2.9.4 wurde bb abgezogen -> negativer Index -> leeres Fenster -> Radar immer 0,0 (Prüfung 24.12.).
            py, px = float(pos["y"]), float(pos["x"])
            if not (0 <= py < hoehe and 0 <= px < breite):  # Absolutwerte (altes Format) weiter verstehen
                py, px = py - bb[0], px - bb[1]
            zy, zx = int(py), int(px)
            if not (0 <= zy < hoehe and 0 <= zx < breite):
                _LOGGER.warning("Bright-Sky-Radar %s: Position %s außerhalb bbox %s", name, pos, bb)
                continue
            vergangen, kuenftig = [], []
            for rec in recs:
                m = _radar_matrix(rec, hoehe, breite)
                if m is None:
                    continue
                # 3x3 km um den Punkt (wie beim RW-Produkt), Max = vorsichtig
                fenster = m[max(0, zy - 1):zy + 2, max(0, zx - 1):zx + 2]
                v = float(fenster.max()) / 100.0 if fenster.size else 0.0
                v = 0.0 if v > 60 else v  # mehr als 60 mm in 5 min ist ein Fehlwert
                ts = datetime.fromisoformat(str(rec.get("timestamp")).replace("Z", "+00:00"))
                (vergangen if ts <= jetzt else kuenftig).append((ts, v))
            if not vergangen:
                continue
            vergangen.sort(); kuenftig.sort()
            letzte_h = [v for ts, v in vergangen if ts > jetzt - timedelta(minutes=60)]
            summe_60 = round(sum(letzte_h), 1)
            rate = round(vergangen[-1][1] * 12, 1)
            nc60 = round(sum(v for ts, v in kuenftig if ts <= jetzt + timedelta(minutes=60)), 1)
            nc120 = round(sum(v for ts, v in kuenftig), 1)
            alter = (jetzt - vergangen[-1][0]).total_seconds() / 60
            if alter > 30:
                continue  # veraltet
            werte[name] = round(max(summe_60, rate), 1)
            vorschau[name] = {"jetzt_mm_h": rate, "letzte_60min_mm": summe_60, "naechste_60min_mm": nc60,
                              "naechste_120min_mm": nc120, "stand": vergangen[-1][0].astimezone(TZ).strftime("%H:%M")}
            ok_n += 1
        except Exception as err:
            _LOGGER.debug("Bright-Sky-Radar %s: %s", name, err)
    return werte, ok_n > 0, vorschau


# ---------------------------------------------------------------- Prognose-Archiv (Punkt 1)
def _con(pfad=None):
    pfad = pfad or ARCHIV_DB
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    con = sqlite3.connect(pfad, timeout=20)
    con.execute("PRAGMA journal_mode=WAL;")
    con.executescript("""
        CREATE TABLE IF NOT EXISTS prognose (lauf TEXT, ziel TEXT, vorlauf INTEGER,
            icon_d2 REAL, ecmwf_ifs025 REAL, gfs_seamless REAL, mix REAL, temp REAL, boeen REAL, druck REAL,
            PRIMARY KEY (lauf, ziel));
        CREATE TABLE IF NOT EXISTS messung (zeit TEXT PRIMARY KEY, temp REAL, regen_60 REAL, boeen REAL, druck REAL);
        CREATE TABLE IF NOT EXISTS boeen_std (zeit TEXT PRIMARY KEY, boeen REAL);
        CREATE TABLE IF NOT EXISTS entscheidung (zeit TEXT PRIMARY KEY, ampel TEXT, begr TEXT, max_1h REAL, max_r3h REAL,
            max_boeen REAL, risiko REAL, radar_heim REAL, radar_nc60 REAL, plausi TEXT, ausreisser INTEGER, vertrauen INTEGER,
            analog INTEGER, hochgestuft INTEGER);
        CREATE INDEX IF NOT EXISTS ix_prog_ziel ON prognose(ziel);
    """)
    return con


def _lokal(ts):
    """ISO-Zeit (mit/ohne Zone) -> lokale Zeit Europe/Berlin ohne Zone, Format JJJJ-MM-TTTHH:MM."""
    d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    if d.tzinfo is not None:
        d = d.astimezone(TZ).replace(tzinfo=None)
    return d.strftime("%Y-%m-%dT%H:%M")


def archiviere(serien, idx_now, gewichte, station, entscheidung, pfad=None):
    """Einmal pro Stunde die Vorhersage der nächsten 48 h, bei jedem Lauf Messung + Entscheidung speichern."""
    con = _con(pfad)
    try:
        t = serien["t"]
        lauf = t[idx_now].strftime("%Y-%m-%dT%H:00")
        if not con.execute("SELECT 1 FROM prognose WHERE lauf=? LIMIT 1", (lauf,)).fetchone():
            w_s = max(1e-6, sum(gewichte.values()))
            rows = []
            for k in range(1, VORLAUF_MAX + 1):
                i = idx_now + k
                if i >= len(t):
                    break
                m = {mod: float(serien[mod].iloc[i]) for mod in MODELLE}
                mix = sum(gewichte.get(mod, 0) * m[mod] for mod in MODELLE) / w_s
                rows.append((lauf, t[i].strftime("%Y-%m-%dT%H:00"), k, m["icon_d2"], m["ecmwf_ifs025"], m["gfs_seamless"],
                             round(mix, 2), float(serien["temp"].iloc[i]), float(serien["boeen"].iloc[i]), float(serien["druck"].iloc[i])))
            con.executemany("INSERT OR IGNORE INTO prognose VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
        if station and station.get("zeit") and station.get("temp") is not None:
            con.execute("INSERT OR REPLACE INTO messung VALUES (?,?,?,?,?)",
                        (_lokal(station["zeit"]), station.get("temp"), station.get("regen_60min"), station.get("boeen"), station.get("druck")))
            if station.get("boeen_60min") is not None:
                con.execute("INSERT OR REPLACE INTO boeen_std VALUES (?,?)", (_lokal(station["zeit"]), station["boeen_60min"]))
        e = entscheidung
        con.execute("INSERT OR REPLACE INTO entscheidung VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (datetime.now().strftime("%Y-%m-%dT%H:%M"), e.get("ampel"), (e.get("begr") or "")[:300], e.get("max_1h"), e.get("max_r3h"),
                     e.get("max_boeen"), e.get("risiko"), e.get("radar_heim"), e.get("radar_nc60"), e.get("plausi"), e.get("ausreisser", 0),
                     e.get("vertrauen"), e.get("analog"), int(bool(e.get("hochgestuft")))))
        con.commit()
    finally:
        con.close()


def aufraeumen(pfad=None):
    if not AUFBEWAHRUNG_TAGE:
        return
    con = _con(pfad)
    try:
        grenze = (datetime.now() - timedelta(days=AUFBEWAHRUNG_TAGE)).strftime("%Y-%m-%dT%H:%M")
        for tab, sp in (("prognose", "ziel"), ("messung", "zeit"), ("boeen_std", "zeit"), ("entscheidung", "zeit")):
            con.execute(f"DELETE FROM {tab} WHERE {sp} < ?", (grenze,))
        con.commit()
    finally:
        con.close()


# ---------------------------------------------------------------- Modellgüte + Gewichte (Punkt 2)
def _vergleich(con, von, bis, vorlauf_max):
    """Prognose (Ziel-Stunde) gegen Stationsmessung zur vollen Stunde (Regen der Stunde davor = Open-Meteo-Konvention).
    Böen: Höchstwert der letzten 60 Minuten, denn auch die Vorhersage nennt den Stundenhöchstwert (bis v2.9.6: nur 10 Minuten)."""
    q = """SELECT p.ziel, p.vorlauf, p.icon_d2, p.ecmwf_ifs025, p.gfs_seamless, p.mix, p.temp, p.boeen, p.druck,
                  m.regen_60, m.temp AS m_temp, b.boeen AS m_boeen, m.druck AS m_druck
           FROM prognose p JOIN messung m ON m.zeit = p.ziel LEFT JOIN boeen_std b ON b.zeit = p.ziel
           WHERE p.ziel >= ? AND p.ziel < ? AND p.vorlauf <= ?"""
    return pd.read_sql_query(q, con, params=(von, bis, vorlauf_max))


def modell_guete(tage=30, vorlauf_max=6, schwelle=0.5, pfad=None, bis=None):
    """Treffsicherheit je Modell der letzten `tage` gegen die DWD-Station Weihenstephan."""
    bis = bis or datetime.now()
    con = _con(pfad)
    try:
        df = _vergleich(con, (bis - timedelta(days=tage)).strftime("%Y-%m-%dT%H:%M"), bis.strftime("%Y-%m-%dT%H:%M"), vorlauf_max)
    finally:
        con.close()
    df = df.dropna(subset=["regen_60"])
    erg = {"stunden": int(df["ziel"].nunique()), "regenstunden": int(df.groupby("ziel")["regen_60"].first().ge(schwelle).sum()) if len(df) else 0,
           "modelle": {}, "zeitraum_tage": tage}
    for mod in MODELLE + ("mix",):
        if not len(df):
            break
        g = df.groupby("ziel").agg(p=(mod, "mean"), o=("regen_60", "first"))
        tr = int(((g.p >= schwelle) & (g.o >= schwelle)).sum()); ve = int(((g.p < schwelle) & (g.o >= schwelle)).sum())
        fa = int(((g.p >= schwelle) & (g.o < schwelle)).sum())
        nass = g[(g.p >= schwelle) | (g.o >= schwelle)]
        erg["modelle"][mod] = {"treffer": tr, "verpasst": ve, "fehlalarm": fa,
                               "csi": round(tr / max(1, tr + ve + fa), 3),
                               "mae_nass": round(float((nass.p - nass.o).abs().mean()), 2) if len(nass) else None,
                               "bias": round(float((g.o.sum() + 2.0) / (g.p.sum() + 2.0)), 3)}
    return erg


def modellgewichte(guete, nutzer):
    """Mischt die eingestellten Gewichte (Vorwissen) mit der gemessenen Treffsicherheit.
    Anteil der Messung wächst mit der Zahl der Regenstunden: 0 bei < 5, höchstens 80 % ab 40 Stunden."""
    n = guete.get("regenstunden", 0)
    anteil = 0.0 if n < 5 else min(0.8, n / 50.0)
    nutzer_s = max(1e-6, sum(nutzer.values()))
    prior = {m: nutzer.get(m, 0) / nutzer_s for m in MODELLE}
    skill = {m: (guete.get("modelle", {}).get(m, {}).get("csi") or 0.0) + 0.05 for m in MODELLE}
    sk_s = sum(skill.values())
    skill = {m: v / sk_s for m, v in skill.items()}
    w = {m: round(100 * ((1 - anteil) * prior[m] + anteil * skill[m]), 1) for m in MODELLE}
    bias = {m: round(min(1.5, max(0.6, guete.get("modelle", {}).get(m, {}).get("bias", 1.0))), 3) if anteil > 0 else 1.0 for m in MODELLE}
    return {"gewichte": w, "anteil_messung_pct": round(anteil * 100), "regenstunden": n, "bias": bias,
            "stand": datetime.now().strftime("%d.%m.%Y %H:%M")}


def lade_gewichte():
    try:
        with open(GEWICHTE_DATEI, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


# ---------------------------------------------------------------- Ähnliche Wetterlagen (Wächter-KI)
_ANALOG_CACHE = {"tag": None, "X": None, "lab": None, "zeit": None, "skala": None}


def _lade_analog(ereignisse, sektor="Sünzhausen"):
    tag = datetime.now().strftime("%Y-%m-%d")
    if _ANALOG_CACHE["tag"] == tag:
        return _ANALOG_CACHE
    con = sqlite3.connect(WETTER_DB, timeout=20)
    try:
        df = pd.read_sql_query("SELECT time, precipitation, soil_moisture_0, wind_gusts, pressure_msl FROM weather_data WHERE sector=? ORDER BY time",
                               con, params=(sektor,))
    finally:
        con.close()
    if len(df) < 24 * 60:
        _ANALOG_CACHE.update(tag=tag, X=None)
        return _ANALOG_CACHE
    df["time"] = pd.to_datetime(df["time"])
    df = df.drop_duplicates("time").set_index("time").sort_index()
    p = df["precipitation"].fillna(0).clip(0, 150)
    vor = lambda s, n, f: getattr(s[::-1].rolling(n, min_periods=1), f)()[::-1]  # Fenster nach vorne
    r3 = p.rolling(3, min_periods=1).sum()
    dp = (df["pressure_msl"].shift(3) - df["pressure_msl"]).clip(lower=0).fillna(0)
    X = np.column_stack([vor(r3, 24, "max"), vor(p, 24, "sum"), df["soil_moisture_0"].fillna(0), vor(df["wind_gusts"].fillna(0), 24, "max"), vor(dp, 24, "max")])
    lab = np.zeros(len(df), dtype=bool)
    for a, b in ereignisse:
        try:
            lab |= (df.index >= pd.Timestamp(a) - pd.Timedelta(hours=12)) & (df.index <= pd.Timestamp(b))
        except Exception:
            pass
    skala = np.maximum(X.std(axis=0), [1.0, 2.0, 0.02, 5.0, 1.0])
    _ANALOG_CACHE.update(tag=tag, X=X, lab=lab, zeit=df.index, skala=skala)
    return _ANALOG_CACHE


def aehnliche_lagen(merkmale, ereignisse, k=20, abstand_h=48):
    """Sucht in 5 Jahren Daten die k ähnlichsten Lagen (je mind. 48 h auseinander) und zählt, wie viele zu einem
    bekannten Flut-Ereignis gehörten. merkmale: rain_3h, rain_24h, soil_moisture_0, wind_gusts_max, pressure_drop_3h."""
    try:
        c = _lade_analog(ereignisse)
        if c["X"] is None:
            return {"anteil_pct": None, "text": "Zu wenig Verlaufsdaten"}
        x = np.array([merkmale.get("rain_3h", 0), merkmale.get("rain_24h", 0), merkmale.get("soil_moisture_0", 0),
                      merkmale.get("wind_gusts_max", 0), merkmale.get("pressure_drop_3h", 0)], dtype=float)
        if x[1] < 5.0:
            return {"anteil_pct": 0, "text": "Kaum Regen erwartet, keine gefährliche Vergleichslage"}
        d = np.sqrt((((c["X"] - x) / c["skala"]) ** 2).sum(axis=1))
        gewaehlt, zeiten = [], c["zeit"]
        for i in np.argsort(d):
            if all(abs((zeiten[i] - zeiten[j]).total_seconds()) > abstand_h * 3600 for j in gewaehlt):
                gewaehlt.append(i)
            if len(gewaehlt) >= k:
                break
        flut = [i for i in gewaehlt if c["lab"][i]]
        anteil = round(100 * len(flut) / max(1, len(gewaehlt)))
        beisp = ", ".join(zeiten[i].strftime("%d.%m.%Y") for i in flut[:3])
        txt = f"{len(flut)} von {len(gewaehlt)} ähnlichen Lagen endeten mit Überflutung" + (f" (z. B. {beisp})" if beisp else "")
        return {"anteil_pct": anteil, "text": txt, "aehnlichste": [zeiten[i].strftime("%Y-%m-%d %H:00") for i in gewaehlt[:5]]}
    except Exception as err:
        _LOGGER.debug("Analog-Suche: %s", err)
        return {"anteil_pct": None, "text": "Vergleich nicht möglich"}


# ---------------------------------------------------------------- Bewertung jedes Laufs
def bewerte_lauf(ampel, plausi_stufe, radar_ok, station_ok, modelle_3h, schwellen, werte, analog, ausreisser):
    """Vertrauen in die aktuelle Ampel (0-100 %) + Zeugnis je Datenquelle + Begründung."""
    v, gruende = 100, []
    if plausi_stufe == "ROT":
        v -= 40; gruende.append("Kontrolllicht ROT")
    elif plausi_stufe == "GELB":
        v -= 20; gruende.append("Kontrolllicht GELB")
    if not radar_ok:
        v -= 10; gruende.append("Radar fehlt")
    if not station_ok:
        v -= 10; gruende.append("Station fehlt")
    if ausreisser:
        v -= 10; gruende.append(f"{ausreisser} unmögliche Werte aussortiert")
    vals = [x for x in modelle_3h.values() if x is not None]
    if len(vals) >= 2 and max(vals) >= 2.0 and (max(vals) - min(vals)) >= max(3.0, 0.6 * max(vals)):
        v -= 15; gruende.append("Wettermodelle uneinig")
    for name, (wert, grenze) in {"Regen 1h": (werte.get("max_1h", 0), schwellen.get("regen_1h_alarm")),
                                 "Regen 3h": (werte.get("max_r3h", 0), schwellen.get("regen_alarm")),
                                 "Böen": (werte.get("max_boeen", 0), schwellen.get("sturm_alarm"))}.items():
        if grenze and 0.8 * grenze <= (wert or 0) < 1.2 * grenze:
            v -= 15; gruende.append(f"{name} knapp an der Alarmgrenze")
            break
    a = (analog or {}).get("anteil_pct")
    if a is not None and a >= 30 and ampel == "GRUEN":
        v -= 20; gruende.append("ähnliche frühere Lagen waren gefährlich")
    v = int(max(10, min(100, v)))
    zeugnis = {"Wettermodelle": 100 if len(vals) == 3 else (60 if vals else 0), "Radar": 100 if radar_ok else 0,
               "Station": 100 if station_ok else 0, "Kontrolllicht": {"GRUEN": 100, "GELB": 60, "ROT": 20}.get(plausi_stufe, 50)}
    return {"vertrauen_pct": v, "gruende": gruende or ["Alle Quellen da und einig"], "zeugnis": zeugnis}


# ---------------------------------------------------------------- Selbstkontrolle jeder Entscheidung (v3.0.0)
SCHWERER_STURM = ("SCHWERE STURM", "SCHWEREN STURM", "ORKAN")  # reicht allein für ROT (bewusst eigene Liste, unabhängig von STURM_ROT)
AMTLICH_AKUT = ("GEWITTER", "HAGEL", "STURM", "ORKAN", "GLATTEIS")  # Regen und Tauwetter: eigene Regel mit leiser Vorwarnung
FLATTERN_AB, ROT_DAUER_H = 4, 12


def letzte_ampeln(stunden=ROT_DAUER_H + 1, pfad=None):
    """Ampeln der letzten Stunden aus dem Archiv, älteste zuerst: [(Zeit, Ampel)]."""
    con = _con(pfad)
    try:
        ab = (datetime.now() - timedelta(hours=stunden)).strftime("%Y-%m-%dT%H:%M")
        return [(datetime.strptime(z, "%Y-%m-%dT%H:%M"), a) for z, a in con.execute("SELECT zeit, ampel FROM entscheidung WHERE zeit >= ? ORDER BY zeit", (ab,))]
    finally:
        con.close()


def pruefe_entscheidung(ampel, orte, radar, nc60, messung, cape, dwd, s, boeen_faktor, boden_extrem, glatt_eigen, gelb_gruende, verlauf, dwd_grund=""):
    """Rechnet jede Ampel unabhängig aus den Einzelwerten nach und meldet Widersprüche. Senkt oder hebt die Ampel nie.
    Anlass 27.12.2026: ROT "Schwere Böen bis 29 km/h (Schwelle 82)" fiel niemandem auf, weil nur die Daten geprüft wurden."""
    funde = []
    melde = lambda check, stufe, text: funde.append({"check": check, "stufe": stufe, "text": text})
    z = lambda x: f"{x:.1f}".rstrip("0").rstrip(".").replace(".", ",")
    nah = [v for k, v in orte.items() if not k.startswith("Fern")] or list(orte.values())
    hoch = lambda feld, menge: max((float(v.get(feld) or 0) for v in menge), default=0.0)
    regen_1h = max(hoch("regen_1h_mm", nah), messung[1], nc60 if max(radar.values(), default=0) >= 5 else 0)
    regen_3h, regen_24h, boeen = hoch("regen_3h_mm", nah), hoch("regen_24h_mm", nah), max(round(hoch("boeen_kmh", nah) * max(1.0, boeen_faktor), 1), messung[0])
    risiko, boden = hoch("regen_risiko_prozent", nah), hoch("bodensaettigung_prozent", orte.values())
    zahlen = [regen_1h, regen_3h, regen_24h, boeen, risiko, boden, cape] + [s[k] for k in ("regen_1h_alarm", "regen_alarm", "sturm_alarm", "sturm_hinweis", "regen_hinweis", "boden_schwelle")]
    if not all(np.isfinite(float(x)) for x in zahlen):
        melde("Rechenwerte", "ROT", "Ein Wert ist keine gültige Zahl, die Ampel ist nicht verlässlich")
        return funde
    g1, g3 = (min(s["regen_1h_alarm"], 12.0), min(s["regen_alarm"], 18.0)) if boden_extrem else (s["regen_1h_alarm"], s["regen_alarm"])
    if s["sturm_hinweis"] >= s["sturm_alarm"] or s["regen_hinweis"] >= s["regen_alarm"]:
        melde("Schwellen", "GELB", "Einstellung prüfen: Eine Hinweis-Schwelle liegt über der Alarm-Schwelle")
    eigene = [txt for an, txt in (
        (regen_1h >= g1, f"Regen {z(regen_1h)} mm/h (Grenze {z(g1)})"), (regen_3h >= g3, f"Regen {z(regen_3h)} mm in 3 h (Grenze {z(g3)})"),
        (boden >= s["boden_schwelle"] and regen_24h >= s.get("dauerregen_alarm", 45.0), f"Dauerregen {z(regen_24h)} mm in 24 h"),
        (boeen >= s["sturm_alarm"], f"Böen {z(boeen)} km/h (Grenze {z(s['sturm_alarm'])})"),
        (cape >= 1500 and (regen_3h >= 3 or regen_1h >= 2), "Gewitterenergie und Regen"),
        (risiko >= 80 and (regen_3h >= 8 or regen_1h >= 5), f"KI-Risiko {z(risiko)} %"), (glatt_eigen == "ROT", "Glatteis")) if an]
    akut = [x for x in dwd if not x.get("spaeter")]
    werte = f"Eigene Werte: Böen {z(boeen)} km/h (Grenze {z(s['sturm_alarm'])}), Regen {z(regen_1h)} mm/h (Grenze {z(g1)})"
    # Sturmnacht 01./02.01.2027: ROT war richtig, trotzdem kam mehrmals "bitte prüfen". Gilt eine amtliche Warnung vor schwerem Sturm, ist ROT begründet
    sturm_amtlich = any(w in f"{x['event']} {x['headline']}".upper() for x in akut if not x.get("vorab") for w in SCHWERER_STURM)
    if ampel == "ROT" and not eigene and not sturm_amtlich:
        if akut and dwd_grund: melde("Entscheidung", "GELB", f"ROT nur wegen der DWD-Warnung. {dwd_grund} Nächste 3 Stunden: {werte}. Bitte prüfen")
        elif akut: melde("Entscheidung", "GELB", f"ROT nur wegen der DWD-Warnung „{akut[0]['headline']}“. {werte}. Bitte prüfen")
        else: melde("Entscheidung", "ROT", f"ROT ohne erkennbaren Grund. {werte}. Bitte prüfen")
    elif ampel != "ROT" and eigene:
        melde("Entscheidung", "ROT", f"Alarm fehlt: {', '.join(eigene)}, die Ampel steht aber nicht auf ROT. Bitte prüfen")
    elif ampel == "GRUEN" and (gelb_gruende or dwd):
        melde("Entscheidung", "GELB", f"Ampel GRÜN, obwohl etwas dagegen spricht: {', '.join(gelb_gruende) or dwd[0]['headline']}")
    elif ampel == "GELB" and not gelb_gruende:
        melde("Entscheidung", "GELB", f"GELB ohne erkennbaren Grund. {werte}")
    amtlich = next((x for x in akut if x.get("unwetter") and any(w in (x["event"] + x["headline"]).upper() for w in AMTLICH_AKUT)), None)
    if amtlich and ampel != "ROT":
        melde("Amtliches Unwetter", "GELB", f"Der DWD stuft die Lage als Unwetter ein („{amtlich['headline']}“), der Wächter nicht. {werte}. Bitte prüfen")
    jetzt = datetime.now()
    kurz = [a for t, a in verlauf if t >= jetzt - timedelta(hours=3)] + [ampel]
    wechsel = sum(a != b for a, b in zip(kurz, kurz[1:]))
    if wechsel >= FLATTERN_AB:
        melde("Wechsel", "GELB", f"Die Ampel hat in 3 Stunden {wechsel}-mal gewechselt")
    lang = [(t, a) for t, a in verlauf if t >= jetzt - timedelta(hours=ROT_DAUER_H, minutes=15)]
    if ampel == "ROT" and not sturm_amtlich and lang and all(a == "ROT" for _, a in lang) and lang[0][0] <= jetzt - timedelta(hours=ROT_DAUER_H - 0.5):
        melde("Dauer", "GELB", f"ROT seit über {ROT_DAUER_H - 1} Stunden. Bitte prüfen, ob das noch stimmt")
    return funde


# ---------------------------------------------------------------- Täglicher Prüfbericht (Wächter-KI)
STUFE_RANG = {"GRUEN": 0, "GELB": 1, "ORANGE": 2, "ROT": 3}


def _phasen(ent):
    out = []
    for r in ent.itertuples():
        if not out or out[-1]["ampel"] != r.ampel:
            out.append({"ampel": r.ampel, "von": r.zeit, "bis": r.zeit, "begr": r.begr or "", "hoch": 0})
        out[-1]["bis"] = r.zeit
        out[-1]["hoch"] = max(out[-1]["hoch"], int(r.hochgestuft or 0))
    return out


def tagesbericht(tag=None, schwellen=None, pfad=None):
    """Prüft einen Kalendertag (Standard: gestern): Verfügbarkeit, Ampel-Entscheidungen gegen Messung,
    Vorhersage gegen Messung je Modell und Vorlauf, Ausreißer, Kontrolllicht. Ergebnis als dict mit Note 0-100."""
    schwellen = schwellen or {}
    tag = tag or (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    t0 = datetime.strptime(tag, "%Y-%m-%d"); t1 = t0 + timedelta(days=1)
    s0, s1 = t0.strftime("%Y-%m-%dT%H:%M"), t1.strftime("%Y-%m-%dT%H:%M")
    con = _con(pfad)
    try:
        ent = pd.read_sql_query("SELECT * FROM entscheidung WHERE zeit >= ? AND zeit < ? ORDER BY zeit", con, params=(s0, s1))
        mes = pd.read_sql_query("SELECT * FROM messung WHERE zeit >= ? AND zeit < ? ORDER BY zeit",
                                con, params=((t0 - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"), (t1 + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")))
        vgl = _vergleich(con, s0, s1, VORLAUF_MAX)
        erster = (con.execute("SELECT MIN(zeit) FROM entscheidung").fetchone() or [None])[0]
    finally:
        con.close()
    note, punkte = 100, []
    b = {"datum": tag, "erstellt": datetime.now().strftime("%d.%m.%Y %H:%M"), "laeufe": int(len(ent))}
    # Archiv erst an diesem Tag gestartet (Einbau): nur die Zeit ab dem ersten Lauf zählt
    soll = 144
    if erster and s0 <= erster < s1:
        soll = max(1, int((t1 - datetime.strptime(erster, "%Y-%m-%dT%H:%M")).total_seconds() // 600))
        b["hinweis"] = f"Archiv läuft erst seit {erster[11:]} Uhr"
    verf = round(min(100.0, 100 * len(ent) / soll), 1)
    b["verfuegbarkeit_pct"] = verf
    if verf < 95:
        note -= min(25, int((100 - verf) * 1.5)); punkte.append(f"Nur {len(ent)} von {soll} Läufen ({verf} %)")
    # Ampel-Phasen gegen Messung
    phasen, fragl = _phasen(ent) if len(ent) else [], 0
    mes["dt"] = pd.to_datetime(mes["zeit"]) if len(mes) else pd.Series(dtype="datetime64[ns]")
    for p in phasen:
        a, z = pd.Timestamp(p["von"]) - pd.Timedelta(hours=1), pd.Timestamp(p["bis"]) + pd.Timedelta(hours=3)
        f = mes[(mes["dt"] >= a) & (mes["dt"] <= z)] if len(mes) else mes
        rad = ent[(ent["zeit"] >= p["von"]) & (ent["zeit"] <= p["bis"])]["radar_heim"].max() if len(ent) else None
        mr = f["regen_60"].max() if len(f) else np.nan; mb = f["boeen"].max() if len(f) else np.nan; mt = f["temp"].min() if len(f) else np.nan
        kand = [float(x) for x in (mr, rad) if x is not None and x == x]
        regen = max(kand) if kand else np.nan
        bg = p["begr"]
        if not len(f):
            u = "nicht prüfbar (keine Messung)"
        elif p["ampel"] == "GRUEN":
            u = "VERPASST? Messung über GELB-Schwelle" if ((mb or 0) >= schwellen.get("sturm_hinweis", 60) or (regen or 0) >= 5) else "ok"
        elif p["ampel"] == "ROT":
            ok = (regen or 0) >= 0.5 * schwellen.get("regen_1h_alarm", 20) or (mb or 0) >= 0.8 * schwellen.get("sturm_alarm", 85) or (("Glatt" in bg or "Eis" in bg) and (mt or 9) <= 1)
            u = "bestätigt" if ok else "FEHLALARM? Messung deutlich unter ROT-Niveau"
        elif ("Glätte" in bg or "Frost" in bg) and "DWD" not in bg:
            u = "bestätigt (Frost gemessen)" if (mt if mt == mt else 9) <= 1.0 else f"fraglich: Tiefstwert {mt:.1f} °C"
        elif "DWD" in bg:
            u = "amtliche Warnung übernommen"
        else:
            u = "bestätigt" if ((regen or 0) >= 2 or (mb or 0) >= 0.8 * schwellen.get("sturm_hinweis", 60)) else "vorsorglich"
        if u.startswith(("VERPASST", "FEHLALARM", "fraglich")):
            fragl += 1
        p.update({"urteil": u, "regen_max": None if regen != regen else round(float(regen), 1),
                  "boeen_max": None if mb != mb else round(float(mb), 1), "temp_min": None if mt != mt else round(float(mt), 1)})
    b["phasen"] = phasen
    b["fragliche_entscheidungen"] = fragl
    if fragl:
        note -= min(30, fragl * 10); punkte.append(f"{fragl} Ampel-Entscheidung(en) fraglich")
    wechsel = max(0, len(phasen) - 1)
    flattern = sum(1 for p in phasen[1:-1] if (pd.Timestamp(p["bis"]) - pd.Timestamp(p["von"])).total_seconds() <= 1800)
    b.update(ampel_wechsel=wechsel, flattern=flattern)
    if flattern:
        note -= min(10, 3 * flattern); punkte.append(f"Ampel {flattern}x kurz hin und her")
    # Vorhersage gegen Messung
    gueteb = {}
    if len(vgl):
        vgl["lb"] = pd.cut(vgl["vorlauf"], [0, 3, 6, 12, 24, 48], labels=["1-3 h", "4-6 h", "7-12 h", "13-24 h", "25-48 h"])
        for var, mv in (("temp", "m_temp"), ("boeen", "m_boeen"), ("druck", "m_druck"), ("mix", "regen_60")):
            e = (vgl[var] - vgl[mv]).dropna()
            if len(e):
                gueteb[var] = {"mae": round(float(e.abs().mean()), 2), "bias": round(float(e.mean()), 2),
                               "je_vorlauf": {str(k): round(float(v.abs().mean()), 2) for k, v in (vgl[var] - vgl[mv]).groupby(vgl["lb"], observed=True)}}
        kurz = vgl[vgl["vorlauf"] <= 6].dropna(subset=["regen_60"])
        if len(kurz):
            for mod in MODELLE + ("mix",):
                g = kurz.groupby("ziel").agg(p=(mod, "mean"), o=("regen_60", "first"))
                gueteb.setdefault("regen", {})[mod] = {"treffer": int(((g.p >= .5) & (g.o >= .5)).sum()), "verpasst": int(((g.p < .5) & (g.o >= .5)).sum()),
                                                       "fehlalarm": int(((g.p >= .5) & (g.o < .5)).sum())}
            ver = gueteb["regen"]["mix"]["verpasst"]
            if ver:
                note -= min(15, 4 * ver); punkte.append(f"{ver} Regenstunde(n) nicht vorhergesagt")
        if "temp" in gueteb and abs(gueteb["temp"]["bias"]) >= 1.5:
            note -= 5; punkte.append(f"Temperatur im Schnitt {gueteb['temp']['bias']:+.1f} °C daneben")
    b["vorhersage"] = gueteb
    aus = int(ent["ausreisser"].fillna(0).sum()) if len(ent) else 0
    b["ausreisser"] = aus
    if aus:
        note -= min(10, aus); punkte.append(f"{aus} unmögliche Werte aussortiert")
    pl = ent["plausi"].value_counts().to_dict() if len(ent) else {}
    b["kontrolllicht"] = pl
    if pl.get("ROT"):
        note -= 10; punkte.append(f"Kontrolllicht {pl['ROT']}x ROT")
    elif pl.get("GELB", 0) > 12:
        note -= 5; punkte.append(f"Kontrolllicht {pl['GELB']}x GELB")
    b["vertrauen_mittel"] = int(ent["vertrauen"].dropna().mean()) if len(ent) and ent["vertrauen"].notna().any() else None
    b["hochgestuft"] = int(ent["hochgestuft"].fillna(0).sum()) if len(ent) else 0
    b["note"] = int(max(0, note))
    b["stufe"] = "GRUEN" if b["note"] >= 80 else ("GELB" if b["note"] >= 60 else "ROT")
    b["punkte"] = punkte or ["Keine Auffälligkeiten"]
    b["text"] = f"Note {b['note']}/100: " + "; ".join(b["punkte"])
    return b


def bericht_markdown(b):
    z = [f"# Wächter-KI Prüfbericht {datetime.strptime(b['datum'], '%Y-%m-%d'):%d.%m.%Y}", "",
         f"**Note {b['note']}/100 ({b['stufe']})** · {b['laeufe']} Läufe · Verfügbarkeit {b['verfuegbarkeit_pct']} %", ""]
    z += [f"- {p}" for p in b["punkte"]] + ["", "## Ampel-Entscheidungen", "", "| Von | Bis | Ampel | Urteil |", "| --- | --- | --- | --- |"]
    z += [f"| {p['von'][11:]} | {p['bis'][11:]} | {p['ampel']} | {p.get('urteil', '')} |" for p in b["phasen"]]
    v = b.get("vorhersage", {})
    if v:
        z += ["", "## Vorhersage gegen Messung (DWD Weihenstephan)", ""]
        for k, n in (("temp", "Temperatur °C"), ("boeen", "Böen km/h"), ("druck", "Luftdruck hPa"), ("mix", "Regen mm/h")):
            if k in v:
                z.append(f"- {n}: mittlere Abweichung {v[k]['mae']} (Tendenz {v[k]['bias']:+})")
        for mod, r in (v.get("regen") or {}).items():
            z.append(f"- Regen {MODELL_NAME.get(mod, 'KI-Mischung')}: getroffen {r['treffer']}, verpasst {r['verpasst']}, Fehlmeldung {r['fehlalarm']}")
    return "\n".join(z) + "\n"


def tagesjob(nutzer_gewichte, schwellen):
    """06:05 Uhr: Bericht für gestern, Modellgewichte neu, Archiv aufräumen. Gibt den Bericht zurück."""
    b = tagesbericht(schwellen=schwellen)
    gu = modell_guete()
    g = modellgewichte(gu, nutzer_gewichte)
    g["guete"] = gu.get("modelle", {})
    b["modellgewichte"] = g
    os.makedirs(BERICHT_DIR, exist_ok=True)
    with open(os.path.join(BERICHT_DIR, f"bericht-{b['datum']}.md"), "w", encoding="utf-8") as f:
        f.write(bericht_markdown(b))
    for pfad, inhalt in ((BERICHT_DATEI, b), (GEWICHTE_DATEI, g), (os.path.join(BERICHT_DIR, f"bericht-{b['datum']}.json"), b)):
        tmp = pfad + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(inhalt, f, ensure_ascii=False, indent=1, default=str)
        os.replace(tmp, pfad)
    aufraeumen()
    return b


def lade_bericht():
    try:
        with open(BERICHT_DATEI, encoding="utf-8") as f:
            b = json.load(f)
        return {k: b.get(k) for k in ("datum", "erstellt", "note", "stufe", "punkte", "text", "verfuegbarkeit_pct",
                                      "fragliche_entscheidungen", "vertrauen_mittel", "modellgewichte", "vorhersage", "phasen")}
    except Exception:
        return {}


# ---------------------------------------------------------------- Archiv-Ansicht in Home Assistant
def bericht_tage(max_n=90):
    """Verfügbare Berichtstage, neueste zuerst, als TT.MM.JJJJ (für die Auswahl in HA)."""
    try:
        tage = sorted((f[8:18] for f in os.listdir(BERICHT_DIR) if f.startswith("bericht-") and f.endswith(".json")), reverse=True)
        return [datetime.strptime(t, "%Y-%m-%d").strftime("%d.%m.%Y") for t in tage[:max_n]]
    except Exception:
        return []


def lade_archiv_bericht(tag=None):
    """Bericht eines Tages (TT.MM.JJJJ oder JJJJ-MM-TT, Standard: neuester) für den HA-Sensor."""
    try:
        if not tag or tag == "Noch kein Bericht":
            t = bericht_tage(1)
            if not t:
                return {}
            tag = t[0]
        iso = datetime.strptime(tag, "%d.%m.%Y").strftime("%Y-%m-%d") if "." in tag else tag
        with open(os.path.join(BERICHT_DIR, f"bericht-{iso}.json"), encoding="utf-8") as f:
            b = json.load(f)
        g = (b.get("modellgewichte") or {}).get("gewichte") or {}
        return {"datum": datetime.strptime(iso, "%Y-%m-%d").strftime("%d.%m.%Y"), "note": b.get("note"), "stufe": b.get("stufe"),
                "punkte": b.get("punkte"), "verfuegbarkeit_pct": b.get("verfuegbarkeit_pct"),
                "fragliche_entscheidungen": b.get("fragliche_entscheidungen"), "vertrauen_mittel": b.get("vertrauen_mittel"),
                "modellgewichte": ", ".join(f"{MODELL_NAME.get(k, k)} {v} %" for k, v in g.items()),
                "bericht": bericht_markdown(b)[:12000]}
    except Exception as err:
        _LOGGER.debug("Archiv-Bericht %s: %s", tag, err)
        return {}
