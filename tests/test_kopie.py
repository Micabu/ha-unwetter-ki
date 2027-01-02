"""Startprogramm der Test-Kopie: darf nichts senden und am laufenden Wächter nichts ändern. Offline, nur Sandbox."""
import csv, hashlib, json, os, shutil, sqlite3, subprocess, sys, unittest

ORT = "/config/waechter_kopie"
BASIS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
STORE, LERN = "/config/.storage", "/config/unwetter_ki_daten"
if os.environ.get("UNWETTER_TEST_SANDBOX") != "1":
    raise SystemExit("Nur in einer Sandbox")

# läuft als eigener Prozess: Netz nachgebildet, danach das echte Startprogramm
TREIBER = r'''
import sys, json, os
sys.path.insert(0, "/config/waechter_kopie"); sys.path.insert(0, sys.argv[1])
import requests, time
time.sleep = lambda s: None
ruf = open("/config/netz.log", "a")
nr = {}
def fake(self, method, url, **kw):
    ruf.write(f"{method} {url}\n"); ruf.flush()
    return nr["get"](url, kw.get("params"))
requests.sessions.Session.request = fake
sys.argv = ["kopie_lauf.py"] + sys.argv[3:]
regen = float(os.environ.get("REGEN", "0"))
import datetime as dt
def get(url, params=None):
    p = params or {}
    class R:
        status_code = 200; text = ""; content = b""
        def __init__(s, d): s.d = d
        def raise_for_status(s): pass
        def json(s): return s.d
    if "open-meteo" in url:
        if "ensemble" in url or "models" in p: return R({"hourly": {}})
        n = 24 * (p.get("past_days", 2) + 7); st = dt.datetime.now().replace(minute=0, second=0, microsecond=0) - dt.timedelta(days=p.get("past_days", 2))
        h = {k: [v] * n for k, v in dict(temperature_2m=8.0, dew_point_2m=2.0, precipitation=regen, soil_moisture_0_to_7cm=.4, soil_moisture_7_to_28cm=.4, wind_speed_10m=10, wind_direction_10m=250, wind_gusts_10m=95.0, cape=0, uv_index=0, et0_fao_evapotranspiration=0, precipitation_probability=0, relative_humidity_2m=70, pressure_msl=1015, sunshine_duration=0).items()}
        h["time"] = [(st + dt.timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(n)]
        return R({"hourly": h, "current": {}})
    if "/weather" in url:
        t = dt.datetime.now().astimezone().replace(minute=0, second=0, microsecond=0)
        return R({"weather": [dict(timestamp=(t + dt.timedelta(hours=i)).isoformat(), temperature=8, dew_point=2, precipitation=0, wind_speed=10, wind_direction=250, wind_gust_speed=95, relative_humidity=70, pressure_msl=1015, sunshine=0) for i in range(-48, 96)]})
    return R({})
nr["get"] = get
import kopie_lauf
kopie_lauf.main()
'''


def summe(ordner):
    return {os.path.join(w, f): hashlib.sha256(open(os.path.join(w, f), "rb").read()).hexdigest() for w, _, fs in os.walk(ordner) for f in fs if not f.endswith(("-shm", "-wal"))}


