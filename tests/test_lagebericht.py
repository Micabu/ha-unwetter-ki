"""Sprach-KI im Test-Wächter: Prüfung der Antworten, Häufigkeit und Verhalten bei Ausfällen. Ohne Netz."""
import json, os, shutil, sys, tempfile, types, unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "kopie"))
import lagebericht as L

JETZT = datetime(2027, 1, 1, 18, 1)
ST = {"ampel": "ROT", "ki_begruendung": "GEHEIME BEGRUENDUNG", "titel": "AKUTE UNWETTERGEFAHR",
      "dwd_warnungen_freising": [{"headline": "WARNUNG vor SCHWEREN STURMBÖEN", "ab": "Fr 01.01. 21:00 Uhr"}, {"headline": "WARNUNG vor ORKANARTIGEN BÖEN", "ab": "Fr 01.01. 23:00 Uhr"}],
      "station": {"temp": 4.1, "boeen_60min": 29.2, "regen_60min": 0.0}, "radar_vorschau": {"Sünzhausen": {"jetzt_mm_h": 0.6, "naechste_60min_mm": 0.2}},
      "spitzenwerte_trichter": {"max_boeen_kmh": 35.3, "regen_3h_mm": 0.7, "regen_24h_mm": 3.1}, "trichter_vergleich": {"Sünzhausen": {"bodensaettigung_prozent": 73, "cape": 0}},
      "forecast_7d": [{"datum_iso": "2027-01-01", "hourly": [{"time": f"{h:02d}:00", "temp": 5.0, "precip": 0.1, "gusts": 20.0 + h} for h in range(24)]}]}
GUT = {"lage": "Ab 21:00 Uhr warnt der DWD. Gemessen sind 29,2 km/h.", "stufe": "ORANGE", "grund": "Sturm ab 21 Uhr.", "unsicher": ""}
KI = {"name": "Test", "adresse": "http://ki.test/v1", "modell": "gross", "ersatzmodell": "klein", "schluessel": "GEHEIM"}


def antwort(inhalt, code=200):
    text = inhalt if isinstance(inhalt, str) else json.dumps(inhalt, ensure_ascii=False)
    return types.SimpleNamespace(status_code=code, json=lambda: {"choices": [{"message": {"content": text}}]})


