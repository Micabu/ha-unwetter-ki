#!/usr/bin/env python3
"""Test-Kopie des Unwetter-Wächters: rechnet mit echten Wetterdaten neben dem laufenden Wächter und vergleicht beide.

  python3 kopie_lauf.py            ein Lauf (macht Home Assistant alle 20 Minuten)
  python3 kopie_lauf.py --probe    Ausfälle nachstellen (normal, ohne Open-Meteo, ohne Heimatpunkt, ohne alles)
  python3 kopie_lauf.py --zugbahn  nur die Zugbahn aus dem Radar (macht Home Assistant alle 5 Minuten)
  python3 kopie_lauf.py --stand    Zusammenfassung der bisherigen Vergleiche

Sicherungen: liest den laufenden Wächter nur, schreibt nur in den eigenen Ordner, kennt weder Telegram- noch GitHub-Zugang.
Nachrichten landen in protokoll/nachrichten.csv. HA-App, Webseite, healthchecks.io und Nachttraining sind nicht beteiligt."""
import csv, json, os, re, shutil, sqlite3, sys, time, traceback, types
from datetime import datetime, timedelta

ORDNER = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.dirname(ORDNER)                      # /config
QUELLE = os.path.join(ORDNER, "unwetter_ki")          # der neue Stand, unverändert
DATEN, PROTOKOLL = os.path.join(ORDNER, "daten"), os.path.join(ORDNER, "protokoll")
LIVE_STORE, LIVE_LERN = os.path.join(CONFIG, ".storage"), os.path.join(CONFIG, "unwetter_ki_daten")
ERGEBNIS, ZUGBAHN = os.path.join(DATEN, "ergebnis.json"), os.path.join(PROTOKOLL, "zugbahn.csv")
VERGLEICH, NACHRICHTEN = os.path.join(PROTOKOLL, "vergleich.csv"), os.path.join(PROTOKOLL, "nachrichten.csv")
ERLAUBT = ("api.open-meteo.com", "ensemble-api.open-meteo.com", "api.brightsky.dev", "opendata.dwd.de", "www.hnd.bayern.de")
SPALTEN = ["zeit", "live_zeit", "live", "kopie", "gleich", "live_1h", "kopie_1h", "live_3h", "kopie_3h", "live_boeen", "kopie_boeen",
           "live_risiko", "kopie_risiko", "kontrolllicht", "ersatzpunkte", "sekunden", "begruendung_kopie", "fehler"]


