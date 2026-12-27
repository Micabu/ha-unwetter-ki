"""Offline-Tests v2.9.0 Lernen in allen Sparten (Pegel, Temperatur/Böen, Glätte, Waldbrand).
Nur in einer Sandbox: UNWETTER_TEST_SANDBOX=1 python3 -m unittest tests/test_sparten.py -v
"""
import json, os
from datetime import datetime, timedelta
from unittest import mock

from tests.test_review_fixes import Basis, Resp, make_get, uk, CFG_ENTRY, DATEN  # noqa: F401
from unwetter_ki import sparten, waechter

BIS = datetime(2026, 12, 19, 6, 0)


def fuelle_temp(con, diff_nacht=-2.0, diff_tag=0.5, boeen=(40.0, 52.0), tage=5):
    for h in range(tage * 24):
        z = (BIS - timedelta(hours=h + 1)).strftime("%Y-%m-%dT%H:00")
        nacht = int(z[11:13]) >= 18 or int(z[11:13]) < 8
        con.execute("INSERT OR REPLACE INTO prognose VALUES (?,?,?,?,?,?,?,?,?,?)", ("L" + z, z, 3, 0, 0, 0, 0, 2.0, boeen[0], 1010))
        con.execute("INSERT OR REPLACE INTO messung VALUES (?,?,?,?,?)", (z, 2.0 + (diff_nacht if nacht else diff_tag), 0.0, boeen[0] / 2, 1010))  # 10-Minuten-Wert, zählt beim Lernen nicht
        con.execute("INSERT OR REPLACE INTO boeen_std VALUES (?,?)", (z, boeen[1]))
    con.commit()


class TestKorrektur(Basis):
    def test_temperatur_und_boeen_gelernt(self):
        con = sparten._con()
        fuelle_temp(con)
        k = sparten.temp_boeen_korrektur(con, BIS)
        con.close()
        self.assertEqual(k["temp_nacht"], -2.0)
        self.assertEqual(k["temp_tag"], 0.5)
        self.assertEqual(k["boeen_faktor"], 1.3)  # 52/40 -> auf Obergrenze 1,3 begrenzt

    def test_alte_10_minuten_boeen_zaehlen_nicht(self):
        con = sparten._con()
        fuelle_temp(con); con.execute("DELETE FROM boeen_std"); con.commit()
        k = sparten.temp_boeen_korrektur(con, BIS)
        con.close()
        self.assertEqual((k["n_boeen"], k["boeen_faktor"], k["temp_nacht"]), (0, 1.0, -2.0))

    def test_stundenhoechstwert_wird_archiviert(self):
        with mock.patch("requests.get", side_effect=make_get(st=True)):
            uk._berechne_ki_daten(CFG_ENTRY, self.settings())
        con = waechter._con()
        self.assertEqual((con.execute("SELECT boeen FROM messung").fetchone()[0], con.execute("SELECT boeen FROM boeen_std").fetchone()[0]), (14.0, 31.0))
        # v2.9.6 schreibt weiter in dieselbe Datenbank: Rückweg bleibt offen
        con.execute("INSERT OR REPLACE INTO messung VALUES (?,?,?,?,?)", ("x", 1, 1, 1, 1)); con.close()

    def test_korrektur_nur_vorsichtiger(self):
        k = {"temp_nacht": -2.0, "temp_tag": -1.0, "boeen_faktor": 0.8}
        t_gl, tmin, t_hz, b = sparten.wende_temp_an(1.5, 1.0, 34.5, 60.0, k, 3)
        self.assertEqual((t_gl, tmin), (-0.5, -1.0))   # Glätte/Frost: kälter
        self.assertEqual(t_hz, 34.5)                    # Hitze wird nie abgeschwächt
        self.assertEqual(b, 60.0)                       # Böen nie nach unten
        _, _, t_hz2, _ = sparten.wende_temp_an(1.5, 1.0, 34.5, 60.0, {"temp_tag": 0.8}, 14)
        self.assertEqual(t_hz2, 35.3)

    def test_zu_wenig_daten_keine_korrektur(self):
        con = sparten._con()
        fuelle_temp(con, tage=1)
        k = sparten.temp_boeen_korrektur(con, BIS)
        con.close()
        self.assertEqual((k["temp_nacht"], k["temp_tag"]), (0.0, 0.0))


