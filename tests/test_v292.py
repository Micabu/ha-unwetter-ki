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


class TestV293Wecker(Basis):
    """v2.9.3 (M11): HA-App-Alarm über den HA-Dienst, aus einem Hintergrund-Thread."""
    def test_wecker_ruft_ha_dienst(self):
        import asyncio, threading
        from unwetter_ki import helpers
        loop = asyncio.new_event_loop(); calls = []
        threading.Thread(target=loop.run_forever, daemon=True).start()
        class Dienste:
            async def async_call(self, dom, svc, data, blocking=False):
                calls.append((dom, svc, data))
        class FakeHass:
            pass
        h = FakeHass(); h.loop = loop; h.services = Dienste()
        helpers.setze_hass(h)
        try:
            helpers.sende_ha_wecker({"ha_notify_service": "notify.mobile_app_x", "_testmodus": True}, "ALARM", "Text")
        finally:
            helpers.setze_hass(None); loop.call_soon_threadsafe(loop.stop)
        self.assertEqual(len(calls), 1)
        dom, svc, data = calls[0]
        self.assertEqual((dom, svc), ("notify", "mobile_app_x"))
        self.assertTrue(data["title"].startswith("🧪 TEST"))
        self.assertEqual(data["data"]["push"]["sound"]["critical"], 1)

    def test_wecker_ohne_dienst_still(self):
        from unwetter_ki import helpers
        helpers.sende_ha_wecker({"ha_notify_service": ""}, "A", "B")


class TestV294Grenze(Basis):
    """v2.9.4 (M12): kleine negative Modellwerte still auf 0, echte Ausreißer weiter melden (mit Vorzeichen)."""
    def test_kleine_negative_still(self):
        import pandas as pd
        prot = []
        s = uk._modell_grenze(pd.Series([-0.03, 0.0, 1.2]), "regen", prot, "ECMWF X")
        self.assertEqual(list(s), [0.0, 0.0, 1.2])
        self.assertEqual(prot, [])

    def test_echte_ausreisser_gemeldet(self):
        import pandas as pd
        prot = []
        s = uk._modell_grenze(pd.Series([-3.0, 900.0, 2.0]), "regen", prot, "ICON X")
        self.assertEqual(list(s), [0.0, 0.0, 2.0])
        self.assertEqual(prot, ["ICON X=900"])
        prot = []
        uk._modell_grenze(pd.Series([-3.0, 1.0]), "regen", prot, "GFS X")
        self.assertEqual(prot, ["GFS X=-3"])
