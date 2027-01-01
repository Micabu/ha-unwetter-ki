#!/usr/bin/env python3
"""Sprach-KI im Test-Wächter: beschreibt die Lage in eigenen Worten und gibt zum Vergleich eine eigene Stufe an.

  python3 lagebericht.py            ein Durchgang (fragt die KI nur, wenn ein neuer Bericht fällig ist)
  python3 lagebericht.py --jetzt    Bericht sofort erstellen und anzeigen
  python3 lagebericht.py --stand    Zusammenfassung der bisherigen Berichte

Liest nur das Ergebnis des Test-Wächters (daten/ergebnis.json), schreibt nur in den eigenen Ordner und verschickt keine Nachrichten.
Ampel, Alarm, Webseite und Gruppe kennen dieses Programm nicht. Zugang zur Sprach-KI: ki_zugang.json."""
import csv, json, os, re, sys, time
from datetime import datetime, timedelta, timezone

ORDNER = os.path.dirname(os.path.abspath(__file__))
ERGEBNIS, ZUGANG = os.path.join(ORDNER, "daten", "ergebnis.json"), os.path.join(ORDNER, "ki_zugang.json")
ANZEIGE, MERKER = os.path.join(ORDNER, "lagebericht.json"), os.path.join(ORDNER, "daten", "lagebericht_merker.json")
LISTE, EINGABEN = os.path.join(ORDNER, "protokoll", "lageberichte.csv"), os.path.join(ORDNER, "protokoll", "lagebericht_eingaben.jsonl")
SPALTEN = ["zeit", "ki", "stufe_ki", "stufe_test", "stufe_original", "modell", "gleich", "zahlen_ok", "sekunden", "lage", "grund", "unsicher", "fehler"]
STUFEN = ["GRÜN", "GELB", "ORANGE", "ROT"]
MAX_ALTER_MIN, MAX_PRO_TAG, RESERVE = 45, 30, 10       # die Reserve bleibt für Änderungen der Lage frei
ABSTAND_MIN = {"GRÜN": 180}                            # sonst stündlich

AUFTRAG = """Du bist Wetterbeobachter für das Dorf Sünzhausen bei Freising. Beschreibe die Lage für einen Laien auf Deutsch.
Regeln:
- Verwende nur die Angaben unten. Rechne nicht, schätze nicht und erfinde nichts. Jede Zahl und Uhrzeit muss genau so unten stehen.
- Unterscheide klar: gemessen (jetzt), vorhergesagt (später) und amtliche Warnung des DWD.
- Widersprechen sich Angaben oder fehlen welche, schreibe das bei "unsicher".
- Keine Ratschläge und keine Anweisungen, kein Alarmton.
Stufen für deine eigene Einschätzung:
GRÜN = nichts Besonderes. GELB = aufpassen, aber keine Gefahr für Haus und Leben.
ORANGE = ein Unwetter wird erwartet, beginnt aber erst in mehr als 3 Stunden.
ROT = ein Unwetter mit Gefahr für Haus oder Leben läuft oder beginnt in den nächsten 3 Stunden.
Antworte nur mit JSON: {"lage": "3 bis 5 kurze Sätze", "stufe": "GRÜN|GELB|ORANGE|ROT", "grund": "1 Satz", "unsicher": "1 Satz oder leer"}"""
SCHEMA = {"type": "object", "properties": {"lage": {"type": "string"}, "stufe": {"type": "string", "enum": STUFEN},
          "grund": {"type": "string"}, "unsicher": {"type": "string"}}, "required": ["lage", "stufe", "grund", "unsicher"]}