def lies(pfad, ersatz=None):
    try:
        with open(pfad, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return ersatz


def zeile(pfad, kopf, werte):
    neu = not os.path.exists(pfad)
    with open(pfad, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        if neu:
            w.writerow(kopf)
        w.writerow(werte)


def db_kopieren(quelle, ziel):
    """Einmaliger Stand der Live-Datenbank, Quelle nur lesend geöffnet."""
    if os.path.exists(ziel) or not os.path.exists(quelle):
        return
    q, z = sqlite3.connect(f"file:{quelle}?mode=ro", uri=True, timeout=30), sqlite3.connect(ziel + ".tmp")
    try:
        q.backup(z)
    finally:
        q.close(); z.close()
    os.replace(ziel + ".tmp", ziel)


def vorbereiten(daten):
    store, lern = os.path.join(daten, "storage"), os.path.join(daten, "lernen")
    for d in (store, lern, PROTOKOLL):
        os.makedirs(d, exist_ok=True)
    # Einstellungen und trainierte Modelle immer vom laufenden Wächter übernehmen, damit nur der Code verschieden ist
    for fn in ("settings", "ki_justage", "mos", "lern_log"):
        q = os.path.join(LIVE_STORE, f"unwetter_ki_{fn}.json")
        if os.path.exists(q):
            shutil.copyfile(q, os.path.join(store, f"unwetter_ki_{fn}.json"))
    for fn in ("model.json", "model_sturm.json", "model_hagel.json", "gelernte_ereignisse.json", "sturm_ereignisse.json", "hagel_ereignisse.json"):
        q = os.path.join(LIVE_LERN, fn)
        if os.path.exists(q):
            shutil.copyfile(q, os.path.join(lern, fn))
    # Gelerntes nur beim ersten Mal übernehmen, danach lernt die Kopie selbst weiter
    for fn in ("modellgewichte.json", "sparten_lernen.json", "pruefbericht.json"):
        q, z = os.path.join(LIVE_LERN, fn), os.path.join(lern, fn)
        if os.path.exists(q) and not os.path.exists(z):
            shutil.copyfile(q, z)
    db_kopieren(os.path.join(LIVE_LERN, "pruef_archiv.db"), os.path.join(lern, "pruef_archiv.db"))
    db_kopieren(os.path.join(LIVE_STORE, "unwetter_ki_daten.db"), os.path.join(store, "unwetter_ki_daten.db"))
    # Code mit eigenen Pfaden erzeugen und prüfen, dass kein Live-Pfad übrig ist
    ziel = os.path.join(daten, "code", "unwetter_ki")
    os.makedirs(ziel, exist_ok=True)
    for fn in ("__init__.py", "anmeldung.py", "const.py", "database.py", "helpers.py", "ki_modell.py", "rueckmeldung.py", "sparten.py", "strasse.py", "waechter.py", "zugbahn.py"):
        with open(os.path.join(QUELLE, fn), encoding="utf-8") as f:
            text = f.read()
        text = text.replace("/config/.storage", store).replace("/config/unwetter_ki_daten", lern)
        if re.search(r"""["']/config/(?!waechter_kopie/)""", text):
            raise SystemExit(f"Abbruch: {fn} enthält noch einen Pfad des laufenden Wächters")
        with open(os.path.join(ziel, fn), "w", encoding="utf-8") as f:
            f.write(text)
    for fn in os.listdir(QUELLE):
        if fn.endswith(".json") and fn != "manifest.json":
            shutil.copyfile(os.path.join(QUELLE, fn), os.path.join(ziel, fn))


def lade_waechter(daten):
    """Kopie ohne Home Assistant laden (nur Platzhalter für dessen Module)."""
    namen = ["homeassistant", "homeassistant.core", "homeassistant.config_entries", "homeassistant.helpers",
             "homeassistant.helpers.update_coordinator", "homeassistant.helpers.event"]
    m = {n: types.ModuleType(n) for n in namen}
    m[namen[1]].HomeAssistant = m[namen[2]].ConfigEntry = m[namen[4]].DataUpdateCoordinator = object
    m[namen[4]].UpdateFailed = Exception
    m[namen[5]].async_track_time_interval = m[namen[5]].async_track_time_change = lambda *a, **k: None
    sys.modules.update(m)
    sys.path.insert(0, os.path.join(daten, "code"))
    import unwetter_ki
    return unwetter_ki


class Antwort:
    status_code, text = 200, ""
    def raise_for_status(self): pass
    def json(self): return {}


def absichern(stoerung=None, heim=None, leise=False):
    """Alle Netzzugriffe der Kopie laufen hier durch: Senden wird nur notiert, Lesen nur von Wetterdiensten."""
    import requests
    echt = requests.sessions.Session.request

    def request(self, method, url, **kw):
        host = re.sub(r"^https?://", "", url).split("/")[0]
        if method.upper() == "POST" and url.endswith("/sendMessage"):
            text = re.sub(r"<[^>]+>", "", (kw.get("json") or {}).get("text", "")).replace("\n", " ")
            if not leise:
                zeile(NACHRICHTEN, ["zeit", "nachricht (nicht gesendet)"], [f"{datetime.now():%Y-%m-%d %H:%M}", ("[leise] " if (kw.get("json") or {}).get("disable_notification") else "") + text[:400]])
            return Antwort()
        if method.upper() != "GET" or host not in ERLAUBT:
            raise requests.ConnectionError(f"In der Kopie gesperrt: {method} {host}")
        p = kw.get("params") or {}
        am_heimatpunkt = heim and ((p.get("latitude"), p.get("longitude")) == heim or f"/weather?lat={heim[0]}&lon={heim[1]}&" in url)
        if "open-meteo" in host and stoerung in ("open-meteo", "alles") or stoerung == "alles" \
                or stoerung == "heimatpunkt" and am_heimatpunkt:
            raise requests.ConnectionError("nachgestellter Ausfall")
        return echt(self, method, url, **kw)
    requests.sessions.Session.request = request


def eintrag():
    for e in (lies(os.path.join(LIVE_STORE, "core.config_entries")) or {}).get("data", {}).get("entries", []):
        if e.get("domain") == "unwetter_ki":
            return {**{k: e["data"][k] for k in ("ort", "latitude", "longitude", "radius_km")},
                    "telegram_token": "KOPIE", "telegram_chat_id": "0", "github_repo": "", "github_token": "", "heartbeat_url": "", "ha_notify_service": ""}
    raise SystemExit("Unwetter-KI-Integration nicht gefunden")


def einstellungen(daten):
    s = {"boden_schwelle": 80.0, "boden_trocken": 22.0, "regen_hinweis": 10.0, "regen_1h_alarm": 20.0, "regen_alarm": 28.0, "sturm_hinweis": 60.0,
         "sturm_alarm": 85.0, "spritz_wind": 15.0, "dauerregen_hinweis": 30.0, "dauerregen_alarm": 45.0, "empfindlichkeit": 50.0,
         "strategie": "KI-Gewichtet", "auto_ki": "Aktiv (Guardrails)", "design": "Dunkel"}
    s.update(lies(os.path.join(daten, "storage", "unwetter_ki_settings.json"), {}))
    return {**s, "zugbahn_alarm": True, "testmodus": False, "test_lage": "Keine", "test_alarm_aktiv": False}


def live_entscheidung():
    """Letzte Entscheidung des laufenden Wächters, höchstens 15 Minuten alt."""
    try:
        con = sqlite3.connect(f"file:{os.path.join(LIVE_LERN, 'pruef_archiv.db')}?mode=ro", uri=True, timeout=20)
        r = con.execute("SELECT zeit, ampel, max_1h, max_r3h, max_boeen, risiko FROM entscheidung WHERE zeit >= ? ORDER BY zeit DESC LIMIT 1",
                        ((datetime.now() - timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M"),)).fetchone()
        con.close()
        return r or ("", "", "", "", "", "")
    except Exception:
        return ("", "", "", "", "", "")


def tagesjob(uk, s):
    """Tägliches Lernen der Kopie, einmal am Tag ab 06:15 (nach dem laufenden Wächter)."""
    marke, heute = os.path.join(DATEN, "letzter_tagesjob"), f"{datetime.now():%Y-%m-%d}"
    if datetime.now().strftime("%H:%M") < "06:15" or (os.path.exists(marke) and open(marke).read() == heute):
        return
    with open(marke, "w") as f:
        f.write(heute)
    uk.waechter.tagesjob({"icon_d2": s.get("gewicht_icon", 70), "ecmwf_ifs025": s.get("gewicht_ecmwf", 20), "gfs_seamless": s.get("gewicht_gfs", 10)},
                         {k: s.get(k) for k in ("regen_1h_alarm", "regen_alarm", "sturm_hinweis", "sturm_alarm")})
    uk.sparten.tagesjob()


def ersatzpunkte(st):
    return sum("Ersatz" in v.get("quelle", "") for v in st["trichter_vergleich"].values())


def lauf():
    t0, zeit = time.time(), f"{datetime.now():%Y-%m-%d %H:%M}"
    try:
        vorbereiten(DATEN)
        absichern()
        uk, s = lade_waechter(DATEN), einstellungen(DATEN)
        try:
            tagesjob(uk, s)
        except Exception as err:
            zeile(os.path.join(PROTOKOLL, "fehler.csv"), ["zeit", "fehler"], [zeit, f"Tagesjob: {err!r}"])
        st = uk._berechne_ki_daten(eintrag(), s)
        with open(ERGEBNIS + ".tmp", "w", encoding="utf-8") as f:   # komplettes Ergebnis für den Lagebericht der Sprach-KI
            json.dump(st, f, ensure_ascii=False, default=str)
        os.replace(ERGEBNIS + ".tmp", ERGEBNIS)
        for x in st.get("selbstkontrolle", []):
            zeile(NACHRICHTEN, ["zeit", "nachricht (nicht gesendet)"], [zeit, f"[Selbstkontrolle, nur an dich] Ampel {st['ampel']}: {x['text']}"])
        lz, la, l1, l3, lb, lr = live_entscheidung()
        sp, orte = st["spitzenwerte_trichter"], st["trichter_vergleich"].values()
        zeile(VERGLEICH, SPALTEN, [zeit, lz.replace("T", " "), la, st["ampel"], "" if not la else ("ja" if la == st["ampel"] else "NEIN"),
              l1, max((v["regen_1h_mm"] for v in orte), default=""), l3, sp["regen_3h_mm"], lb, sp["max_boeen_kmh"], lr,
              st["gefahren_index"]["regen_prozent"], st["plausi"]["stufe"], ersatzpunkte(st), round(time.time() - t0), st["ki_begruendung"][:250], ""])
        print(f"{zeit} Original {la or '?'} / Kopie {st['ampel']} (v{st['version']}, {time.time() - t0:.0f} s)")
    except BaseException as err:
        os.makedirs(PROTOKOLL, exist_ok=True)
        zeile(VERGLEICH, SPALTEN, [zeit] + [""] * 14 + [round(time.time() - t0), "", repr(err)[:300]])
        traceback.print_exc()
        sys.exit(1)


def zugbahn():
    """Nur die Zugbahn rechnen. Protokolliert jeden Wechsel der Stufe und jede Schlussmeldung; gesendet wird nichts."""
    vorbereiten(DATEN)
    absichern()
    lade_waechter(DATEN)
    from unwetter_ki import zugbahn as zb
    cfg, merker = eintrag(), os.path.join(DATEN, "zugbahn_notiert.json")
    vorher = lies(merker, {})
    e = zb.lauf(cfg["latitude"], cfg["longitude"])
    zeit, kopf = f"{datetime.now():%Y-%m-%d %H:%M}", ["zeit", "stufe", "text", "eigene Rechnung", "DWD-Vorschau"]
    ende = e.get("beendet") or {}
    if ende.get("id") and ende["id"] != vorher.get("ende"):
        zeile(ZUGBAHN, kopf, [zeit, "ENDE", ende["text"], "", ""])
    if e["stufe"] != "UNBEKANNT":
        with open(merker, "w", encoding="utf-8") as f:
            json.dump({"stufe": e["stufe"], "ende": ende.get("id") or vorher.get("ende")}, f)
    if e["stufe"] not in (vorher.get("stufe", "KEINE"), "UNBEKANNT"):
        zeile(ZUGBAHN, kopf, [zeit, e["stufe"], e["text"], json.dumps(e["eigen"], ensure_ascii=False), json.dumps(e["dwd"], ensure_ascii=False)])
    print(f"{zeit} Zugbahn {e['stufe']}: {e['text']} (Radarbild {e['stand']}, {e['zellen']} Zellen)")


def probe():
    """Jede Störung in einem eigenen Prozess und mit eigenen Wegwerf-Daten, die Vergleichsreihe bleibt unberührt."""
    if len(sys.argv) > 2:
        art, daten = sys.argv[2], os.path.join(ORDNER, "daten_probe")
        vorbereiten(daten)
        cfg = eintrag()
        absichern(None if art == "normal" else art, (cfg["latitude"], cfg["longitude"]), leise=True)
        import logging
        logging.disable(logging.CRITICAL)
        st = lade_waechter(daten)._berechne_ki_daten(cfg, einstellungen(daten))
        sp = st["spitzenwerte_trichter"]
        return print(f"{art:12} {st['ampel']:6} Punkte {len(st['trichter_vergleich'])} (Ersatz {ersatzpunkte(st)})  Böen {sp['max_boeen_kmh']}  "
                     f"Boden {sp['bodensaettigung_prozent']} %  {st['titel']}")
    import subprocess
    for art in ("normal", "open-meteo", "heimatpunkt", "alles"):
        subprocess.run([sys.executable, os.path.abspath(__file__), "--probe", art], check=False)
    shutil.rmtree(os.path.join(ORDNER, "daten_probe"), ignore_errors=True)


def stand():
    try:
        with open(VERGLEICH, encoding="utf-8") as f:
            r = list(csv.DictReader(f, delimiter=";"))
    except FileNotFoundError:
        return print("Noch kein Lauf")
    n = [x for x in r if x["gleich"]]
    print(f"{len(r)} Läufe seit {r[0]['zeit']}, letzter {r[-1]['zeit']}")
    print(f"Ampel gleich: {sum(x['gleich'] == 'ja' for x in n)} von {len(n)}, Fehler: {sum(bool(x['fehler']) for x in r)}, mit Ersatzdaten: {sum(x['ersatzpunkte'] not in ('', '0') for x in r)}")
    print(f"Dauer im Mittel {sum(int(x['sekunden']) for x in r) / len(r):.0f} s, längster Lauf {max(int(x['sekunden']) for x in r)} s")
    for x in [x for x in r if x["gleich"] == "NEIN" or x["fehler"]][-8:]:
        print(f"{x['zeit']} Original {x['live']} / Kopie {x['kopie']}: {(x['fehler'] or x['begruendung_kopie'])[:110]}")
    strassenstand(r)
    zugbahnstand()


def zugbahnstand():
    """Zugbahn: Zahl der Auslösungen und wie gut eigene Rechnung und DWD-Vorschau die nächste Stunde getroffen haben."""
    try:
        con = sqlite3.connect(f"file:{os.path.join(DATEN, 'lernen', 'pruef_archiv.db')}?mode=ro", uri=True, timeout=20)
        r = con.execute("SELECT zeit, stufe, eigen_mm, dwd_mittel, regen_jetzt, ende FROM zugbahn_gemessen ORDER BY zeit").fetchall()
        con.close()
    except sqlite3.OperationalError:
        return print("Zugbahn: noch keine Werte")
    if not r:
        return print("Zugbahn: noch keine Werte")
    wechsel = lambda s: sum(x[1] == s and (i == 0 or r[i - 1][1] != s) for i, x in enumerate(r))
    print(f"Zugbahn: {len(r)} Radarbilder seit {r[0][0].replace('T', ' ')} UTC, {wechsel('ORANGE')}-mal ORANGE, {wechsel('ROT')}-mal ROT, {sum(bool(x[5]) for x in r)} Schlussmeldungen")
    jetzt = {datetime.fromisoformat(x[0]): x[4] or 0.0 for x in r}
    paare = []                                         # beide Rechnungen an denselben Stunden messen, sonst ist der Vergleich ungerecht
    for x in r:
        folge = [jetzt.get(datetime.fromisoformat(x[0]) + timedelta(minutes=5 * i)) for i in range(1, 13)]
        if None not in folge and x[2] is not None and x[3] is not None and max(x[2], x[3], sum(folge) / 12) >= 0.5:
            paare.append((x[2], x[3], sum(folge) / 12))
    if not paare:
        return print("  Vergleich mit dem DWD: noch keine volle Stunde mit mindestens 0,5 mm Regen")
    for name, k in (("Eigene Rechnung", 0), ("DWD-Vorschau", 1)):
        print(f"  {name}: im Mittel {sum(abs(p[k] - p[2]) for p in paare) / len(paare):.1f} mm daneben ({len(paare)} Vorhersagen für je eine Stunde)")


def strassenstand(r):
    """Straßenstationen: gesammelte Werte und Abgleich der letzten ROT-Phasen beider Wächter mit den Messungen."""
    sys.path.insert(0, QUELLE)
    import strasse
    pfad = os.path.join(DATEN, "lernen", "pruef_archiv.db")
    try:
        con = sqlite3.connect(f"file:{pfad}?mode=ro", uri=True, timeout=20)
        n, ab, regen, boeen, hinweise = con.execute("SELECT COUNT(*), MIN(zeit), MAX(regen), MAX(boeen), SUM(hinweis != '') FROM strasse").fetchone()
        con.close()
    except sqlite3.OperationalError:
        return print("Straßenstationen: noch keine Werte")
    zahl = lambda v, e: "keine Werte" if v is None else f"{v:g} {e}"
    print(f"Straßenstationen: {n} Messzeiten seit {(ab or '').replace('T', ' ')}, höchstens {zahl(regen, 'mm/h')} und {zahl(boeen, 'km/h')}, {hinweise or 0} Hinweise")
    for wer, spalte in (("Original", "live"), ("Kopie", "kopie")):
        phasen = []
        for x in r:
            t = datetime.strptime(x["zeit"], "%Y-%m-%d %H:%M")
            if x[spalte] == "ROT":
                if phasen and t - phasen[-1][1] <= timedelta(minutes=65):
                    phasen[-1][1] = t
                else:
                    phasen.append([t, t])
        for a, b in phasen[-3:]:
            e = strasse.abgleich(a, b, pfad)
            print(f"ROT {wer} {a:%d.%m. %H:%M} bis {b:%H:%M}: {e['urteil']} (gemessen {zahl(e['regen'], 'mm/h')}, {zahl(e['boeen'], 'km/h')})")


def main():
    if "--stand" in sys.argv:
        return stand()
    if "--zugbahn" in sys.argv:
        sperre = os.path.join(ORDNER, "lauf.sperre")   # der große Lauf rechnet die Zugbahn selbst mit
        return print("Der große Lauf ist gerade dran") if os.path.exists(sperre) and time.time() - os.path.getmtime(sperre) < 1080 else zugbahn()
    if "--probe" in sys.argv:
        return probe()
    # nie zwei Läufe gleichzeitig; eine Sperre älter als 18 Minuten stammt von einem abgebrochenen Lauf
    sperre = os.path.join(ORDNER, "lauf.sperre")
    if os.path.exists(sperre) and time.time() - os.path.getmtime(sperre) < 1080:
        return print("Der vorige Lauf ist noch nicht fertig")
    with open(sperre, "w") as f:
        f.write(str(os.getpid()))
    try:
        os.nice(10)                                   # der laufende Wächter hat Vorrang
        lauf()
    finally:
        os.remove(sperre)


if __name__ == "__main__":
    main()
