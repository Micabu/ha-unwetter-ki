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