class TestPegel(Basis):
    def test_anstieg_vorschlag_und_bestaetigung(self):
        werte = {"Moosach (Freising)": [], "Isar (Freising)": []}
        for h in range(72):
            z = (BIS - timedelta(hours=72 - h)).strftime("%Y-%m-%dT%H:%M")
            cm = 60 + (55 if 30 <= h < 40 else 0)  # +55 cm am 17.12.
            sparten.archiviere({"Moosach (Freising)": {"cm": cm}, "Isar (Freising)": {"cm": 200 + (55 if 30 <= h < 40 else 0)}},
                               {"glaette": (0, 0)}, zeit=z)
        e = sparten.tagesjob(bis=BIS)
        offen = e["vorschlaege_offen"]
        self.assertEqual(len(offen), 1)  # Isar ist kein Ortsbach -> kein Vorschlag
        self.assertEqual(offen[0]["station"], "Moosach (Freising)")
        self.assertGreaterEqual(offen[0]["anstieg_cm"], 50)
        txt = sparten.entscheide_vorschlag(True)
        self.assertIn("als Flut-Tag gelernt", txt)
        ev = json.load(open(os.path.join(DATEN, "gelernte_ereignisse.json")))
        self.assertTrue(any(s.startswith(offen[0]["datum"]) for s, _ in ev))
        # gleicher Tag wird nicht erneut vorgeschlagen
        self.assertEqual(sparten.tagesjob(bis=BIS)["vorschlaege_offen"], [])
        self.assertEqual(sparten.entscheide_vorschlag(False), "Kein offener Pegel-Vorschlag.")


class TestWaldbrandGlaette(Basis):
    def test_waldbrand_ausgleich_und_untergrenze(self):
        for d in range(10):
            z = (BIS - timedelta(days=d)).strftime("%Y-%m-%dT12:00")
            sparten.archiviere({}, {"waldbrand": (2, 3), "glaette": (1 if d < 3 else 0, 1 if d < 5 else 0)}, zeit=z)
        e = sparten.tagesjob(bis=BIS)
        self.assertEqual(e["waldbrand"]["ausgleich"], 1)
        self.assertEqual(e["glaette"], {"tage": 10, "beide": 3, "nur_eigen": 0, "nur_dwd": 2})
        self.assertEqual(sparten.waldbrand_stufe(2, 1, None), 3)
        self.assertEqual(sparten.waldbrand_stufe(2, 0, 4), 4)    # DWD ist Untergrenze
        self.assertEqual(sparten.waldbrand_stufe(4, -1, None), 4)  # ohne DWD nie abschwächen
        self.assertEqual(sparten.waldbrand_stufe(4, -1, 3), 3)


class TestEinbau(Basis):
    def test_lauf_archiviert_und_meldet(self):
        st = self.lauf()
        mf = os.path.join(os.path.dirname(uk.__file__), "manifest.json")
        self.assertEqual(st["version"], json.load(open(mf, encoding="utf-8"))["version"])
        self.assertIn("sparten_lernen", st)
        con = sparten._con()
        n = con.execute("SELECT COUNT(*) FROM sparte").fetchone()[0]
        con.close()
        self.assertGreaterEqual(n, 1)

    def test_dwd_waldbrand_index(self):
        import gzip
        heute = datetime.now().strftime("%Y%m%d")
        csv = f"StationsID;Termin;wbi_0;wbi_1;wbi_2\n5404;20200101 04:13;2;2;2\n5404;{heute} 04:14;4;3;3\n"

        def get(url, params=None, timeout=None, **k):
            if "fire_danger_index" in url:
                r = Resp({}, 200, ""); r.content = gzip.compress(csv.encode()); return r
            return make_get()(url, params=params, timeout=timeout, **k)
        with mock.patch("requests.get", side_effect=get):
            self.assertEqual(uk._get_dwd_waldbrand(), 4)
        os.remove("/config/.storage/unwetter_ki_wbi_cache.json")
        with mock.patch("requests.get", side_effect=ConnectionError("weg")):
            self.assertIsNone(uk._get_dwd_waldbrand())
        gestern = (datetime.now() - timedelta(days=1)).strftime("%Y%m%d")
        k = "StationsID;Termin;wbi_0;wbi_1;wbi_2\n"
        self.assertEqual(uk._wbi_heute(k + f"5404;{gestern} 04:14;2;5;1\n", heute), 5)   # gestriger Lauf -> wbi_1
        self.assertIsNone(uk._wbi_heute(k + "5404;20261001 04:14;2;2;2\n", heute))       # außerhalb der Saison
