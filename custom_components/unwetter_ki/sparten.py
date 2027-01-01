"""v2.9.0 Lernen in allen Sparten (neben Flut/Sturm/Hagel im Nachttraining):
- Pegel: Stände archivieren, Anstieg je Regen lernen, starke Anstiege als Flut-Tag VORSCHLAGEN (Michael bestätigt).
- Temperatur/Böen: Vorhersage gegen DWD-Station Weihenstephan, gelernte Korrektur für Glätte, Frost, Hitze, Sturm.
- Glätte: eigene Einstufung gegen amtliche DWD-Glättewarnung (Abgleich, Bericht).
- Waldbrand: eigene Stufe gegen DWD-Waldbrandindex, gelernter Ausgleich von höchstens 1 Stufe.
Grundregel: Gelerntes darf eine Warnung verschärfen, aber nie still abschalten. Nur numpy/pandas/sqlite3."""
import json, logging, os
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
from .const import DATEN_DIR
from . import waechter

_LOGGER = logging.getLogger(__name__)
LERN_DATEI = os.path.join(DATEN_DIR, "sparten_lernen.json")
VORSCHLAG_DATEI = os.path.join(DATEN_DIR, "flut_vorschlaege.json")
EVENTS_DATEI = os.path.join(DATEN_DIR, "gelernte_ereignisse.json")
# Bäche direkt am Ort: Anstieg in 24 h, ab dem ein Flut-Tag vorgeschlagen wird
ANSTIEG_VORSCHLAG = {"Moosach (Freising)": 40.0, "Glonn (Hohenkammer)": 40.0}
STUFEN = ["GRUEN", "GELB", "ORANGE", "ROT"]
# Bis v2.9.5 kamen DWD-Glättewarnungen nie an: die alten Einträge "glatteis" (amtlich immer 0) zählen nicht mehr mit
GLAETTE = "glaette"
GRENZE_TEMP, GRENZE_BOEEN = 3.0, (1.0, 1.3)


def _con(pfad=None):
    con = waechter._con(pfad)
    con.executescript("""
        CREATE TABLE IF NOT EXISTS pegel (zeit TEXT, station TEXT, cm REAL, PRIMARY KEY (zeit, station));
        CREATE TABLE IF NOT EXISTS sparte (zeit TEXT, sparte TEXT, eigen REAL, amtlich REAL, PRIMARY KEY (zeit, sparte));
    """)
    return con


def _schreibe(pfad, inhalt):
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    tmp = pfad + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(inhalt, f, ensure_ascii=False, indent=1, default=str)
    os.replace(tmp, pfad)


