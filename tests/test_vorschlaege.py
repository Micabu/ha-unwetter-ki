"""v3.0.0: Vorschläge und Kritik der Besucher über den Telegram-Bot. Offline, nur Sandbox."""
import json, os, unittest
from unittest import mock
from test_anmeldung import KEY, TestAnmeldung as Basis
from test_review_fixes import Resp, helpers
from unwetter_ki import anmeldung, vorschlaege


class TestVorschlaege(Basis):
    def setUp(self):
        super().setUp()
        vorschlaege._wartet.clear(); vorschlaege._gesendet.clear()
        p = mock.patch.object(anmeldung.vorschlaege, "_LOGGER"); p.start(); self.addCleanup(p.stop)

    def texte(self):
        return [v["text"] for v in vorschlaege.uebersicht()["liste"]]

    def test_frage_und_antwort_ohne_personendaten(self):
        with mock.patch.object(helpers, "_ha_nachricht") as ha:
            antwort = self.bot("/start idee", "Bitte die Karte\ngrößer <b>machen</b>", person=987654, name="Annabella")[0]
        self.assertEqual(antwort[0], vorschlaege.FRAGE); self.assertIn("angekommen", antwort[1])
        self.assertEqual(self.texte(), ["Bitte die Karte größer <b>machen</b>"])
        roh = open(vorschlaege.DATEI, encoding="utf-8").read(); self.assertNotIn("987654", roh); self.assertNotIn("Annabella", roh)
        self.assertEqual(ha.call_count, 1); self.assertIn("Nr. 1", ha.call_args.args[1]); self.assertNotIn("critical", str(ha.call_args))

    def test_danach_wieder_normal(self):
        self.assertIn("Test</b> = Probealarm", self.bot("Idee", "Gut gemacht", "Hallo zusammen")[0][2]); self.assertEqual(self.texte(), ["Gut gemacht"])

    def test_stopp_im_satz_meldet_nicht_ab(self):
        self.bot(f"/start i_{KEY}"); self.bot("Idee", "Stopp mit den Meldungen nachts")
        self.assertEqual(self.texte(), ["Stopp mit den Meldungen nachts"]); self.assertEqual(anmeldung.empfaenger("i"), [KEY])
        self.assertIn("abgemeldet", self.bot("Idee", "Stopp")[0][1]); self.assertEqual(anmeldung.empfaenger("i"), [])

    def test_ohne_frage_nichts_speichern(self):
        self.bot("Hallo zusammen", "/start xyz"); self.assertEqual(self.texte(), [])
        self.bot("Idee: Mehr Farben"); self.assertEqual(self.texte(), ["Mehr Farben"])
        self.bot("Idee", typ="group"); self.assertEqual(len(vorschlaege._wartet), 0)

    def test_antwort_auf_die_frage_nach_neustart(self):
        self.assertTrue(vorschlaege.ist_antwort("5", vorschlaege.TITEL + "\nSchreiben Sie")); self.assertFalse(vorschlaege.ist_antwort("5", "Hallo"))

    def test_grenzen(self):
        for i in range(6): antwort = self.bot(f"Idee: Nummer {i}")[0][0]
        self.assertIn("morgen", antwort); self.assertEqual(len(self.texte()), 5)
        self.bot("Idee: " + "x" * 3000, person=6); self.assertEqual(len(self.texte()[0]), 1000)
        with mock.patch.object(vorschlaege, "MAX_GESAMT", 6):
            self.assertIn("voll", self.bot("Idee: zu viel", person=7)[0][0])
            vorschlaege.setze_status(1, "erledigt"); self.bot("Idee: passt", person=7); self.assertIn("passt", self.texte()); self.assertNotIn("Nummer 0", self.texte())

    def test_verwaltung(self):
        for t in ("eins", "zwei", "drei"): vorschlaege.von_hand(t)
        self.assertIn("erledigt", vorschlaege.setze_status(3, "erledigt")); vorschlaege.setze_status(1, "geplant")
        self.assertEqual(self.texte(), ["zwei", "eins", "drei"]); u = vorschlaege.uebersicht(); self.assertEqual((u["neu"], u["geplant"], u["erledigt"], u["gesamt"]), (1, 1, 1, 3))
        self.assertIn("gelöscht", vorschlaege.loesche(2)); self.assertIn("nicht mehr", vorschlaege.loesche(2)); self.assertIn("zuerst", vorschlaege.von_hand("  "))

    def test_beschaedigte_datei_bleibt(self):
        vorschlaege.von_hand("alt"); open(vorschlaege.DATEI, "w").write("{kaputt")
        self.assertIn("nicht geklappt", self.bot("Idee: neu")[0][0]); self.assertEqual(open(vorschlaege.DATEI).read(), "{kaputt")

    def test_status_nennt_bot_aber_keine_texte(self):
        vorschlaege.von_hand("Geheimer Text"); st = self.lauf()
        self.assertIn("bot", st["vorschlaege"]); self.assertNotIn("Geheimer Text", json.dumps(st, default=str))


# Die geerbten Anmelde-Tests laufen schon in test_anmeldung.py
for _n in [n for n in dir(Basis) if n.startswith("test_") and n not in TestVorschlaege.__dict__]:
    setattr(TestVorschlaege, _n, None)
del Basis

if __name__ == "__main__":
    unittest.main()
