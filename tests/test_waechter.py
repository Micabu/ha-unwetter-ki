"""Offline-Tests v2.8.0 Wächter-KI (Archiv, Modellgüte, Radar-Vorschau, Obergrenzen, Tagesbericht, Archiv in HA).
ACHTUNG: wie test_review_fixes.py nur in einer Sandbox (löscht /config/.storage und /config/unwetter_ki_daten).
    UNWETTER_TEST_SANDBOX=1 python3 -m unittest tests/test_waechter.py -v
"""
import base64, json, os, sqlite3, zlib
from datetime import datetime, timedelta, timezone
from unittest import mock

import numpy as np
import pandas as pd

from tests.test_review_fixes import Basis, Resp, make_get, uk, CFG_ENTRY, DATEN  # noqa: F401
from unwetter_ki import waechter


def bs_radar(jetzt_mm5=0.0, vorschau_mm5=0.0, roh=None, pos=None):
    """Bright-Sky-/radar-Antwort: 11x11-Ausschnitt, Punkt in der Mitte. Werte in mm je 5 min."""
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    now -= timedelta(minutes=now.minute % 5)
    recs = []
    for k in range(-12, 25):
        m = np.zeros((11, 11), dtype="<u2")
        v = roh if roh is not None else (jetzt_mm5 if k <= 0 else vorschau_mm5)
        m[5, 5] = int(round(v * 100)) if roh is None else v
        recs.append({"timestamp": (now + timedelta(minutes=5 * k)).isoformat(), "source": "RADOLAN::RV::test",
                     "precipitation_5": base64.b64encode(zlib.compress(m.tobytes())).decode()})
    # echtes Bright-Sky-Format: latlon_position relativ zur bbox (Abfrage 25.12.2026: bbox [901,675,907,681], x=2.551, y=3.265)
    return {"radar": recs, "bbox": [100, 200, 110, 210], "latlon_position": pos or {"x": 5.2, "y": 5.8}, "geometry": {}}


def get_mit_radar(radar_json, **kw):
    basis = make_get(**kw)

    def get(url, params=None, timeout=None, **k):
        if "brightsky" in url and url.endswith("/radar"):
            return Resp(radar_json)
        return basis(url, params=params, timeout=timeout, **k)
    return get


class TestObergrenzen(Basis):
    def test_begrenze(self):
        p = []
        self.assertIsNone(waechter.begrenze(6553.5, "regen", p, "Radar"))
        self.assertEqual(waechter.begrenze(12.0, "regen", p), 12.0)
        self.assertIsNone(waechter.begrenze(1200, "druck", p))
        self.assertEqual(len(p), 2)

    def test_fehlwert_station_wird_aussortiert(self):
        with mock.patch("requests.get", side_effect=make_get(st=True)), \
             mock.patch.object(uk, "_get_station", return_value={"temp": 99.0, "druck": 1020.0, "zeit": datetime.now().astimezone().isoformat(), "regen_60min": 0.0}):
            st = uk._berechne_ki_daten(CFG_ENTRY, self.settings())
        self.assertIsNone(st["station"]["temp"])
        self.assertTrue(any(x["check"] == "Ausreißer" for x in st["plausi"]["pruefungen"]))


