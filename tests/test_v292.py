"""v2.9.2 Testplan-Mängel M1/M2/M3/M7. Nur Sandbox:
    UNWETTER_TEST_SANDBOX=1 python3 -m unittest tests/test_v292.py -v
"""
from unittest import mock

from tests.test_review_fixes import Basis, uk, CFG_ENTRY, make_get  # noqa: F401


class TestV292(Basis):
    def test_m1_om_langsam_nur_zwei_versuche(self):
        n = {"om": 0}
        basis = make_get(om="down", bs="ok")
        def get(url, *a, **k):
            if "open-meteo" in url:
                n["om"] += 1
            return basis(url, *a, **k)
        with mock.patch("requests.get", side_effect=get):
            st = uk._berechne_ki_daten(CFG_ENTRY, self.settings())
        self.assertLessEqual(n["om"], 4)  # vorher 3 Abrufe je Punkt (~30)
        self.assertIn(st["ampel"], ("GRUEN", "GELB"))

    def test_m2_blind_klare_meldung(self):
        st = self.lauf(om="down", bs="down")
        self.assertEqual(st["ampel"], "GELB")
        self.assertEqual(st["titel"], "KEINE WETTERDATEN")
        self.assertNotIn("Glätte", st["ki_begruendung"])

    def test_m3_unmoegliche_modellwerte_kein_rot(self):
        st = self.lauf(icon_jetzt=900.0)
        self.assertNotEqual(st["ampel"], "ROT")

    def test_m3_echter_modellwert_bleibt(self):
        st = self.lauf(icon_jetzt=40.0, boden=0.44)
        self.assertEqual(st["ampel"], "ROT")

    def test_m7_trockener_boden_nicht_gesaettigt(self):
        st = self.lauf(regen=12.0, boden=0.20)
        self.assertNotIn("Gesättigter Boden", st["ki_begruendung"])
        self.assertNotIn("gesättigtem Boden", st["ki_begruendung"])
