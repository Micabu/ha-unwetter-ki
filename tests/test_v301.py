"""v3.0.1: Alarmtext nennt den echten Grund (Michael 01.01.2027: ROT mit "Böen bis 30.6 km/h"). Offline, nur Sandbox."""
import re, unittest
from datetime import datetime, timedelta
from unittest import mock
import pandas as pd
from test_review_fixes import Resp, helpers, uk
from test_selbstkontrolle import IN, WARN, Welt
from unwetter_ki import waechter

SCHWER = "Es treten schwere Sturmböen mit Geschwindigkeiten zwischen 75 km/h (21 m/s, 41 kn, Bft 9) und 90 km/h (25 m/s, 48 kn, Bft 10) auf. In exponierten Lagen muss mit orkanartigen Böen bis 105 km/h gerechnet werden."
ORKAN = "Es treten orkanartige Böen mit Geschwindigkeiten zwischen 90 km/h (25 m/s, 48 kn, Bft 10) und 110 km/h (31 m/s) auf."


class TestGrund(Welt):
    def welt(self, spaeter=None, **kw):
        """spaeter: Böen (km/h) ab der 5. Stunde, vorher gilt boeen."""
        basis = super().welt(**kw)
        def get(url, params=None, timeout=None, **k):
            r = basis(url, params=params, timeout=timeout, **k)
            if spaeter and "open-meteo" in url and "models" not in (params or {}):
                j = r.json(); ab = datetime.now() + timedelta(hours=4)
                j["hourly"]["wind_gusts_10m"] = [spaeter if pd.Timestamp(t) >= ab else g for t, g in zip(j["hourly"]["time"], j["hourly"]["wind_gusts_10m"])]
                return Resp(j)
            return r
        return get

    def warnungen(self, beginn=2):
        return [WARN("ORKANARTIGE BÖEN", "Amtliche UNWETTERWARNUNG vor ORKANARTIGEN BÖEN", severity="severe", onset=IN(beginn + 2), expires=IN(beginn + 7), description_de=ORKAN),
                WARN("SCHWERE STURMBÖEN", "Amtliche WARNUNG vor SCHWEREN STURMBÖEN", severity="moderate", onset=IN(beginn), expires=IN(beginn + 11), description_de=SCHWER)]

    def test_abend_des_ersten_januar(self):
        nachr = self.nachrichten()
        with mock.patch.object(helpers, "sende_weckruf") as laut:
            st, tg = self.l(alerts=self.warnungen(), boeen=30.6, spaeter=80.0)
        b = st["ki_begruendung"]
        self.assertEqual(st["ampel"], "ROT")
        self.assertRegex(b, r"^DWD: Amtliche WARNUNG vor SCHWEREN STURMBÖEN \(75 bis 90 km/h, ab .*\d\d:\d\d Uhr\) und Amtliche UNWETTERWARNUNG vor ORKANARTIGEN BÖEN \(90 bis 110 km/h, ab .*Uhr\)\. Jetzt ist es noch ruhig")
        self.assertIn("Böen bis etwa 80 km/h", b)
        for text in (b, tg, laut.call_args[0][2]): self.assertNotIn("30.6", text)
        self.assertRegex(tg, r"STURMGEFAHR \(ab .*Uhr, laut DWD bis 110 km/h\)")
        kl = st["meldungen"]["aktuell"][0]["klartext"]
        self.assertNotIn("harmlos", kl); self.assertIn("Wegen der Sturmwarnung", kl)
        f = self.funde(st)["Entscheidung"]["text"]
        self.assertIn("ab ", f); self.assertIn("etwa 80 km/h", f); self.assertIn("Nächste 3 Stunden", f)
        self.assertTrue([n for n in nachr if "etwa 80 km/h" in n[1]])

    def test_sturm_laeuft_schon(self):
        st, _ = self.l(alerts=self.warnungen(-3), boeen=70.0)
        self.assertRegex(st["ki_begruendung"], r"75 bis 90 km/h, gilt bis .*Uhr"); self.assertNotIn("noch ruhig", st["ki_begruendung"])

    def test_eigene_grenze_erreicht_nennt_eigenen_wert(self):
        st, tg = self.l(alerts=self.warnungen(), boeen=95.0)
        self.assertIn("Schwere Böen bis 95.0 km/h erwartet", st["ki_begruendung"]); self.assertIn("STURMGEFAHR (Böen 95.0 km/h)", tg)

    def test_ohne_zeitraum_staerke_und_wetterdaten(self):
        st, tg = self.l(alerts=[WARN("ORKANBÖEN")])
        self.assertEqual(st["ki_begruendung"], "DWD: Amtliche WARNUNG vor ORKANBÖEN."); self.assertIn("STURMGEFAHR (DWD-Warnung)", tg)
        st, _ = self.l(20, om=False, bs=False, alerts=self.warnungen())
        self.assertEqual(st["ampel"], "ROT"); self.assertNotIn("ruhig", st["ki_begruendung"]); self.assertNotIn("Eigene Vorhersage", st["ki_begruendung"])

    def test_ruhige_lage_bleibt_harmlos(self):
        st, _ = self.l(boeen=30.0)
        self.assertIn("für Gebäude harmlos", st["meldungen"]["aktuell"][0]["klartext"])

    def test_andere_dwd_gruende_nennen_beginn(self):
        st, _ = self.l(alerts=[WARN("HAGEL", onset=IN(2), expires=IN(5))])
        self.assertRegex(st["ki_begruendung"], r"vor HAGEL \(ab .*Uhr\)")


if __name__ == "__main__": unittest.main()