class TestRadar(Basis):
    def test_brightsky_auswertung(self):
        with mock.patch("requests.get", side_effect=lambda *a, **k: Resp(bs_radar(0.5, 1.0))):
            w, ok, v = waechter.radar_brightsky({"A": (48.4, 11.7)})
        self.assertTrue(ok)
        self.assertEqual(w["A"], 6.0)                      # 12 x 0,5 mm
        self.assertEqual(v["A"]["naechste_60min_mm"], 12.0)  # 12 x 1,0 mm
        self.assertEqual(v["A"]["jetzt_mm_h"], 6.0)

    def test_altes_absolutformat(self):
        with mock.patch("requests.get", side_effect=lambda *a, **k: Resp(bs_radar(0.5, 1.0, pos={"x": 205.2, "y": 105.8}))):
            w, ok, v = waechter.radar_brightsky({"A": (48.4, 11.7)})
        self.assertEqual(w["A"], 6.0)

    def test_leichter_dauerregen_nicht_null(self):
        """24.12.2026: Station 1,6 mm/h, Radar meldete 0,0 (Index außerhalb der bbox)."""
        with mock.patch("requests.get", side_effect=lambda *a, **k: Resp(bs_radar(0.02, 0.02))):
            w, ok, v = waechter.radar_brightsky({"A": (48.4, 11.7)})
        self.assertTrue(ok)
        self.assertGreater(w["A"], 0.0)

    def test_fehlwert_5min(self):
        with mock.patch("requests.get", side_effect=lambda *a, **k: Resp(bs_radar(roh=65535))):
            w, ok, v = waechter.radar_brightsky({"A": (48.4, 11.7)})
        self.assertEqual(w["A"], 0.0)

    def test_vorschau_gelb(self):
        with mock.patch("requests.get", side_effect=get_mit_radar(bs_radar(0.1, 1.2))):
            st = uk._berechne_ki_daten(CFG_ENTRY, self.settings())
        self.assertEqual(st["ampel"], "GELB")
        self.assertIn("Radar-Vorschau", st["ki_begruendung"])
        self.assertEqual(st["_ha"]["radar_quelle"][:13], "DWD-Radar RV ")

    def test_vorschau_rot_wenn_zelle_da(self):
        with mock.patch("requests.get", side_effect=get_mit_radar(bs_radar(0.6, 2.0))):
            st = uk._berechne_ki_daten(CFG_ENTRY, self.settings())
        self.assertEqual(st["ampel"], "ROT")

    def test_rueckfall_rw(self):
        st = self.lauf()  # Bright Sky liefert kein Radar, RW auch nicht -> Radar fehlt, Lauf geht weiter
        self.assertEqual(st["station_status"]["radar"], False)
        self.assertIn("RW", st["_ha"]["radar_quelle"])


