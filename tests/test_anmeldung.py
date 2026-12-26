"""v3.0.0: Selbst-Anmeldung für den lauten Alarm über den Telegram-Bot. Offline, nur Sandbox."""
import json, os, unittest
from unittest import mock
import requests
from test_review_fixes import CFG_ENTRY, DATEN, Resp, STORE, helpers
from test_v297 import V297
from unwetter_ki import anmeldung

KEY, KEY2, KANAL = "A" * 22, "B" * 22, "uw" + "c" * 22


class TestAnmeldung(V297):
    CFG = {**CFG_ENTRY, "ha_notify_service": "", "telegram_test_chat_id": "7"}

    def setUp(self):
        super().setUp()
        anmeldung._letzte_probe.clear(); anmeldung._bot.clear()

    def bot(self, *texte, person=5, typ="private", bark=200, cfg=None, aus=(), name="Anna <b>"):
        """Nachrichten an den Bot schicken. Gibt (Antworten an die Person, Bark, ntfy, Nachrichten an Michael) zurück."""
        rufe, self.params = [], {}
        def post(url, json=None, **kw):
            rufe.append((url, json))
            if any(x in url for x in aus): raise requests.ConnectionError("aus")
            r = Resp({"ok": True, "result": {}})
            if "day.app" in url and bark != 200:
                r.status_code = bark
                r.raise_for_status = mock.Mock(side_effect=requests.HTTPError(str(bark)))
            return r
        def get(url, params=None, **kw):
            self.params = params
            return Resp({"ok": True, "result": [{"update_id": 10 + i, "message": {"text": t, "chat": {"id": person, "type": typ, "first_name": name}}} for i, t in enumerate(texte)]})
        with mock.patch("requests.post", side_effect=post), mock.patch("requests.get", side_effect=get), mock.patch.object(helpers.time, "sleep"):
            helpers.poll_telegram_feedback(cfg or self.CFG)
        tg = [j for u, j in rufe if u.endswith("/sendMessage")]
        return ([j["text"] for j in tg if j["chat_id"] == person], [j for u, j in rufe if "day.app" in u], [j for u, j in rufe if "ntfy" in u],
                [j["text"] for j in tg if j["chat_id"] == "7"])

    def alarm(self, cfg=None, ampel="ROT", minute=0, aus=()):
        rufe = []
        def post(url, json=None, **kw):
            rufe.append((url, json))
            if any(x in url for x in aus): raise requests.ConnectionError("aus")
            return Resp({"ok": True})
        jetzt = helpers.time.time() + minute * 60
        with mock.patch("requests.post", side_effect=post), mock.patch.object(helpers.time, "sleep"), mock.patch.object(helpers.time, "time", lambda: jetzt):
            helpers.alarm_manager(cfg or self.CFG, ampel, "STURM", "Böen 100", "", 0, 100)
        return [j for u, j in rufe if "day.app" in u], [j for u, j in rufe if "ntfy" in u]

    def test_iphone_anmelden_mit_probealarm(self):
        antwort, bark, ntfy, michael = self.bot(f"/start i_{KEY}")
        self.assertIn("Angemeldet (iPhone)", antwort[0]); self.assertEqual((bark[0]["device_key"], bark[0]["level"], bark[0]["call"], ntfy), (KEY, "critical", "1", []))
        self.assertIn("PROBEALARM", bark[0]["title"]); self.assertEqual(len(michael), 1); self.assertNotIn(KEY, michael[0] + antwort[0])
        self.assertIn("message", self.params["allowed_updates"]); self.assertIn("callback_query", self.params["allowed_updates"])
        self.assertEqual(json.load(open(f"{STORE}/unwetter_ki_tg_offset.json"))["offset"], 11)
        self.assertEqual(self.alarm()[0][0]["device_keys"], [KEY])

    def test_android_anmelden_nur_laute_alarme(self):
        antwort, bark, ntfy, _ = self.bot(f"/start a_{KANAL}")
        self.assertIn("Angemeldet (Android-Handy)", antwort[0]); self.assertEqual((bark, ntfy[0]["topic"], ntfy[0]["priority"]), ([], KANAL, 5))
        self.assertEqual([(x["topic"], x["priority"]) for x in self.alarm()[1]], [(KANAL, 5)])
        self.assertEqual(self.alarm(minute=61)[1], [])   # stündliche Wiederholung nur in Telegram

    def test_falscher_schluessel(self):
        antwort, *_ = self.bot(f"/start i_{KEY}", bark=400); self.assertIn("kennt diesen Schlüssel nicht", antwort[0]); self.assertEqual(anmeldung.empfaenger("i"), [])
        for text in ("/start i_kurz", f"/start x_{KEY}", f"/start i_{KEY}/../x", f"/start a_{KEY}"):
            antwort, bark, ntfy, _ = self.bot(text); self.assertIn("unvollständig", antwort[0], text); self.assertEqual((bark, ntfy), ([], []))

    def test_stoerung_bleibt_angemeldet(self):
        antwort, *_ = self.bot(f"/start i_{KEY}", aus=("day.app",)); self.assertIn("Störung", antwort[0]); self.assertEqual(anmeldung.empfaenger("i"), [KEY])
        self.assertIn("unterwegs", self.bot("Test")[0][0])

    def test_doppelt_und_probepause(self):
        antwort, bark, _, michael = self.bot(f"/start i_{KEY}", f"/start i_{KEY}", "test")
        self.assertEqual((len(antwort), len(bark), len(michael)), (3, 1, 1)); self.assertIn("schon angemeldet", antwort[1]); self.assertIn("eine Minute", antwort[2])

    def test_stopp_loescht_alles(self):
        self.bot(f"/start i_{KEY}", f"/start a_{KANAL}"); self.bot(f"/start i_{KEY2}", person=6)
        self.assertIn("gelöscht", self.bot("Stopp")[0][0]); self.assertEqual((anmeldung.empfaenger("i"), anmeldung.empfaenger("a")), ([KEY2], []))
        self.assertNotIn(KEY, open(anmeldung.DATEI).read()); self.assertIn("nicht angemeldet", self.bot("/stop")[0][0])

    def test_grenzen(self):
        with mock.patch.dict(anmeldung.MAX, {"i": 1}):
            self.bot(f"/start i_{KEY}"); self.assertIn("alle Plätze belegt", self.bot(f"/start i_{KEY2}", person=6)[0][0])
        self.bot(*[f"/start i_{c * 22}" for c in "CDE"]); self.assertEqual(len(anmeldung.empfaenger("i")), 3)

    def test_gruppe_und_unsinn(self):
        self.assertEqual(self.bot(f"/start i_{KEY}", typ="supergroup"), ([], [], [], [])); self.assertIn("anmelden/", self.bot("hallo")[0][0])

    def test_beschaedigte_liste_wird_nie_ueberschrieben(self):
        os.makedirs(DATEN, exist_ok=True); open(anmeldung.DATEI, "w").write("{kaputt")
        self.assertIn("nicht geklappt", self.bot(f"/start i_{KEY}")[0][0]); self.assertEqual(open(anmeldung.DATEI).read(), "{kaputt")
        self.alarm({**self.CFG, "bark_keys": KEY2})   # von Hand eingetragene Handys klingeln trotzdem

    def test_testmodus_weckt_niemand_aus_der_liste(self):
        self.bot(f"/start i_{KEY}", f"/start a_{KANAL}"); self.assertEqual(self.alarm(helpers.test_cfg(self.CFG)), ([], []))

    def test_von_hand_und_angemeldet_klingelt_einmal(self):
        self.bot(f"/start i_{KEY}"); self.assertEqual(self.alarm({**self.CFG, "bark_keys": f"{KEY2},{KEY}"})[0][0]["device_keys"], [KEY2, KEY])

    def test_ausfall_von_ntfy_haelt_nicht_auf(self):
        with mock.patch.object(anmeldung, "empfaenger", lambda art: [f"k{i}" for i in range(50)] if art == "a" else []):
            self.assertEqual(len(self.alarm(aus=("ntfy",))[1]), 6)

    def test_betreiber_liste_und_entfernen(self):
        self.bot(f"/start i_{KEY}", f"/start a_{KANAL}"); self.bot(f"/start i_{KEY2}", person=6, name="Berta")
        liste = self.bot("Liste", person="7")[0]; self.assertIn("2 iPhone, 1 Android", liste[0]); self.assertIn("1. Anna &lt;b&gt; · iPhone", liste[0]); self.assertIn("3. Berta · iPhone", liste[0])
        self.assertNotIn(KEY, "".join(liste))
        antwort = self.bot("Entfernen 1", person="7")[0]; self.assertIn("ist entfernt", antwort[0]); self.assertEqual((anmeldung.empfaenger("i"), anmeldung.empfaenger("a")), ([KEY2], [KANAL]))
        self.assertIn("2. Anna", antwort[0]); self.assertIn("gibt es nicht", self.bot("entfernen 1", person="7")[0][0]); self.assertIn("Nummer aus der", self.bot("Entfernen", person="7")[0][0])
        with mock.patch.object(anmeldung, "MAX_JE_PERSON", 200): self.bot(*[f"/start a_uw{i:022d}" for i in range(40)])
        self.assertTrue(all(len(t) < 4096 for t in self.bot("Liste", person="7")[0]))

    def test_liste_nur_fuer_betreiber(self):
        self.bot(f"/start i_{KEY}")
        for cfg in (self.CFG, {**self.CFG, "telegram_test_chat_id": ""}):
            for text in ("Liste", "Entfernen 1"):
                antwort = self.bot(text, person=6, cfg=cfg)[0]; self.assertIn("Hier melden Sie sich", antwort[0]); self.assertNotIn("Anna", antwort[0])
        self.assertEqual(anmeldung.empfaenger("i"), [KEY])

    def test_botname_im_status_ohne_schluessel(self):
        self.bot(f"/start i_{KEY}")
        with mock.patch("requests.get", return_value=Resp({"ok": True, "result": {"username": "TestBot"}})): self.assertEqual(anmeldung.bot_name(self.CFG), "TestBot")
        st = self.lauf(); self.assertEqual(st["anmeldung"], {"bot": "TestBot"}); self.assertNotIn(KEY, json.dumps(st, default=str))


if __name__ == "__main__":
    unittest.main()
