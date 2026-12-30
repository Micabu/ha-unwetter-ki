"""v3.0.0 Straßenwetter: Messwerte der DWD-Straßenstationen im Umkreis (alle 15 Minuten, frei verfügbar).
Nur Standardbibliothek + requests. Vorerst nur Anzeige und Archiv: kein Einfluss auf Ampel, Alarm und Lernen.

  python3 strasse.py 48.388 11.6593     aktuelle Werte als JSON (für die Sensoren in Home Assistant)"""
import json, logging, math, re, sqlite3, sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

_LOGGER = logging.getLogger(__name__)
TZ = ZoneInfo("Europe/Berlin")
BASIS = "https://opendata." + "dwd.de/weather/weather_reports/road_weather_stations/FN/"
DATEIEN = ("swis2-ISXD70_DWFN_LATEST-BY---bin", "swis2-ISXD70_DWNB_LATEST-NB---bin")
PAKETE = ("autobahn", "strasse")                       # Inhalt der beiden Dateien: Autobahnen, übrige Straßen
STRASSEN = {"V103": "FS 9"}                            # laut DWD-Stationsliste, fehlt in der Messdatei
UMKREIS_KM, ALTER_MAX_MIN = 15.0, 45
NAMEN = {"P679": "Sünzhausen (Nord)"}                   # gleichnamiger Ort 14,5 km nördlich, nicht unser Ort
MESSWERTE = ("luft_c", "fahrbahn_c", "wind_kmh", "regen_mm_h", "boeen_kmh")
REGEN_MAX, BOEEN_MAX = 150.0, 250.0                    # darüber ist es ein Messfehler

ZUSTAND = {0: "trocken", 1: "feucht", 2: "nass", 3: "Reif", 4: "Schnee", 5: "Eis", 6: "Glatteis", 7: "nicht trocken"}

# ---------------------------------------------------------------- BUFR lesen
# Deskriptor: (Name, Bits, Skalierung, Referenz); Skalierung None = Text
FELDER = {
    1018: ("id", 40, None, 0), 1015: ("name", 160, None, 0), 1241: ("land", 32, None, 0), 1242: ("strasse", 40, None, 0),
    1243: ("kilometer", 14, -2, 0), 2243: ("stationstyp", 6, 0, 0), 2244: ("strassentyp", 5, 0, 0), 2245: ("bauart", 4, 0, 0),
    4001: ("jahr", 12, 0, 0), 4002: ("monat", 4, 0, 0), 4003: ("tag", 6, 0, 0), 4004: ("stunde", 5, 0, 0), 4005: ("minute", 6, 0, 0),
    5001: ("lat", 25, 5, -9000000), 6001: ("lon", 26, 5, -18000000), 7030: ("hoehe", 17, 1, -4000), 7032: ("sensorhoehe", 16, 2, 0),
    12101: ("luft_k", 16, 2, 0), 12103: ("taupunkt_k", 16, 2, 0), 13003: ("feuchte", 7, 0, 0), 20001: ("sicht_m", 13, -1, 0),
    31001: ("anzahl", 8, 0, 0), 2242: ("sensorlage", 4, 0, 0), 12241: ("fahrbahn_k", 16, 2, 0), 7061: ("tiefe", 14, 2, 0),
    12242: ("untergrund_k", 16, 2, 0), 13241: ("wasserfilm_mm", 7, 3, 0), 20241: ("zustand", 4, 0, 0), 4025: ("zeitraum", 12, 0, -2048),
    20024: ("intensitaet", 3, 0, 0), 13055: ("regen_kg_m2_s", 8, 4, 0), 20021: ("niederschlagsart", 30, 0, 0),
    13011: ("regenmenge_mm", 14, 1, -1), 8021: ("zeitbedeutung", 5, 0, 0), 11001: ("windrichtung", 9, 0, 0),
    11002: ("wind_ms", 12, 1, 0), 11043: ("boeenrichtung", 9, 0, 0), 11041: ("boeen_ms", 12, 1, 0), 33005: ("qualitaet", 30, 0, 0),
    1101: ("staat", 10, 0, 0), 1102: ("nummer", 30, 0, 0), 1104: ("land", 32, None, 0), 1105: ("strasse", 40, None, 0),
    1106: ("kilometer", 14, -2, 0), 3017: ("stationstyp", 6, 0, 0), 3018: ("strassentyp", 5, 0, 0), 3019: ("bauart", 4, 0, 0),
    3016: ("sensorlage", 4, 0, 0), 12128: ("fahrbahn_k", 16, 2, 0), 12129: ("untergrund_k", 16, 2, 0),
    13116: ("wasserfilm_mm", 10, 1, 0),  # Tabelle: m mit Skalierung 4, hier direkt in mm
    20138: ("zustand", 4, 0, 0),
}
FOLGEN = {301011: [4001, 4002, 4003], 301012: [4004, 4005], 301021: [5001, 6001]}
VORLAGE = [1018, 1015, 1241, 1242, 1243, 2243, 2244, 2245, 301011, 301012, 301021, 7030, 7032, 12101, 12103, 13003, 7032, 20001,
           109000, 31001, 2242, 12241, 102000, 31001, 7061, 12242, 7061, 13241, 20241, 4025, 20024, 13055, 20021, 13011,
           7032, 8021, 4025, 11001, 11002, 8021, 4025, 11043, 11041, 33005]
