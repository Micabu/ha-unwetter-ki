"""v2.9.4 Modell-Status je Wettermodell (Punkte auf der Webseite). Nur Sandbox:
    UNWETTER_TEST_SANDBOX=1 python3 -m unittest tests/test_v294.py -v
"""
import pandas as pd

from tests.test_review_fixes import Basis, uk

JETZT = pd.Timestamp("2026-12-21 22:00")


def antwort(**werte):
    zeit = [str(JETZT + pd.Timedelta(hours=h)) for h in range(-2, 5)]
    return {"time": zeit, **{f"precipitation_{m}": w for m, w in werte.items()}}


class TestModellStatus(Basis):
    def test_ok_ausfall_unplausibel(self):
        st = uk._modell_status(antwort(icon_d2=[0.0] * 7, ecmwf_ifs025=[None] * 7, gfs_seamless=[0, 0, 0, 900.0, 0, 0, 0]), JETZT)
        self.assertEqual(st, {"icon_d2": "ok", "ecmwf_ifs025": "ausfall", "gfs_seamless": "unplausibel"})

    def test_kleine_negative_werte_sind_ok(self):
        st = uk._modell_status(antwort(icon_d2=[0.0] * 7, ecmwf_ifs025=[-0.03] * 7, gfs_seamless=[0.0] * 7), JETZT)
        self.assertEqual(st["ecmwf_ifs025"], "ok")

    def test_fehlendes_modell_und_leere_antwort(self):
        self.assertEqual(uk._modell_status(antwort(icon_d2=[0.0] * 7), JETZT)["gfs_seamless"], "ausfall")
        self.assertEqual(set(uk._modell_status({}, JETZT).values()), {"ausfall"})

    def test_status_json(self):
        self.assertEqual(self.lauf(icon_jetzt=2.0)["modell_status"]["icon_d2"], "ok")
        self.assertEqual(set(self.lauf(om="down")["modell_status"].values()), {"ausfall"})
        self.assertEqual(set(self.lauf(om="down", bs="down")["modell_status"].values()), {"ausfall"})


class TestMesspunkte(Basis):
    def test_ringe_gleichmaessig(self):
        import math
        p = uk._messpunkte("Sünzhausen", 48.388, 11.6593)
        self.assertEqual(len(p), 9)
        for name, (la, lo) in p.items():
            km = math.hypot((la - 48.388) * 111.2, (lo - 11.6593) * 111.2 * math.cos(math.radians(48.388)))
            soll = 15 if name.startswith("Fern") else (5 if name.startswith("Sektor") else 0)
            self.assertAlmostEqual(km, soll, delta=0.05, msg=name)


class TestGefahrenRot(Basis):
    def test_ruhig_leer(self):
        self.assertEqual(self.lauf()["gefahren_rot"], [])

    def test_flut(self):
        self.assertIn("FLUT", self.lauf(icon_jetzt=40.0, boden=0.44)["gefahren_rot"])

    def test_sturm_im_testmodus(self):
        st = self.lauf(settings=self.settings(testmodus=True, test_lage="Sturm (100 km/h)"))
        self.assertEqual((st["ampel"], st["gefahren_rot"]), ("ROT", ["STURM"]))

    def test_glatteis(self):
        st = self.lauf(regen=2.0, temp=0.0)
        self.assertEqual(st["ampel"], "ROT")
        self.assertIn("GLATTEIS", st["gefahren_rot"])
