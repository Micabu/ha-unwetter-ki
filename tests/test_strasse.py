"""Straßenwetter: echte DWD-Dateien vom 28.12.2026 09:45 UTC (Quelle: Deutscher Wetterdienst). Offline, nur Sandbox."""
import importlib.util, json, os, sqlite3, subprocess, sys, tempfile, unittest, zipfile
from datetime import datetime, timedelta, timezone
from unittest import mock
import requests

HIER = os.path.dirname(os.path.abspath(__file__))
PFAD = os.path.join(HIER, "..", "custom_components", "unwetter_ki", "strasse.py")
_spec = importlib.util.spec_from_file_location("strasse_test", PFAD)
S = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(S)
with zipfile.ZipFile(os.path.join(HIER, "strassenwetter_2026-12-28.zip")) as z:
    DATEN = {n: z.read(n) for n in z.namelist()}
FN, NB = (DATEN[n] for n in S.DATEIEN)
ORT, JETZT = (48.388, 11.6593), datetime(2026, 12, 28, 9, 50, tzinfo=timezone.utc)


def st(name, regen=None, boeen=None, km=7.0):
    return {"id": name, "name": name, "km": km, "zeit": "2026-12-28T10:45", "regen_mm_h": regen, "boeen_kmh": boeen}


class TestStrasse(unittest.TestCase):
    def test_echte_dateien(self):
        n = S.nahe_stationen(S.lies_bufr(FN) + S.lies_bufr(NB), *ORT, jetzt=JETZT)
        self.assertEqual(len(n), 25)                                     # 27 im Umkreis, zwei davon ohne jeden Messwert
        h = next(x for x in n if x["id"] == "V103")
        self.assertEqual((h["name"], h["km"], h["zeit"], h["boeen_kmh"], h["wind_kmh"], h["luft_c"], h["regen_mm_h"]), ("Haindlfing", 6.9, "2026-12-28T10:45", 55.4, 35.3, 6.2, 0.0))
        self.assertEqual((n[0]["id"], n[0]["fahrbahn_c"], n[0]["luft_c"], n[0]["boeen_kmh"]), ("P635", 6.9, None, None))
        self.assertEqual((h["lat"], h["lon"], h["strasse"], h["hoehe_m"], n[0]["strasse"]), (48.43256, 11.72524, "FS 9", 502, "A9 Süd"))
        self.assertLessEqual(max(x["km"] for x in n), 15)

    def test_alle_weiteren_werte(self):
        n = {x["id"]: x for x in S.nahe_stationen(S.lies_bufr(FN) + S.lies_bufr(NB), *ORT, jetzt=JETZT)}
        a = n["P539"]
        self.assertEqual((a["zustand"], a["wasserfilm_mm"], a["feuchte"], a["taupunkt_c"], a["sicht_m"], a["niederschlag"]), ("nass", 0.1, 89, 4.7, 16000, "keiner"))
        self.assertEqual((n["V103"]["windrichtung"], n["V103"]["untergrund_c"], n["V103"]["untergrund_tief_c"]), (264, 4.6, 4.5))
        self.assertEqual((n["V620"]["zustand"], n["V620"]["wasserfilm_mm"]), ("feucht", None))   # feucht mit 0,0 mm: Dicke wird nicht gemessen
        self.assertIsNone(n["P635"]["taupunkt_c"])                       # -0,1 °C ohne Feuchtefühler ist ein Platzhalter
        self.assertIsNone(n["P647"]["untergrund_c"])                     # defekter Fühler mit 33,9 °C
        self.assertIsNone(n["P844"]["zustand"])                          # kein Fahrbahnfühler

    def test_untergrund_platzhalter(self):
        """Lohhof 30.12.2026: -0,1 °C bei 4,6 °C Fahrbahn ist ein defekter Fühler, bei Frost ist der Wert echt."""
        s = {"tiefe": [0.05, None], "untergrund_k": [273.05]}
        self.assertEqual((S._untergrund(s, 4.6), S._untergrund(s, 0.5)), ((None, None), (-0.1, None)))

    def test_niederschlagsart(self):
        alt = {0: "keiner", 50: "Niesel", 61: "Regen", 65: "gefrierender Regen", 67: "Schneeregen", 71: "Schnee", 89: "Hagel", 40: "Niederschlag", None: None}
        for v, text in alt.items():
            self.assertEqual(S._niederschlag({"niederschlagsart": v}, False), text)
        for bit, text in {4: "Niesel", 5: "Regen", 7: "Schnee", 3: "gefrierender Regen", 14: "Hagel", 1: "Niederschlag"}.items():
            self.assertEqual(S._niederschlag({"niederschlagsart": 1 << (30 - bit)}, True), text)

    def test_alte_messung_zaehlt_nicht(self):
        self.assertEqual(S.nahe_stationen(S.lies_bufr(NB), *ORT, jetzt=JETZT + timedelta(minutes=60)), [])

    def test_leere_messwerte_zaehlen_nicht(self):
        """DWD-Störung ab 28.12.2026 16:15: Autobahn-Stationen kommen mit Standort und frischer Zeit, aber ohne einen Messwert."""
        fn = S.lies_bufr(FN)
        for s in fn:
            for k in ("luft_k", "fahrbahn_k", "wind_ms", "regen_kg_m2_s", "boeen_ms"): s[k] = [None]
        self.assertEqual(S.nahe_stationen(fn, *ORT, jetzt=JETZT), [])
        self.assertEqual(len(S.nahe_stationen(fn + S.lies_bufr(NB), *ORT, jetzt=JETZT)), 5)

    def test_kaputte_dateien(self):
        for d in (b"", b"<html>", FN[:5000], b"BUFR" + bytes(40), NB.replace(bytes([0xC7, 102]), bytes([0xC7, 103]), 1)):
            with self.assertRaises((ValueError, IndexError)):
                S.lies_bufr(d)

    def test_ausfall_haelt_nicht_auf(self):
        rufe = []
        def weg(url, timeout=None):
            rufe.append(timeout); raise requests.ConnectTimeout("weg")
        with mock.patch.object(requests, "get", weg), self.assertLogs(S._LOGGER, "WARNING"):
            self.assertEqual(S.hole(*ORT), [])
        self.assertEqual(len(rufe), 2)
        self.assertTrue(all(t and t <= 10 for t in rufe))
        e = S.bewerte([], 0.0, 20.0, 60.0)
        self.assertEqual((e["anzahl"], e["hinweis"]), (0, ""))

    def test_eine_datei_faellt_aus(self):
        def get(url, timeout=None):
            if "DWFN" in url: raise requests.ConnectionError("weg")
            return mock.Mock(content=NB, raise_for_status=lambda: None)
        with mock.patch.object(requests, "get", get), mock.patch.object(S, "ALTER_MAX_MIN", 1e9), self.assertLogs(S._LOGGER, "WARNING"):
            n = S.hole(*ORT)
            self.assertIn("V103", [x["id"] for x in n])
            self.assertEqual({x["paket"] for x in n}, {"strasse"})

    def test_einzelner_defekter_fuehler(self):
        self.assertEqual(S.bewerte([st("A", 80.0), st("B", 0.0)], 0.0, 20, 60)["hinweis"], "")
        self.assertIn("80,0 mm/h bei A", S.bewerte([st("A", 80.0), st("B", 0.0)], 5.0, 20, 60)["hinweis"])       # Radar sieht Regen
        self.assertIn("80,0 mm/h bei A", S.bewerte([st("A", 80.0), st("B", 20.0)], 0.0, 20, 60)["hinweis"])      # zweite Station
        self.assertEqual(S.bewerte([st("A", None, 120.0), st("B", None, 30.0)], 5.0, 20, 60)["hinweis"], "")
        self.assertIn("70,0 km/h bei A", S.bewerte([st("A", None, 70.0), st("B", None, 50.0)], 0.0, 20, 60)["hinweis"])

    def test_archiv_und_abgleich(self):
        with tempfile.TemporaryDirectory() as d:
            p, t = os.path.join(d, "a.db"), datetime(2026, 12, 28, 10, 45)
            con = sqlite3.connect(p)
            con.execute("CREATE TABLE messung (zeit TEXT PRIMARY KEY, temp REAL, regen_60 REAL, boeen REAL, druck REAL)")
            con.execute("INSERT INTO messung VALUES ('2026-12-28T10:40', 6, 0, 44, 1010)"); con.commit(); con.close()
            self.assertEqual(S.abgleich(t, t, p)["urteil"], "nicht bestätigt")                                     # ohne Tabelle strasse
            for _ in range(2):
                S.archiviere(S.bewerte([st("A", 0.0, 72.0), st("B", 0.0, 60.0)], 0.0, 20, 60), p)
            self.assertEqual(S.abgleich(t, t, p), {"urteil": "bestätigt", "regen": 0.0, "boeen": 72.0})
            self.assertEqual(S.abgleich(t + timedelta(days=1), t + timedelta(days=1), p)["urteil"], "keine Messung")
            con = sqlite3.connect(p); zeilen = con.execute("SELECT * FROM strasse").fetchall(); con.close()
            self.assertEqual(len(zeilen), 1)
            self.assertEqual(json.loads(zeilen[0][4]), {"A": [0.0, 72.0], "B": [0.0, 60.0]})
            S.archiviere(S.bewerte([], 0.0, 20, 60), p)                                                            # nichts gemessen, keine Zeile

    def test_ampel_bleibt_unberuehrt(self):
        """Solange nicht verglichen ist, darf der Straßenwert nur in Anzeige, Kontrolllicht-Text und Archiv vorkommen."""
        with open(os.path.join(HIER, "..", "custom_components", "unwetter_ki", "__init__.py"), encoding="utf-8") as f:
            zeilen = [z.strip() for z in f if "strassen" in z]
        self.assertEqual(len(zeilen), 5, zeilen)
        self.assertFalse([z for z in zeilen if any(w in z for w in ("ampel", "gelb", "rot_", "max_1h", "max_boeen", "begr"))])


if __name__ == "__main__":
    unittest.main()