class TestKopie(unittest.TestCase):
    def setUp(self):
        for d in (ORT, STORE, LERN): shutil.rmtree(d, ignore_errors=True)
        for d in (STORE, LERN): os.makedirs(d)
        if os.path.exists("/config/netz.log"): os.remove("/config/netz.log")
        shutil.copytree(os.path.join(BASIS, "custom_components", "unwetter_ki"), os.path.join(ORT, "unwetter_ki"))
        shutil.copy(os.path.join(BASIS, "kopie", "kopie_lauf.py"), ORT)
        json.dump({"data": {"entries": [{"domain": "unwetter_ki", "data": {"ort": "Sünzhausen", "latitude": 48.388, "longitude": 11.6593, "radius_km": 2.5,
                  "telegram_token": "GEHEIM_TG", "telegram_chat_id": "-100123", "github_repo": "a/b", "github_token": "GEHEIM_GH",
                  "heartbeat_url": "https://hc-ping.com/GEHEIM_HB", "ha_notify_service": "notify.x"}}]}}, open(f"{STORE}/core.config_entries", "w"))
        json.dump({"boden_schwelle": 80.0, "testmodus": True}, open(f"{STORE}/unwetter_ki_settings.json", "w"))
        from datetime import datetime
        con = sqlite3.connect(f"{LERN}/pruef_archiv.db")
        con.execute("CREATE TABLE entscheidung (zeit TEXT PRIMARY KEY, ampel TEXT, begr TEXT, max_1h REAL, max_r3h REAL, max_boeen REAL, risiko REAL, radar_heim REAL, radar_nc60 REAL, plausi TEXT, ausreisser INTEGER, vertrauen INTEGER, analog INTEGER, hochgestuft INTEGER)")
        con.execute("INSERT INTO entscheidung (zeit, ampel, max_1h, max_r3h, max_boeen, risiko) VALUES (?, 'GELB', 0, 0, 60, 5)", (datetime.now().strftime("%Y-%m-%dT%H:%M"),))
        con.commit(); con.close()

    def tearDown(self):
        shutil.rmtree(ORT, ignore_errors=True)
        if os.path.exists(f"{STORE}/core.config_entries"): os.remove(f"{STORE}/core.config_entries")   # sonst sperren sich die anderen Tests

    def start(self, *a):
        return subprocess.run([sys.executable, "-B", "-W", "ignore", "-c", TREIBER, ORT, "x", *a], capture_output=True, text=True, timeout=120)

    def test_lauf_ist_abgeschottet(self):
        vorher = {**summe(STORE), **summe(LERN)}
        for _ in range(2):
            r = self.start(); self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertEqual({**summe(STORE), **summe(LERN)}, vorher)                 # Original unberührt
        netz = open("/config/netz.log").read()
        self.assertNotIn("POST", netz); self.assertNotIn("PUT", netz)
        for w in ("telegram", "github", "hc-ping", "abacus", "GEHEIM"): self.assertNotIn(w, netz)
        for p, _, fs in os.walk(ORT):
            for f in fs: self.assertNotIn(b"GEHEIM", open(os.path.join(p, f), "rb").read(), f)
        v = list(csv.DictReader(open(f"{ORT}/protokoll/vergleich.csv", encoding="utf-8"), delimiter=";"))
        self.assertEqual([(x["live"], x["kopie"], x["gleich"], x["fehler"]) for x in v], [("GELB", "ROT", "NEIN", "")] * 2)
        n = open(f"{ORT}/protokoll/nachrichten.csv", encoding="utf-8").read()
        self.assertEqual(n.count("STURM- & ORKAN-ALARM"), 1)                      # Alarm-Zustand der Kopie bleibt erhalten
        self.assertIn("Ampel gleich: 0 von 2", self.start("--stand").stdout)

    def test_stand_ohne_requests(self):
        """Michael ruft --stand im SSH-Terminal auf, dort gibt es kein requests."""
        r = self.start(); self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        zeit = list(csv.DictReader(open(f"{ORT}/protokoll/vergleich.csv", encoding="utf-8"), delimiter=";"))[0]["zeit"].replace(" ", "T")
        con = sqlite3.connect(f"{ORT}/daten/lernen/pruef_archiv.db")
        con.execute("CREATE TABLE IF NOT EXISTS strasse (zeit TEXT PRIMARY KEY, regen REAL, boeen REAL, anzahl INTEGER, werte TEXT, hinweis TEXT)")
        con.execute("INSERT OR REPLACE INTO strasse VALUES (?, 0.4, 90, 27, '{}', '')", (zeit,)); con.commit(); con.close()
        code = "import sys, runpy; sys.modules['requests'] = None; sys.argv = ['kopie_lauf.py', '--stand']; runpy.run_path('%s/kopie_lauf.py', run_name='__main__')" % ORT
        r = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertIn("Straßenstationen: 1 Messzeiten", r.stdout); self.assertRegex(r.stdout, "ROT Kopie .*: bestätigt")

    def test_ergebnis_und_zugbahn(self):
        r = self.start(); self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        e = json.load(open(f"{ORT}/daten/ergebnis.json", encoding="utf-8"))
        self.assertEqual((e["ampel"], e["zugbahn"]["stufe"], e["zugbahn"]["wirkt"]), ("ROT", "UNBEKANNT", True)); self.assertFalse(os.path.exists(f"{ORT}/daten/ergebnis.json.tmp"))
        vorher = {**summe(STORE), **summe(LERN)}
        r = self.start("--zugbahn"); self.assertEqual(r.returncode, 0, r.stderr[-1500:]); self.assertIn("Zugbahn UNBEKANNT", r.stdout)
        self.assertEqual({**summe(STORE), **summe(LERN)}, vorher); self.assertFalse(os.path.exists(f"{ORT}/protokoll/zugbahn.csv"))
        self.assertIn("Zugbahn: noch keine Werte", self.start("--stand").stdout)
        con = sqlite3.connect(f"{ORT}/daten/lernen/pruef_archiv.db")
        con.execute("CREATE TABLE zugbahn_gemessen (zeit TEXT, stufe TEXT, eigen_mm REAL, dwd_mittel REAL, regen_jetzt REAL, ende TEXT)")
        con.executemany("INSERT INTO zugbahn_gemessen VALUES (?,?,?,?,?,?)", [(f"2027-01-02T{10 + i // 12}:{i % 12 * 5:02}", "KEINE", 2.0, None if i else 1.5, 1.0, "") for i in range(13)]); con.commit(); con.close()
        aus = self.start("--stand").stdout
        self.assertIn("Eigene Rechnung: im Mittel 1.0 mm daneben (1 Vorhersagen", aus); self.assertIn("DWD-Vorschau: im Mittel 0.5 mm daneben (1 Vorhersagen", aus)

    def test_probe_aendert_vergleich_nicht(self):
        soll = {"normal": "Ersatz 0", "open-meteo": "Ersatz 9", "heimatpunkt": "Punkte 8", "alles": "KEINE WETTERDATEN"}
        for art, text in soll.items():
            r = self.start("--probe", art); self.assertIn(text, r.stdout, r.stderr[-800:])
        self.assertFalse(os.path.exists(f"{ORT}/protokoll/vergleich.csv")); self.assertFalse(os.path.exists(f"{ORT}/daten"))

    def test_fehler_wird_protokolliert(self):
        open(f"{ORT}/unwetter_ki/sparten.py", "a").write("\nraise RuntimeError('kaputt')\n")
        r = self.start(); self.assertEqual(r.returncode, 1)
        self.assertIn("kaputt", open(f"{ORT}/protokoll/vergleich.csv", encoding="utf-8").read())
        self.assertFalse(os.path.exists(f"{ORT}/lauf.sperre"))


if __name__ == "__main__":
    unittest.main()