class TestLagebericht(unittest.TestCase):
    def setUp(self):
        self.ort = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.ort)
        os.makedirs(f"{self.ort}/daten")
        for name, teil in dict(ERGEBNIS="daten/ergebnis.json", ZUGANG="ki_zugang.json", ANZEIGE="lagebericht.json", MERKER="daten/merker.json",
                               LISTE="protokoll/l.csv", EINGABEN="protokoll/e.jsonl").items():
            p = mock.patch.object(L, name, f"{self.ort}/{teil}"); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(L, "original_stufe", lambda: "ROT"); p.start(); self.addCleanup(p.stop)
        L.schreibe(L.ERGEBNIS, ST); L.schreibe(L.ZUGANG, {"kis": [KI]})

    def test_angaben_ohne_ampel_mit_beginn(self):
        f = L.angaben(ST, JETZT)
        for verraeter in ("ROT", "GEHEIME", "AKUTE"):
            self.assertNotIn(verraeter, f)
        self.assertIn("STURMBÖEN, gilt noch nicht, beginnt Fr 01.01. 21:00 Uhr (in den nächsten 3 Stunden)", f)
        self.assertIn("23:00 Uhr (erst in mehr als 3 Stunden)", f)
        self.assertIn("im Umkreis von 18:00 bis 21:00 Uhr: Böen 35,3 km/h", f)
        self.assertIn("Regnet es gerade in Sünzhausen? Ja", f)
        self.assertNotIn("17:00 Uhr:", f)

    def test_beginn_ueber_jahreswechsel_und_leer(self):
        self.assertIn("in den nächsten 3", L.beginn("Fr 01.01. 01:00 Uhr", datetime(2026, 12, 31, 23, 0)))
        self.assertIn("gilt bereits seit", L.beginn("Do 31.12. 22:00 Uhr", datetime(2027, 1, 1, 1, 0)))
        self.assertEqual(L.beginn(None, JETZT), "gilt bereits")

    def test_leere_daten_und_zugbahn(self):
        self.assertIn("- keine", L.angaben({}, JETZT))
        utc = lambda minuten: (JETZT - timedelta(minutes=minuten)).astimezone(timezone.utc).isoformat()
        bahn = {"stufe": "ROT", "text": "ROT: Zelle trifft", "stand": utc(6), "eigen": {"abstand_km": 18, "naechster_km": 2.5, "ankunft_min": 30, "mm_h": 40,
                "summe_mm": 22, "richtung": "Nordosten", "tempo_kmh": 35}, "dwd": {"naechster_km": None, "ankunft_min": None}, "beendet": {"zeit": utc(20), "art": "vorbei", "stufe": "ROT"}}
        f = L.angaben({**ST, "zugbahn": bahn}, JETZT)
        self.assertIn("bis auf 2,5 km gegen 18:25 Uhr", f); self.assertIn("ist vorbeigezogen (gemeldet 17:41 Uhr)", f)
        self.assertIn("jetzt 18 km im Nordosten von Sünzhausen", f)
        self.assertNotIn("ROT", f); self.assertNotIn("Vorausberechnung", f)
        self.assertNotIn("frühere", L.angaben({**ST, "zugbahn": {**bahn, "beendet": {"zeit": utc(90), "art": "vorbei"}}}, JETZT))
        self.assertIn("Keine starke Regenzelle", L.angaben({**ST, "zugbahn": {"stufe": "KEINE", "stand": utc(6), "eigen": {}, "dwd": {}, "beendet": {}}}, JETZT))
        for alt in ({**bahn, "stand": utc(45)}, {"stufe": "UNBEKANNT"}):
            self.assertIn("Zugbahn unbekannt", L.angaben({**ST, "zugbahn": alt}, JETZT))

    def test_erfundene_zahlen(self):
        f = L.angaben(ST, JETZT)
        self.assertEqual(L.erfundene_zahlen(GUT, f), [])
        self.assertEqual(L.erfundene_zahlen({**GUT, "lage": "Böen bis 120 km/h, gemessen 29 km/h."}, f), ["120 km/h"])

    def test_zweiter_versuch_bei_erfundener_zahl(self):
        with mock.patch("requests.post", side_effect=[antwort({**GUT, "lage": "Böen 120 km/h"}), antwort(GUT)]) as p:
            b = L.bericht(KI, L.angaben(ST, JETZT))
        self.assertTrue(b["zahlen_ok"]); self.assertEqual(p.call_count, 2)

    def test_ersatzmodell_bei_429(self):
        with mock.patch("requests.post", side_effect=[antwort("", 429), antwort("```json\n" + json.dumps(GUT) + "\n```")]) as p:
            b = L.bericht(KI, L.angaben(ST, JETZT))
        self.assertEqual((b["fehler"], b["stufe"]), ("", "ORANGE"))
        self.assertEqual([c.kwargs["json"]["model"] for c in p.call_args_list], ["gross", "klein"])

    def test_ueberlastet_503(self):
        with mock.patch("time.sleep") as s, mock.patch("requests.post", side_effect=[antwort("", 503), antwort(GUT)]):
            self.assertEqual(L.bericht(KI, L.angaben(ST, JETZT))["modell"], "gross")
        with mock.patch("time.sleep"), mock.patch("requests.post", side_effect=[antwort("", 503)] * 3 + [antwort(GUT)]):
            self.assertEqual(L.bericht(KI, L.angaben(ST, JETZT))["modell"], "klein")

    def test_ausfall_ist_kein_gruen_und_verraet_keinen_schluessel(self):
        with mock.patch("requests.post", side_effect=lambda *a, **k: antwort("Unsinn")):
            L.lauf(True)
        a = L.lies(L.ANZEIGE)
        self.assertEqual((a["zustand"], a["stufe_ki"]), ("Sprach-KI nicht erreichbar", "unbekannt"))
        for w, _, fs in os.walk(self.ort):
            for f in fs:
                if f != "ki_zugang.json":
                    self.assertNotIn("GEHEIM\"", open(os.path.join(w, f)).read()); self.assertNotIn("Bearer", open(os.path.join(w, f)).read())

    def test_lauf_schreibt_nur_eigene_dateien_und_fragt_nicht_doppelt(self):
        with mock.patch("requests.post", return_value=antwort(GUT)) as p:
            L.lauf(); L.lauf()
        self.assertEqual(p.call_count, 1)
        self.assertEqual(p.call_args.args[0], "http://ki.test/v1/chat/completions")
        self.assertEqual(L.lies(L.ERGEBNIS), ST)
        self.assertIn(";ORANGE;ROT;ROT;gross;NEIN;ja;", open(L.LISTE).read())

    def test_alte_daten(self):
        os.utime(L.ERGEBNIS, (1, 1))
        with mock.patch("requests.post") as p:
            L.lauf(True)
        p.assert_not_called()
        self.assertIn("Keine frischen", L.lies(L.ANZEIGE)["zustand"])

    def test_haeufigkeit(self):
        k, neu = L.kennung(ST, "ROT"), ["GRÜN", "GRÜN", [], None]
        m = lambda minuten, n, kenn: {"zeit": (JETZT - timedelta(minutes=minuten)).isoformat(), "tag": "2027-01-01", "anzahl": n, "kennung": kenn}
        self.assertTrue(L.faellig({}, k, JETZT))
        self.assertFalse(L.faellig(m(20, 3, k), k, JETZT)); self.assertTrue(L.faellig(m(60, 3, k), k, JETZT))
        self.assertFalse(L.faellig(m(60, 3, neu), neu, JETZT)); self.assertTrue(L.faellig(m(180, 3, neu), neu, JETZT))
        self.assertFalse(L.faellig(m(60, 20, k), k, JETZT)); self.assertTrue(L.faellig(m(5, 20, neu), k, JETZT))
        self.assertFalse(L.faellig(m(5, 30, neu), k, JETZT))


if __name__ == "__main__":
    unittest.main()