class TestArchivUndGuete(Basis):
    def _fuelle(self, tage=3, icon_trifft=True):
        con = waechter._con()
        start = datetime.now().replace(minute=0, second=0, microsecond=0) - timedelta(days=tage)
        for h in range(tage * 24):
            ziel = start + timedelta(hours=h)
            nass = h % 6 == 0
            obs = 2.0 if nass else 0.0
            for vl in (1, 3, 6):
                lauf = (ziel - timedelta(hours=vl)).strftime("%Y-%m-%dT%H:00")
                icon = obs if icon_trifft else 0.0
                con.execute("INSERT OR IGNORE INTO prognose VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (lauf, ziel.strftime("%Y-%m-%dT%H:00"), vl, icon, 0.0, 2.0, icon * .7, 5.0, 20.0, 1015.0))
            con.execute("INSERT OR REPLACE INTO messung VALUES (?,?,?,?,?)", (ziel.strftime("%Y-%m-%dT%H:00"), 4.0, obs, 18.0, 1016.0))
        con.commit(); con.close()

    def test_guete_und_gewichte(self):
        self._fuelle()
        g = waechter.modell_guete(tage=5)
        self.assertGreaterEqual(g["regenstunden"], 10)
        self.assertEqual(g["modelle"]["icon_d2"]["csi"], 1.0)
        self.assertEqual(g["modelle"]["ecmwf_ifs025"]["csi"], 0.0)
        w = waechter.modellgewichte(g, {"icon_d2": 70, "ecmwf_ifs025": 20, "gfs_seamless": 10})
        self.assertGreater(w["gewichte"]["icon_d2"], 70)
        self.assertLess(w["gewichte"]["ecmwf_ifs025"], 20)
        self.assertAlmostEqual(sum(w["gewichte"].values()), 100, delta=0.5)

    def test_zu_wenig_regen_aendert_nichts(self):
        w = waechter.modellgewichte({"regenstunden": 2, "modelle": {}}, {"icon_d2": 70, "ecmwf_ifs025": 20, "gfs_seamless": 10})
        self.assertEqual(w["gewichte"], {"icon_d2": 70.0, "ecmwf_ifs025": 20.0, "gfs_seamless": 10.0})

    def test_lauf_archiviert_und_laedt_gewichte(self):
        os.makedirs(DATEN, exist_ok=True)
        json.dump({"gewichte": {"icon_d2": 50.0, "ecmwf_ifs025": 40.0, "gfs_seamless": 10.0}, "anteil_messung_pct": 40,
                   "bias": {"icon_d2": 1.1, "ecmwf_ifs025": 1.0, "gfs_seamless": 1.0}}, open(waechter.GEWICHTE_DATEI, "w"))
        with mock.patch("requests.get", side_effect=make_get(st=True)), mock.patch.object(uk, "github_upload") as up:
            st = uk._berechne_ki_daten(CFG_ENTRY, self.settings())
        self.assertNotIn("_ha", up.call_args[0][1])           # HA-Daten nicht hochladen
        self.assertIn("pruefbericht_kurz", up.call_args[0][1])
        self.assertEqual(st["_ha"]["gewichte"]["ecmwf_ifs025"], 40.0)
        self.assertEqual(st["ki_mos"]["quelle"], "DWD-Station Weihenstephan")
        con = sqlite3.connect(waechter.ARCHIV_DB)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM prognose").fetchone()[0], 48)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM entscheidung").fetchone()[0], 1)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM messung").fetchone()[0], 1)
        with mock.patch("requests.get", side_effect=make_get(st=True)):
            uk._berechne_ki_daten(CFG_ENTRY, self.settings())   # gleiche Stunde: keine doppelte Prognose
        self.assertEqual(con.execute("SELECT COUNT(*) FROM prognose").fetchone()[0], 48)

    def test_tagesbericht_und_archiv_in_ha(self):
        self._fuelle(tage=2)
        gestern = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        con = waechter._con()
        for i in range(144):
            z = datetime.strptime(gestern, "%Y-%m-%d") + timedelta(minutes=10 * i)
            amp = "ROT" if 60 <= i < 66 else "GRUEN"
            con.execute("INSERT OR REPLACE INTO entscheidung VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (z.strftime("%Y-%m-%dT%H:%M"), amp, "Sturm-Alarm: Böen" if amp == "ROT" else "Alles im grünen Bereich",
                         0, 0, 20, 0, 0, 0, "GRUEN", 0, 90, 0, 0))
        con.commit(); con.close()
        b = waechter.tagesjob({"icon_d2": 70, "ecmwf_ifs025": 20, "gfs_seamless": 10},
                              {"regen_1h_alarm": 20, "regen_alarm": 28, "sturm_hinweis": 60, "sturm_alarm": 85})
        self.assertEqual(b["laeufe"], 144)
        self.assertEqual(b["fragliche_entscheidungen"], 1)   # ROT ohne Sturm gemessen
        self.assertLess(b["note"], 100)
        self.assertIn("treffer", b["vorhersage"]["regen"]["icon_d2"])
        tage = waechter.bericht_tage()
        self.assertEqual(len(tage), 1)
        a = waechter.lade_archiv_bericht(tage[0])
        self.assertEqual(a["note"], b["note"])
        self.assertIn("Prüfbericht", a["bericht"])
        self.assertIn("icon_d2", json.load(open(waechter.GEWICHTE_DATEI))["guete"])