def _lade(pfad, default):
    try:
        with open(pfad, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def lade():
    return _lade(LERN_DATEI, {})


# ---------------------------------------------------------------- Archiv (bei jedem Lauf)
def archiviere(pegel_region, werte, zeit=None, pfad=None):
    """werte: {"glaette": (eigen 0-3, amtlich 0-3|None), "waldbrand": (eigen 1-5, amtlich 1-5|None)}."""
    zeit = zeit or datetime.now().strftime("%Y-%m-%dT%H:%M")
    con = _con(pfad)
    try:
        con.executemany("INSERT OR REPLACE INTO pegel VALUES (?,?,?)",
                        [(zeit, n, float(p["cm"])) for n, p in (pegel_region or {}).items() if p.get("cm") is not None])
        con.executemany("INSERT OR REPLACE INTO sparte VALUES (?,?,?,?)",
                        [(zeit, n, e, a) for n, (e, a) in werte.items() if e is not None])
        con.commit()
    finally:
        con.close()


# ---------------------------------------------------------------- Temperatur- und Böen-Korrektur
def temp_boeen_korrektur(con, bis, tage=30):
    df = waechter._vergleich(con, (bis - timedelta(days=tage)).strftime("%Y-%m-%dT%H:%M"), bis.strftime("%Y-%m-%dT%H:%M"), 6)
    erg = {"temp_nacht": 0.0, "temp_tag": 0.0, "boeen_faktor": 1.0, "n_temp": 0, "n_boeen": 0}
    if not len(df):
        return erg
    df["h"] = pd.to_datetime(df["ziel"]).dt.hour
    t = df.dropna(subset=["temp", "m_temp"])
    for name, maske in (("temp_nacht", (t["h"] >= 18) | (t["h"] < 8)), ("temp_tag", (t["h"] >= 8) & (t["h"] < 18))):
        s = t[maske]
        if len(s) >= 48:  # mind. 2 Tage Stunden je Tageshälfte
            erg[name] = round(float(np.clip((s["m_temp"] - s["temp"]).median(), -GRENZE_TEMP, GRENZE_TEMP)), 1)
    erg["n_temp"] = int(len(t))
    b = df.dropna(subset=["boeen", "m_boeen"])
    b = b[b["boeen"] >= 30]
    if len(b) >= 24:
        erg["boeen_faktor"] = round(float(np.clip((b["m_boeen"].sum() + 10) / (b["boeen"].sum() + 10), *GRENZE_BOEEN)), 2)
    erg["n_boeen"] = int(len(b))
    return erg


def wende_temp_an(t_akt, tmin, hitze_temp, boeen, k, stunde):
    """Nur in Richtung 'vorsichtiger': Glätte/Frost mit der kälteren, Hitze mit der wärmeren Temperatur."""
    k = k or {}
    kt = k.get("temp_nacht", 0.0) if (stunde >= 18 or stunde < 8) else k.get("temp_tag", 0.0)
    return (round(min(t_akt, t_akt + kt), 1), round(min(tmin, tmin + k.get("temp_nacht", 0.0)), 1),
            round(max(hitze_temp, hitze_temp + k.get("temp_tag", 0.0)), 1), round(boeen * max(1.0, k.get("boeen_faktor", 1.0)), 1))


# ---------------------------------------------------------------- Pegel und Flut-Zusammenhang
def _tage_regen(con, von, bis):
    m = pd.read_sql_query("SELECT zeit, regen_60 FROM messung WHERE zeit >= ? AND zeit < ?", con, params=(von, bis))
    if not len(m):
        return pd.Series(dtype=float)
    m["tag"] = m["zeit"].str[:10]
    # regen_60 = Summe der letzten 60 min, alle 10 min abgefragt -> Mittel * 24 = Tagessumme
    return m.groupby("tag")["regen_60"].mean().fillna(0) * 24


def pegel_lernen(con, bis, tage=120):
    von = (bis - timedelta(days=tage)).strftime("%Y-%m-%dT%H:%M")
    p = pd.read_sql_query("SELECT * FROM pegel WHERE zeit >= ? AND zeit < ? ORDER BY zeit", con, params=(von, bis.strftime("%Y-%m-%dT%H:%M")))
    regen = _tage_regen(con, von, bis.strftime("%Y-%m-%dT%H:%M"))
    erg, anstiege = {}, []
    for st, g in p.groupby("station"):
        g = g.assign(dt=pd.to_datetime(g["zeit"])).set_index("dt")["cm"]
        # Anstieg = Höchststand minus niedrigster Stand der 24 h davor
        an = (g - g.rolling("24h").min()).groupby(g.index.strftime("%Y-%m-%d")).max()
        df = pd.DataFrame({"anstieg": an, "regen": regen}).dropna()
        nass = df[df["regen"] >= 2]
        e = {"tage": int(len(an)), "max_anstieg_cm": round(float(an.max()), 1) if len(an) else None}
        if len(nass) >= 5:
            a = float(np.linalg.lstsq(nass[["regen"]].values, nass["anstieg"].values, rcond=None)[0][0])
            e["cm_je_10mm"] = round(max(0.0, a) * 10, 1)
        erg[st] = e
        for tag, cm in an.items():
            if st in ANSTIEG_VORSCHLAG and cm >= ANSTIEG_VORSCHLAG[st]:
                anstiege.append({"datum": tag, "station": st, "anstieg_cm": round(float(cm), 1), "regen_mm": round(float(regen.get(tag, 0)), 1)})
    return erg, anstiege


def _ist_flut_tag(tag, events):
    return any(str(s)[:10] <= tag <= str(e)[:10] for s, e in events)


def vorschlaege_aktualisieren(anstiege):
    v = _lade(VORSCHLAG_DATEI, {"offen": [], "erledigt": []})
    events = _lade(EVENTS_DATEI, [])
    bekannt = {x["datum"] for x in v["offen"] + v["erledigt"]}
    for a in sorted(anstiege, key=lambda x: -x["anstieg_cm"]):
        if a["datum"] not in bekannt and not _ist_flut_tag(a["datum"], events):
            v["offen"].append(a); bekannt.add(a["datum"])
    v["offen"] = sorted(v["offen"], key=lambda x: x["datum"])[-10:]
    _schreibe(VORSCHLAG_DATEI, v)
    return v


def entscheide_vorschlag(annehmen):
    """Ältester offener Vorschlag: annehmen -> als Flut-Tag lernen, sonst verwerfen. Rückgabe: Text für die Meldung."""
    from .helpers import EVENTS_LOCK, _atomic_json_write
    v = _lade(VORSCHLAG_DATEI, {"offen": [], "erledigt": []})
    if not v["offen"]:
        return "Kein offener Pegel-Vorschlag."
    a = v["offen"].pop(0)
    a["entscheidung"] = "angenommen" if annehmen else "verworfen"
    v["erledigt"] = (v["erledigt"] + [a])[-200:]
    if annehmen:
        with EVENTS_LOCK:
            ev = _lade(EVENTS_DATEI, [])
            ev.append([f"{a['datum']} 00:00", f"{a['datum']} 23:59"])
            _atomic_json_write(EVENTS_DATEI, ev)
    _schreibe(VORSCHLAG_DATEI, v)
    tag = datetime.strptime(a["datum"], "%Y-%m-%d").strftime("%d.%m.%Y")
    return f"{tag} ({a['station']} +{a['anstieg_cm']} cm) " + ("als Flut-Tag gelernt. Wird beim nächsten Nachttraining berücksichtigt." if annehmen else "verworfen.")


# ---------------------------------------------------------------- Glätte und Waldbrand gegen DWD
def abgleich(con, sparte, bis, tage):
    s = pd.read_sql_query("SELECT * FROM sparte WHERE sparte = ? AND zeit >= ? AND amtlich IS NOT NULL", con,
                          params=(sparte, (bis - timedelta(days=tage)).strftime("%Y-%m-%dT%H:%M")))
    return s


def glaette_abgleich(con, bis, tage=60):
    s = abgleich(con, GLAETTE, bis, tage)
    if not len(s):
        return {"stunden": 0}
    s["tag"] = s["zeit"].str[:10]
    d = s.groupby("tag").agg(eigen=("eigen", "max"), amtlich=("amtlich", "max"))
    e, a = d["eigen"] >= 1, d["amtlich"] >= 1
    return {"tage": int(len(d)), "beide": int((e & a).sum()), "nur_eigen": int((e & ~a).sum()), "nur_dwd": int((~e & a).sum())}


def waldbrand_abgleich(con, bis, tage=30, alt=0):
    s = abgleich(con, "waldbrand", bis, tage)
    if not len(s):
        return {"tage": 0, "ausgleich": alt}
    s["tag"] = s["zeit"].str[:10]
    d = s.groupby("tag").agg(eigen=("eigen", "max"), amtlich=("amtlich", "max"))
    diff = float((d["amtlich"] - d["eigen"]).mean())
    ausgleich = int(np.clip(round(diff), -1, 1)) if len(d) >= 7 else alt
    return {"tage": int(len(d)), "mittlere_abweichung": round(diff, 2), "ausgleich": ausgleich,
            "gleich_pct": round(float((d["amtlich"] == d["eigen"]).mean() * 100))}


def waldbrand_stufe(wb_p_roh, ausgleich, dwd_stufe):
    """Eigene Punkte (0-6) -> Stufe 1-5, plus gelernter Ausgleich; amtliche DWD-Stufe ist die Untergrenze."""
    st = 5 if wb_p_roh >= 5 else (4 if wb_p_roh >= 4 else (3 if wb_p_roh >= 3 else (2 if wb_p_roh >= 2 else 1)))
    if (ausgleich or 0) < 0 and not dwd_stufe:
        ausgleich = 0  # ohne amtlichen Wert nie abschwächen
    st = int(min(5, max(1, st + (ausgleich or 0))))
    return max(st, int(dwd_stufe)) if dwd_stufe else st


# ---------------------------------------------------------------- Tagesjob (06:05, nach dem Wächter-Bericht)
def tagesjob(bis=None, pfad=None):
    bis = bis or datetime.now()
    alt = lade()
    con = _con(pfad)
    try:
        erg = {"stand": bis.strftime("%d.%m.%Y %H:%M"),
               "korrektur": temp_boeen_korrektur(con, bis)}
        erg["pegel"], anstiege = pegel_lernen(con, bis)
        erg["glaette"] = glaette_abgleich(con, bis)
        erg["waldbrand"] = waldbrand_abgleich(con, bis, alt=(alt.get("waldbrand") or {}).get("ausgleich", 0))
        if waechter.AUFBEWAHRUNG_TAGE:
            alt_grenze = (bis - timedelta(days=waechter.AUFBEWAHRUNG_TAGE)).strftime("%Y-%m-%dT%H:%M")
            con.execute("DELETE FROM pegel WHERE zeit < ?", (alt_grenze,))
            con.execute("DELETE FROM sparte WHERE zeit < ?", (alt_grenze,))
        con.commit()
    finally:
        con.close()
    erg["vorschlaege_offen"] = vorschlaege_aktualisieren(anstiege)["offen"] if pfad is None else anstiege
    erg["text"] = kurztext(erg)
    if pfad is None:
        _schreibe(LERN_DATEI, erg)
    return erg


def _de(x, vz=False):
    return (f"{x:+.1f}" if vz else f"{x:.1f}").replace(".", ",")


def kurztext(e):
    k, z = e.get("korrektur", {}), []
    if k.get("n_temp"):
        z.append(f"Temperatur-Korrektur nachts {_de(k['temp_nacht'], True)} °C, tagsüber {_de(k['temp_tag'], True)} °C")
    if k.get("n_boeen") and k.get("boeen_faktor", 1.0) > 1.0:
        z.append(f"Böen werden {round((k['boeen_faktor'] - 1) * 100)} % unterschätzt, KI rechnet das drauf")
    for st, p in (e.get("pegel") or {}).items():
        if p.get("cm_je_10mm") is not None:
            z.append(f"{st}: +{_de(p['cm_je_10mm'])} cm je 10 mm Regen")
    g = e.get("glaette") or {}
    if g.get("tage"):
        z.append(f"Glätte: {g['beide']} Tage gleich wie DWD, {g['nur_dwd']} nur DWD, {g['nur_eigen']} nur KI")
    w = e.get("waldbrand") or {}
    if w.get("tage"):
        z.append(f"Waldbrand: {w['gleich_pct']} % gleich wie DWD, Ausgleich {w['ausgleich']:+d} Stufe")
    n = len(e.get("vorschlaege_offen") or [])
    if n:
        z.append(f"{n} Pegel-Vorschlag offen" if n == 1 else f"{n} Pegel-Vorschläge offen")
    return "; ".join(z) or "Noch zu wenig Daten zum Lernen"