def lies(pfad, ersatz=None):
    try:
        with open(pfad, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return ersatz


def schreibe(pfad, daten):
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with open(pfad + ".tmp", "w", encoding="utf-8") as f:
        json.dump(daten, f, ensure_ascii=False, indent=1)
    os.replace(pfad + ".tmp", pfad)


def stufe(wert):
    return "GRÜN" if wert in ("GRUEN", "GRÜN") else wert or ""


def zahl(wert, einheit=""):
    return "unbekannt" if wert is None else f"{wert:g}".replace(".", ",") + (f" {einheit}" if einheit else "")


# ---------- Angaben für die KI ----------
def stundenwerte(st, jetzt, anzahl=12):
    alle = [(f"{t['datum_iso']} {h['time']}", h) for t in st.get("forecast_7d", []) for h in t.get("hourly", [])]
    return [h for z, h in alle if z >= f"{jetzt:%Y-%m-%d %H}:00"][:anzahl]


def beginn(ab, jetzt):
    """Beginn einer DWD-Warnung in Worten, damit die KI nicht rechnen muss. Form in status.json: Fr 01.01. 23:00 Uhr"""
    m = re.search(r"(\d{2})\.(\d{2})\. (\d{2}):(\d{2})", ab or "")
    if not m:
        return f"gültig ab {ab}" if ab else "gilt bereits"
    tag, monat, std, minute = map(int, m.groups())
    t = min((datetime(j, monat, tag, std, minute) for j in (jetzt.year - 1, jetzt.year, jetzt.year + 1) if (monat, tag) != (2, 29) or j % 4 == 0),
            key=lambda x: abs(x - jetzt))
    if t <= jetzt:
        return f"gilt bereits seit {ab}"
    return f"gilt noch nicht, beginnt {ab} (" + ("in den nächsten 3 Stunden)" if t - jetzt <= timedelta(hours=3) else "erst in mehr als 3 Stunden)")


def ortszeit(text):
    """ISO-Zeit (UTC) des Radarbilds als Ortszeit ohne Zeitzone."""
    try:
        t = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone().replace(tzinfo=None)


def zugbahn(b, jetzt):
    """Zugbahn in Worten, ohne deren Stufe. ankunft_min zählt ab dem Radarbild, deshalb als Uhrzeit."""
    if not isinstance(b, dict) or not b:
        return []
    bild = ortszeit(b.get("stand"))
    if b.get("stufe") == "UNBEKANNT" or not bild or jetzt - bild > timedelta(minutes=30):
        return ["Radar fehlt oder ist veraltet, Zugbahn unbekannt"]
    an = lambda d: f"gegen {bild + timedelta(minutes=d['ankunft_min']):%H:%M} Uhr" if d.get("ankunft_min") is not None else "Zeitpunkt unbekannt"
    z, e, d = [f"Radarbild von {bild:%H:%M} Uhr"], b.get("eigen") or {}, b.get("dwd") or {}
    if e:
        z.append(f"Nächste Regenzelle: jetzt {zahl(e.get('abstand_km'), 'km')} im {e.get('richtung') or 'Umkreis'} von Sünzhausen, Tempo {zahl(e.get('tempo_kmh'), 'km/h')}, "
                 f"kommt Sünzhausen am nächsten bis auf {zahl(e.get('naechster_km'), 'km')} {an(e)}, Stärke {zahl(e.get('mm_h'), 'mm/h')}, erwarteter Regen {zahl(e.get('summe_mm'), 'mm')}")
    else:
        z.append("Keine starke Regenzelle auf dem Weg nach Sünzhausen")
    if d.get("naechster_km") is not None:
        z.append(f"Vorausberechnung des DWD: Zelle bis auf {zahl(d['naechster_km'], 'km')} {an(d)}, erwarteter Regen {zahl(d.get('summe_mm'), 'mm')}")
    ende = b.get("beendet") or {}
    wann = ortszeit(ende.get("zeit"))
    if wann and timedelta(0) <= jetzt - wann <= timedelta(hours=1):
        art = {"getroffen": "hat das Dorf getroffen", "gestreift": "hat das Dorf gestreift", "vorbei": "ist vorbeigezogen", "aufgeloest": "hat sich aufgelöst"}.get(ende.get("art"))
        if art:
            z.append(f"Eine frühere Zelle {art} (gemeldet {wann:%H:%M} Uhr)")
    return z


def angaben(st, jetzt):
    """Nur Messwerte, Vorhersagen und amtliche Warnungen. Die Ampel des Wächters fehlt absichtlich, sonst schreibt die KI sie ab."""
    sp, heim = st.get("spitzenwerte_trichter", {}), next(iter(st.get("trichter_vergleich", {}).values()), {})
    s, rv = st.get("station") or {}, next(iter((st.get("radar_vorschau") or {}).values()), {})
    wt = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"][jetzt.weekday()]
    z = [f"Jetzt: {wt}, {jetzt:%d.%m.%Y %H:%M} Uhr", "", "AMTLICHE WARNUNGEN DES DWD (Landkreis Freising):"]
    warn = st.get("dwd_warnungen_freising") or []
    z += [f"- {w.get('headline') or w.get('event')}, {beginn(w.get('ab'), jetzt)}"
          + (", nur Vorabinformation" if w.get("vorab") else "") for w in warn] or ["- keine"]
    nass = (rv.get("jetzt_mm_h") or 0) > 0 or (s.get("regen_10min") or 0) > 0
    z += ["", "GEMESSEN:", f"- Regnet es gerade in Sünzhausen? {'Ja' if nass else 'Nein' if rv else 'Unbekannt'}"]
    if s:
        z.append(f"- Wetterstation Weihenstephan: {zahl(s.get('temp'), '°C')}, stärkste Böe der letzten 60 Minuten {zahl(s.get('boeen_60min'), 'km/h')}, "
                 f"Regen der letzten 60 Minuten {zahl(s.get('regen_60min'), 'mm')}")
    if rv:
        z.append(f"- Radar über Sünzhausen: jetzt {zahl(rv.get('jetzt_mm_h'), 'mm/h')}, letzte 60 Minuten {zahl(rv.get('letzte_60min_mm'), 'mm')}")
    for name, p in (st.get("pegel_region") or {}).items():
        z.append(f"- Pegel {name}: {zahl(p.get('cm'), 'cm')}, {p.get('trend')}, üblicher Bereich bis {zahl(p.get('max_cm'), 'cm')}")
    z += ["", "VORHERSAGE:"]
    if rv:
        z.append(f"- Radar-Vorschau Sünzhausen: nächste 60 Minuten {zahl(rv.get('naechste_60min_mm'), 'mm')}, nächste 120 Minuten {zahl(rv.get('naechste_120min_mm'), 'mm')}")
    z.append(f"- Höchstwerte im Umkreis von {jetzt:%H}:00 bis {jetzt + timedelta(hours=3):%H}:00 Uhr: Böen {zahl(sp.get('max_boeen_kmh'), 'km/h')}, Regen {zahl(sp.get('regen_3h_mm'), 'mm')}; "
             f"Regen in 24 Stunden {zahl(sp.get('regen_24h_mm'), 'mm')}")
    z.append(f"- Boden mit Wasser gefüllt: {zahl(heim.get('bodensaettigung_prozent'), '%')}, Gewitterenergie (CAPE): {zahl(heim.get('cape'), 'J/kg')}")
    for name, g in (st.get("gefahren_check") or {}).items():
        if stufe(g.get("stufe")) != "GRÜN":
            z.append(f"- {name.capitalize()}: {g.get('text')}")
    std = stundenwerte(st, jetzt)
    if std:
        z.append("- Stunde für Stunde in Sünzhausen (Uhrzeit: Temperatur, Regen, Böen):")
        z += [f"  {h['time']} Uhr: {zahl(h.get('temp'), '°C')}, {zahl(h.get('precip'), 'mm')}, {zahl(h.get('gusts'), 'km/h')}" for h in std]
        b, r = max(std, key=lambda h: h.get("gusts") or 0), max(std, key=lambda h: h.get("precip") or 0)
        z.append(f"- Stärkste Böen in diesem Zeitraum: {zahl(b.get('gusts'), 'km/h')} um {b['time']} Uhr"
                 + (f"; stärkster Regen: {zahl(r.get('precip'), 'mm')} um {r['time']} Uhr" if r.get("precip") else "; kein Regen"))
    bahn = zugbahn(st.get("zugbahn"), jetzt)
    if bahn:
        z += ["", "ZUGBAHN DER REGENZELLEN (aus dem Radar berechnet):"] + [f"- {x}" for x in bahn]
    return "\n".join(z)


# ---------- Antwort prüfen ----------
def zahlen(text):
    """(Wert, Nachkommastellen, Einheit) je Zahl; mm und mm/h gelten als gleich."""
    funde = re.findall(r"(\d+)(?:[,.](\d+))?(?:\s*(km/h|km|mm|cm|°C|%))?", text)
    return [(float(f"{g}.{n or 0}"), len(n), e) for g, n, e in funde]


def erfundene_zahlen(antwort, fakten):
    """Zahlen der KI, die mit dieser Einheit nicht in den Angaben stehen (Runden ist erlaubt).
    Werte mit gleicher Einheit, die nur vertauscht sind, erkennt diese Prüfung nicht."""
    echt, text = zahlen(fakten), " ".join(antwort[k] for k in ("lage", "grund", "unsicher"))
    return sorted({f"{w:g}".replace(".", ",") + (f" {e}" if e else "") for w, n, e in zahlen(text)
                   if not any((not e or e == fe) and abs(f - w) <= 0.5 * 10 ** -n + 1e-9 for f, _, fe in echt)})


def auswerten(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    d = json.loads(m.group(0)) if m else {}
    a = {k: str(d.get(k) or "").strip() for k in ("lage", "grund", "unsicher")}
    a["stufe"] = stufe(str(d.get("stufe") or "").strip().upper())
    if a["stufe"] not in STUFEN or not a["lage"]:
        raise ValueError("Antwort der KI ist unvollständig")
    return a


# ---------- Sprach-KI ----------
def frage(ki, fakten, hinweis=""):
    """Eine Anfrage, gleiche Schnittstelle bei Google Gemini, Ollama auf dem PC und anderen Diensten."""
    import requests
    kopf = {"Authorization": f"Bearer {ki['schluessel']}"} if ki.get("schluessel") else {}
    daten = {"messages": [{"role": "system", "content": AUFTRAG}, {"role": "user", "content": fakten + hinweis}], "temperature": 0.2,
             "response_format": {"type": "json_schema", "json_schema": {"name": "lagebericht", "schema": SCHEMA}}}
    fehler = None
    for modell in [ki["modell"]] + ([ki["ersatzmodell"]] if ki.get("ersatzmodell") else []):
        try:
            for pause in (30, 60, 0):                  # 503 = Dienst überlastet, geht meist schnell vorbei
                r = requests.post(ki["adresse"].rstrip("/") + "/chat/completions", json={**daten, "model": modell}, headers=kopf, timeout=ki.get("wartezeit", 120))
                if r.status_code != 503 or not pause:
                    break
                time.sleep(pause)
            if r.status_code != 200:
                raise RuntimeError(f"{modell}: Antwort {r.status_code}")
            return {**auswerten(r.json()["choices"][0]["message"]["content"]), "modell": modell}
        except (requests.RequestException, RuntimeError, ValueError, KeyError, IndexError, TypeError) as err:
            fehler = f"{type(err).__name__}: {str(err)[:150]}"
    raise RuntimeError(fehler)


def bericht(ki, fakten):
    t0 = time.time()
    try:
        a = frage(ki, fakten)
        falsch = erfundene_zahlen(a, fakten)
        if falsch:
            a = frage(ki, fakten, f"\n\nAchtung: Diese Zahlen stehen nicht in den Angaben: {', '.join(falsch)}. Schreibe den Bericht neu, ohne sie.")
            falsch = erfundene_zahlen(a, fakten)
        return {"ki": ki["name"], **a, "zahlen_ok": not falsch, "falsche_zahlen": falsch, "sekunden": round(time.time() - t0), "fehler": ""}
    except Exception as err:
        return {"ki": ki["name"], "lage": "", "stufe": "", "grund": "", "unsicher": "", "modell": "", "zahlen_ok": False, "falsche_zahlen": [],
                "sekunden": round(time.time() - t0), "fehler": str(err)[:200]}


# ---------- Ablauf ----------
def original_stufe():
    try:
        sys.path.insert(0, ORDNER)
        import kopie_lauf
        return stufe(kopie_lauf.live_entscheidung()[1])
    except Exception:
        return ""


def kennung(st, original):
    """Ändert sich hier etwas, gibt es sofort einen neuen Bericht."""
    bahn = st.get("zugbahn")
    return [stufe(st.get("ampel")), original, sorted(f"{w.get('headline') or w.get('event')} {w.get('ab')}" for w in st.get("dwd_warnungen_freising") or []),
            bahn.get("stufe") if isinstance(bahn, dict) else None]


def faellig(merker, neu, jetzt):
    heute = merker.get("anzahl", 0) if merker.get("tag") == f"{jetzt:%Y-%m-%d}" else 0
    if heute >= MAX_PRO_TAG:
        return False
    if not merker.get("zeit") or merker.get("kennung") != neu:
        return True
    abstand = timedelta(minutes=ABSTAND_MIN.get(neu[0], 60) - 5)
    return heute < MAX_PRO_TAG - RESERVE and jetzt - datetime.fromisoformat(merker["zeit"]) >= abstand


def protokoll(z):
    os.makedirs(os.path.dirname(LISTE), exist_ok=True)
    neu = not os.path.exists(LISTE)
    with open(LISTE, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        if neu:
            w.writerow(SPALTEN)
        w.writerow([z[k] for k in SPALTEN])


def lauf(sofort=False):
    jetzt, kis = datetime.now(), (lies(ZUGANG) or {}).get("kis") or []
    if not kis:
        return print("Kein Zugang zur Sprach-KI eingetragen (ki_zugang.json fehlt oder ist fehlerhaft)")
    st = lies(ERGEBNIS)
    alter = (time.time() - os.path.getmtime(ERGEBNIS)) / 60 if st else None
    if not st or alter > MAX_ALTER_MIN:
        schreibe(ANZEIGE, {**(lies(ANZEIGE) or {}), "zustand": "Keine frischen Daten vom Test-Wächter"})
        return print("Keine frischen Daten vom Test-Wächter")
    original, merker = original_stufe(), lies(MERKER) or {}
    neu = kennung(st, original)
    if not sofort and not faellig(merker, neu, jetzt):
        return print("Noch kein neuer Bericht fällig")
    tag = f"{jetzt:%Y-%m-%d}"
    # vor der Anfrage merken, damit auch ein Abbruch mitzählt
    schreibe(MERKER, {"zeit": jetzt.isoformat(), "kennung": neu, "tag": tag, "anzahl": (merker.get("anzahl", 0) if merker.get("tag") == tag else 0) + 1})
    fakten, zeit, test = angaben(st, jetzt), f"{jetzt:%Y-%m-%d %H:%M}", stufe(st.get("ampel"))
    berichte = [bericht(ki, fakten) for ki in kis]
    for b in berichte:
        b["gleich"] = "" if not b["stufe"] else "ja" if b["stufe"] == test else "NEIN"
        protokoll({**b, "zeit": zeit, "stufe_ki": b["stufe"], "stufe_test": test, "stufe_original": original, "zahlen_ok": "" if b["fehler"] else "ja" if b["zahlen_ok"] else "NEIN"})
    with open(EINGABEN, "a", encoding="utf-8") as f:
        f.write(json.dumps({"zeit": zeit, "stufe_test": test, "stufe_original": original, "angaben": fakten}, ensure_ascii=False) + "\n")
    gut = next((b for b in berichte if not b["fehler"]), None)
    schreibe(ANZEIGE, {"zustand": "ok" if gut else "Sprach-KI nicht erreichbar", "stand": f"{jetzt:%d.%m.%Y %H:%M}", "stufe_ki": gut["stufe"] if gut else "unbekannt",
                       "stufe_test": test, "stufe_original": original or "unbekannt", "berichte": berichte})
    for b in berichte:
        print(f"[{b['ki']}, {b['sekunden']} s] " + (f"FEHLER {b['fehler']}" if b["fehler"] else
              f"Stufe {b['stufe']} (Test-Wächter {test}, Original {original or '?'}), Zahlen {'ok' if b['zahlen_ok'] else 'FALSCH: ' + ', '.join(b['falsche_zahlen'])}"
              f"\n  {b['lage']}\n  Grund: {b['grund']}\n  Unsicher: {b['unsicher'] or '-'}"))


def stand():
    try:
        with open(LISTE, encoding="utf-8") as f:
            alle = list(csv.DictReader(f, delimiter=";"))
    except FileNotFoundError:
        return print("Noch kein Bericht")
    print(f"{len(alle)} Berichte seit {alle[0]['zeit']}, letzter {alle[-1]['zeit']}")
    for name in sorted({x["ki"] for x in alle}):
        r = [x for x in alle if x["ki"] == name]
        g = [x for x in r if not x["fehler"]]
        hoeher = sum(STUFEN.index(x["stufe_ki"]) > STUFEN.index(x["stufe_test"]) for x in g if x["stufe_test"] in STUFEN)
        print(f"{name}: {len(g)} Berichte, {len(r) - len(g)} Ausfälle, Stufe gleich {sum(x['gleich'] == 'ja' for x in g)}, KI höher {hoeher}, "
              f"falsche Zahlen {sum(x['zahlen_ok'] == 'NEIN' for x in g)}")
    for x in [x for x in alle if x["gleich"] == "NEIN" or x["fehler"]][-6:]:
        print(f"{x['zeit']} {x['ki']}: KI {x['stufe_ki'] or '?'} / Test {x['stufe_test']}: {(x['fehler'] or x['grund'])[:110]}")


if __name__ == "__main__":
    stand() if "--stand" in sys.argv else lauf("--jetzt" in sys.argv)