class TestAehnlicheLagen(Basis):
    def test_analog_und_hochstufen(self):
        con = sqlite3.connect(waechter.WETTER_DB)
        con.execute("CREATE TABLE weather_data (time TEXT, sector TEXT, precipitation REAL, soil_moisture_0 REAL, soil_moisture_7 REAL,"
                    " icon_rain REAL, ecmwf_rain REAL, gfs_rain REAL, wind_gusts REAL, pressure_msl REAL, PRIMARY KEY (time, sector))")
        start, rows, ereig = datetime(2021, 1, 1), [], []
        for h in range(24 * 400):
            t = start + timedelta(hours=h)
            flut = (h // 24) % 20 == 0          # alle 20 Tage ein nasser Tag
            rows.append((t.strftime("%Y-%m-%dT%H:00"), "Sünzhausen", 4.0 if flut else 0.0, 0.40 if flut else 0.25, 0.3, 0, 0, 0, 20.0, 1010.0))
            if flut and t.hour == 0:
                ereig.append([t.strftime("%Y-%m-%d %H:00"), (t + timedelta(hours=23)).strftime("%Y-%m-%d %H:00")])
        con.executemany("INSERT INTO weather_data VALUES (?,?,?,?,?,?,?,?,?,?)", rows); con.commit(); con.close()
        waechter._ANALOG_CACHE["tag"] = None
        a = waechter.aehnliche_lagen({"rain_3h": 12.0, "rain_24h": 90.0, "soil_moisture_0": 0.40, "wind_gusts_max": 20, "pressure_drop_3h": 0}, ereig)
        self.assertGreaterEqual(a["anteil_pct"], 80)
        trocken = waechter.aehnliche_lagen({"rain_24h": 0.0}, ereig)
        self.assertEqual(trocken["anteil_pct"], 0)
        # Hochstufen nur mit Schalter und nur GRÜN -> GELB
        os.makedirs(DATEN, exist_ok=True)
        json.dump(ereig, open(os.path.join(DATEN, "gelernte_ereignisse.json"), "w"))
        json.dump({"features": ["rain_3h"], "mean": [0], "scale": [1], "coef": [0], "intercept": -9}, open(os.path.join(DATEN, "model.json"), "w"))
        with mock.patch("requests.get", side_effect=make_get(regen=4.0, boden=0.40)):
            aus = uk._berechne_ki_daten(CFG_ENTRY, self.settings())
            an = uk._berechne_ki_daten(CFG_ENTRY, self.settings(waechter_hochstufen=True))
        self.assertFalse(aus["_ha"]["hochgestuft"])
        if aus["ampel"] == "GRUEN":
            self.assertEqual(an["ampel"], "GELB")
            self.assertTrue(an["_ha"]["hochgestuft"])
        self.assertIsNotNone(an["_ha"]["analog"]["anteil_pct"])


class TestVertrauen(Basis):
    def test_vertrauen_sinkt_bei_problemen(self):
        gut = waechter.bewerte_lauf("GRUEN", "GRUEN", True, True, {"a": 0, "b": 0, "c": 0}, {"regen_1h_alarm": 20}, {"max_1h": 0}, {"anteil_pct": 0}, 0)
        schlecht = waechter.bewerte_lauf("GRUEN", "GELB", False, True, {"a": 10, "b": 0, "c": 1}, {"regen_1h_alarm": 20}, {"max_1h": 18}, {"anteil_pct": 50}, 1)
        self.assertEqual(gut["vertrauen_pct"], 100)
        self.assertLess(schlecht["vertrauen_pct"], 40)


class TestHochstufen(Basis):
    def _lauf(self, **s):
        os.makedirs(DATEN, exist_ok=True)
        json.dump({"features": ["rain_3h"], "mean": [0], "scale": [1], "coef": [0], "intercept": -9}, open(os.path.join(DATEN, "model.json"), "w"))
        with mock.patch("requests.get", side_effect=make_get(regen=0.6, icon_jetzt=0.6)), \
             mock.patch.object(waechter, "aehnliche_lagen", return_value={"anteil_pct": 60, "text": "12 von 20 ähnlichen Lagen endeten mit Überflutung"}):
            return uk._berechne_ki_daten(CFG_ENTRY, self.settings(**s))

    def test_nur_mit_schalter(self):
        aus, an = self._lauf(), self._lauf(waechter_hochstufen=True)
        self.assertEqual(aus["ampel"], "GRUEN")
        self.assertEqual(an["ampel"], "GELB")
        self.assertIn("Wächter-KI", an["ki_begruendung"])
        self.assertLess(aus["_ha"]["vertrauen_pct"], 100)   # Widerspruch senkt das Vertrauen