# DWNB nutzt die WMO-Vorlage 3 07 102: gleicher Aufbau, andere Feldnummern
WMO = {1241: 1104, 1242: 1105, 1243: 1106, 2243: 3017, 2244: 3018, 2245: 3019, 2242: 3016, 12241: 12128, 12242: 12129,
       13241: 13116, 20241: 20138}
VORLAGEN = {(3, tuple(VORLAGE)): VORLAGE, (4, (307102,)): [1101, 1102] + [WMO.get(d, d) for d in VORLAGE]}


class Bits:
    def __init__(self, daten):
        self.zahl, self.rest = int.from_bytes(daten, "big"), len(daten) * 8

    def lies(self, n):
        if n > self.rest:
            raise ValueError("BUFR: Daten zu kurz")
        self.rest -= n
        return (self.zahl >> self.rest) & ((1 << n) - 1)


def _werte(bits, liste, satz):
    i = 0
    while i < len(liste):
        d = liste[i]
        if d in FOLGEN:
            _werte(bits, FOLGEN[d], satz)
        elif d >= 100000:  # Wiederholung: naechster Deskriptor nennt die Anzahl
            laenge = d // 1000 - 100
            for _ in range(bits.lies(8)):
                _werte(bits, liste[i + 2:i + 2 + laenge], satz)
            i += 1 + laenge
        else:
            name, breite, skala, ref = FELDER[d]
            roh = bits.lies(breite)
            if roh == (1 << breite) - 1:
                wert = None
            elif skala is None:
                wert = roh.to_bytes(breite // 8, "big").decode("latin-1").strip("\0 ")
            else:
                wert = (roh + ref) / 10 ** skala if skala else roh + ref
            satz.setdefault(name, []).append(wert)
        i += 1


def lies_bufr(daten):
    """Gibt je Station ein dict {Feld: [Werte]} zurueck. Wirft ValueError bei unbekanntem Aufbau."""
    if daten[:4] != b"BUFR" or daten[int.from_bytes(daten[4:7], "big") - 4:][:4] != b"7777":
        raise ValueError("BUFR: Kopf oder Ende passt nicht")
    ausgabe = daten[7]
    pos = 8 + int.from_bytes(daten[8:11], "big")
    if daten[17 if ausgabe == 4 else 15] & 128:  # freiwilliger Abschnitt 2
        pos += int.from_bytes(daten[pos:pos + 3], "big")
    s3 = daten[pos:pos + int.from_bytes(daten[pos:pos + 3], "big")]
    paare = [int.from_bytes(s3[k:k + 2], "big") for k in range(7, len(s3) - 1, 2)]
    vorlage = VORLAGEN.get((ausgabe, tuple((p >> 14) * 100000 + ((p >> 8) & 63) * 1000 + (p & 255) for p in paare)))
    if vorlage is None or s3[6] & 64:
        raise ValueError("BUFR: Aufbau hat sich geaendert")
    s4 = daten[pos + len(s3):]
    bits, saetze = Bits(s4[4:int.from_bytes(s4[:3], "big")]), []
    for _ in range(int.from_bytes(s3[4:6], "big")):
        saetze.append({})
        _werte(bits, vorlage, saetze[-1])
    return saetze


# ---------------------------------------------------------------- Stationen im Umkreis
def _strasse(e):
    """A009S -> A9 Süd, ohne Angabe leer."""
    m = re.fullmatch(r"([A-Z]+)0*(\d+)([NSEWO]?)", e.get("strasse") or "")
    richtung = {"N": " Nord", "S": " Süd", "E": " Ost", "O": " Ost", "W": " West"}
    return m[1] + m[2] + richtung.get(m[3], "") if m else STRASSEN.get(e["id"], "")


def _celsius(k):
    return None if k is None else round(k - 273.15, 1)


def _niederschlag(e, paket_neu):
    """Klartext aus zwei Schreibweisen: Autobahn nutzt die Wettertabelle 0-99, übrige Straßen Schalter je Art (Schalter 1 = höchstes Bit)."""
    v = e.get("niederschlagsart")
    if not v:
        return None if v is None else "keiner"
    if paket_neu:
        da = {n for n in range(1, 31) if v >> (30 - n) & 1}
        for nummern, text in (({3, 15}, "gefrierender Regen"), ({13, 14}, "Hagel"), ({20}, "Schneeregen"), ({6, 7, 8, 9, 10, 11, 12}, "Schnee"),
                              ({2, 5}, "Regen"), ({4}, "Niesel")):
            if da & nummern:
                return text
        return "Niederschlag"
    for von, bis, text in ((54, 56, "gefrierender Regen"), (64, 66, "gefrierender Regen"), (67, 68, "Schneeregen"), (50, 59, "Niesel"), (60, 69, "Regen"),
                           (70, 79, "Schnee"), (85, 88, "Schnee"), (80, 84, "Regen"), (89, 89, "Hagel")):
        if von <= v <= bis:
            return text
    return "Niederschlag"


def _untergrund(s, fahrbahn):
    """(5 cm, tiefer) in °C. Defekte Fühler melden genau -0,1 °C oder Werte weit weg von der Fahrbahn; die zählen nicht."""
    aus = {}
    for tiefe, k in zip(s.get("tiefe", []), s.get("untergrund_k", [])):
        if tiefe is None:
            break
        c = _celsius(k)
        if c is None or fahrbahn is not None and (abs(c - fahrbahn) > 25 or c == -0.1 and abs(fahrbahn) > 5):
            continue
        aus.setdefault("flach" if tiefe == 0.05 else "tief", c)
    return aus.get("flach"), aus.get("tief")


def _weitere(s, e):
    """Alle übrigen Messwerte einer Station, nur zur Anzeige."""
    fahrbahn, zustand = _celsius(e.get("fahrbahn_k")), ZUSTAND.get(e.get("zustand"))
    if fahrbahn is None:
        zustand = None                                 # ohne Fahrbahnfühler steht dort nur ein Platzhalter
    film = None if zustand is None else e.get("wasserfilm_mm")
    if film == 0 and zustand != "trocken":
        film = None                                    # nasse Straße mit 0,0 mm: Station misst die Dicke nicht
    flach, tief = _untergrund(s, fahrbahn)
    wind = e.get("wind_ms")
    return {"zustand": zustand, "wasserfilm_mm": film, "feuchte": e.get("feuchte"),
            "taupunkt_c": None if e.get("feuchte") is None else _celsius(e.get("taupunkt_k")),
            "untergrund_c": flach, "untergrund_tief_c": tief, "niederschlag": _niederschlag(e, "staat" in e),
            "sicht_m": None if e.get("sicht_m") is None else round(e["sicht_m"]),
            "windrichtung": e.get("windrichtung") if wind else None}


def nahe_stationen(saetze, lat, lon, jetzt=None):
    """Frische Werte der Stationen im Umkreis, nächste zuerst. Unmögliche Werte werden zu None."""
    jetzt, aus = jetzt or datetime.now(timezone.utc), []
    for s in saetze:
        e = {k: v[0] for k, v in s.items()}
        try:
            zeit = datetime(e["jahr"], e["monat"], e["tag"], e["stunde"], e["minute"], tzinfo=timezone.utc)
            km = math.hypot((e["lat"] - lat) * 111.2, (e["lon"] - lon) * 111.2 * math.cos(math.radians(lat)))
        except (TypeError, ValueError):
            continue
        if km > UMKREIS_KM or not -10 <= (jetzt - zeit).total_seconds() / 60 <= ALTER_MAX_MIN:
            continue
        regen = None if e["regen_kg_m2_s"] is None else round(e["regen_kg_m2_s"] * 3600, 1)
        boeen = None if e["boeen_ms"] is None else round(e["boeen_ms"] * 3.6, 1)
        aus.append({"id": e["id"], "name": NAMEN.get(e["id"], e["name"]), "km": round(km, 1), "lat": round(e["lat"], 5), "lon": round(e["lon"], 5),
                    "strasse": _strasse(e), "hoehe_m": None if e["hoehe"] is None else round(e["hoehe"]), "zeit": zeit.astimezone(TZ).strftime("%Y-%m-%dT%H:%M"),
                    "luft_c": None if e["luft_k"] is None else round(e["luft_k"] - 273.15, 1),
                    "fahrbahn_c": None if e.get("fahrbahn_k") is None else round(e["fahrbahn_k"] - 273.15, 1),
                    "wind_kmh": None if e["wind_ms"] is None else round(e["wind_ms"] * 3.6, 1),
                    "regen_mm_h": regen if regen is None or regen <= REGEN_MAX else None,
                    "boeen_kmh": boeen if boeen is None or boeen <= BOEEN_MAX else None, **_weitere(s, e)})
    # Stationen ganz ohne Messwert zählen nicht: der DWD lieferte ab 28.12.2026 16:15 leere Autobahn-Stationen (Standort ja, Werte nein)
    aus = [x for x in aus if any(x[k] is not None for k in MESSWERTE)]
    return sorted(aus, key=lambda x: x["km"])


def hole(lat, lon, timeout=10):
    """Aktuelle Stationen im Umkreis. Fällt eine Datei aus, zählt die andere; ohne Daten leere Liste."""
    import requests  # erst hier: --stand läuft auch im SSH-Terminal, dort fehlt requests
    aus = []
    for fn, paket in zip(DATEIEN, PAKETE):
        try:
            r = requests.get(BASIS + fn, timeout=timeout)
            r.raise_for_status()
            aus += [{**s, "paket": paket} for s in nahe_stationen(lies_bufr(r.content), lat, lon)]
        except Exception as err:
            _LOGGER.warning("Straßenwetter %s: %s", fn[13:17], err)
    return sorted(aus, key=lambda x: x["km"])


def _bestaetigt(stationen, feld, anteil, zusatz=False):
    """Höchster Wert, den eine zweite Station (oder das Radar) stützt; ein einzelner defekter Fühler zählt nicht."""
    r = sorted((s for s in stationen if s[feld] is not None), key=lambda s: -s[feld])
    for i, s in enumerate(r):
        if s[feld] > 0 and (zusatz or i + 1 < len(r) and r[i + 1][feld] >= anteil * s[feld]):
            return s
    return None


def bewerte(stationen, radar_max, regen_grenze, boeen_grenze):
    """Zusammenfassung und Hinweistext (leer = unauffällig). Der Hinweis wird nur archiviert, er ändert die Ampel nicht."""
    regen = _bestaetigt(stationen, "regen_mm_h", 0.2, radar_max >= 1.0)
    boeen = _bestaetigt(stationen, "boeen_kmh", 0.6)
    z, teile = lambda v: f"{v:.1f}".replace(".", ","), []
    if regen and regen["regen_mm_h"] >= regen_grenze:
        teile.append(f"Starkregen mit {z(regen['regen_mm_h'])} mm/h bei {regen['name']} ({z(regen['km'])} km entfernt)")
    if boeen and boeen["boeen_kmh"] >= boeen_grenze:
        teile.append(f"Böen bis {z(boeen['boeen_kmh'])} km/h bei {boeen['name']} ({z(boeen['km'])} km entfernt)")
    return {"anzahl": len(stationen), "regen": regen, "boeen": boeen, "stationen": stationen,
            "hinweis": "Straßenstationen messen " + " und ".join(teile) + "." if teile else ""}


# ---------------------------------------------------------------- Archiv und Abgleich
def _tabelle(con):
    con.execute("CREATE TABLE IF NOT EXISTS strasse (zeit TEXT PRIMARY KEY, regen REAL, boeen REAL, anzahl INTEGER, werte TEXT, hinweis TEXT)")


def archiviere(erg, pfad):
    """Eine Zeile je Messzeit: bestätigte Höchstwerte und alle Einzelwerte {Station: [Regen, Böen]}."""
    if not erg["stationen"]:
        return
    con = sqlite3.connect(pfad, timeout=20)
    try:
        _tabelle(con)
        wert = lambda s, feld: s[feld] if s else (0.0 if any(x[feld] is not None for x in erg["stationen"]) else None)
        con.execute("INSERT OR REPLACE INTO strasse VALUES (?,?,?,?,?,?)",
                    (max(s["zeit"] for s in erg["stationen"]), wert(erg["regen"], "regen_mm_h"), wert(erg["boeen"], "boeen_kmh"), erg["anzahl"],
                     json.dumps({s["id"]: [s["regen_mm_h"], s["boeen_kmh"]] for s in erg["stationen"]}, separators=(",", ":")), erg["hinweis"]))
        con.commit()
    finally:
        con.close()


def abgleich(von, bis, pfad, regen_grenze=12.0, boeen_grenze=65.0):
    """Hat jemand gemessen, wovor gewarnt wurde? Zeitraum 1 Stunde vor Beginn bis 3 Stunden nach Ende der ROT-Phase (Ortszeit)."""
    a, b = ((t + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for t, h in ((von, -1), (bis, 3)))
    con, regen, boeen = sqlite3.connect(f"file:{pfad}?mode=ro", uri=True, timeout=20), [], []
    try:
        for sql in ("SELECT regen_60, boeen FROM messung WHERE zeit BETWEEN ? AND ?", "SELECT regen, boeen FROM strasse WHERE zeit BETWEEN ? AND ?"):
            try:
                for r, w in con.execute(sql, (a, b)):
                    regen.append(r); boeen.append(w)
            except sqlite3.OperationalError:
                continue                               # Tabelle gibt es noch nicht
    finally:
        con.close()
    regen, boeen = [x for x in regen if x is not None], [x for x in boeen if x is not None]
    if not regen or not boeen:
        return {"urteil": "keine Messung", "regen": max(regen, default=None), "boeen": max(boeen, default=None)}
    treffer = max(regen) >= regen_grenze or max(boeen) >= boeen_grenze
    return {"urteil": "bestätigt" if treffer else "nicht bestätigt", "regen": max(regen), "boeen": max(boeen)}


if __name__ == "__main__":
    print(json.dumps({"stationen": hole(float(sys.argv[1]), float(sys.argv[2]))}, ensure_ascii=False))
