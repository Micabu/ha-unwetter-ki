"""v2.9.6: DWD-Glättewarnungen erreichen Ampel, Kachel und Lern-Abgleich. Nur Sandbox:
UNWETTER_TEST_SANDBOX=1 python3 -m unittest tests/test_v296.py -v
"""
from datetime import datetime, timedelta
from unittest import mock

from tests.test_review_fixes import Basis, Resp, make_get, uk, CFG_ENTRY  # noqa: F401
from unwetter_ki import helpers, sparten, waechter


def warnung(event):
    return {"event_de": event, "headline_de": f"Amtliche WARNUNG vor {event}"}


class TestDwdGlaette(Basis):
    def lauf_mit(self, *events, ausfall=False, temp=5.0):
        """Ein Lauf bei mildem, trockenem Wetter: ohne DWD-Warnung wäre alles GRÜN."""
        basis = make_get(temp=temp, boden=0.25)

        def get(url, params=None, timeout=None, **k):
            if "/alerts?lat=" in url:  # Abruf für den eigenen Ort (Nachbarpunkte nutzen params)
                if ausfall:
                    raise ConnectionError("weg")
                return Resp({"alerts": [warnung(e) for e in events]})
            return basis(url, params=params, timeout=timeout, **k)
        with mock.patch("requests.get", side_effect=get), \
                mock.patch.object(uk, "github_upload"), \
                mock.patch.object(helpers, "sende_telegram") as tg, mock.patch.object(helpers, "sende_ha_wecker") as we:
            st = uk._berechne_ki_daten(dict(CFG_ENTRY), self.settings())
        self.nachrichten = tg.call_count + we.call_count
        return st

    def archiv(self):
        con = sparten._con()
        try:
            return con.execute("SELECT eigen, amtlich FROM sparte WHERE sparte=?", (sparten.GLAETTE,)).fetchall()
        finally:
            con.close()

    def test_ohne_warnung_gruen(self):
        st = self.lauf_mit()
        self.assertEqual((st["ampel"], st["gefahren_check"]["glatteis"]["stufe"]), ("GRUEN", "GRUEN"))
        self.assertEqual(self.archiv(), [(0.0, 0.0)])

    def test_glaette_gelb_ohne_alarm(self):
        st = self.lauf_mit("GLÄTTE")
        self.assertEqual((st["ampel"], st["gefahren_check"]["glatteis"]["stufe"]), ("GELB", "GELB"))
        self.assertIn("Amtliche DWD-Warnung vor Glätte", st["ki_begruendung"])
        self.assertEqual(self.nachrichten, 0)
        self.assertEqual(self.archiv(), [(0.0, 1.0)])  # eigene Stufe bleibt 0: ehrlicher Vergleich

    def test_glatteis_bleibt_rot(self):
        self.assertEqual(self.lauf_mit("GLATTEIS")["ampel"], "ROT")

    def test_frost_nebel_leichter_schnee_weiter_still(self):
        self.assertEqual(self.lauf_mit("FROST", "NEBEL", "LEICHTER SCHNEEFALL")["ampel"], "GRUEN")

    def test_abruf_ausfall_kein_eintrag(self):
        self.lauf_mit(ausfall=True)
        self.assertEqual(self.archiv(), [(0.0, None)])
        con = sparten._con()
        try:
            self.assertEqual(sparten.glaette_abgleich(con, datetime.now() + timedelta(minutes=1)), {"stunden": 0})
        finally:
            con.close()

    def test_alte_eintraege_zaehlen_nicht(self):
        z = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        sparten.archiviere({}, {"glatteis": (1, 0)}, zeit=z)
        sparten.archiviere({}, {sparten.GLAETTE: (1, 1)}, zeit=z)
        con = sparten._con()
        try:
            e = sparten.glaette_abgleich(con, datetime.now())
        finally:
            con.close()
        self.assertEqual((e["beide"], e["nur_eigen"]), (1, 0))

    def test_tagesbericht_nicht_fraglich(self):
        con = waechter._con()
        con.execute("INSERT INTO messung VALUES ('2026-12-20T10:00', 3.0, 0.0, 10.0, 1020.0)")
        con.execute("INSERT INTO entscheidung (zeit, ampel, begr) VALUES ('2026-12-20T10:00', 'GELB', 'Amtliche DWD-Warnung vor Glätte: ...')")
        con.commit(); con.close()
        self.assertEqual(waechter.tagesbericht("2026-12-20")["phasen"][0]["urteil"], "amtliche Warnung übernommen")
