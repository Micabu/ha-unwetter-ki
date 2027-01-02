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
        p = mock.patch.object(helpers, "DIALOG_SEK", 0); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(helpers.threading, "Timer"); p.start(); self.addCleanup(p.stop)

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
        return ([j["text"] for j in tg if str(j["chat_id"]) == str(person)], [j for u, j in rufe if "day.app" in u], [j for u, j in rufe if "ntfy" in u],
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
        self.assertIn("PROBEALARM", bark[0]["title"]); self.assertEqual(michael, []); self.assertNotIn(KEY, antwort[0])
        self.assertIn("message", self.params["allowed_updates"]); self.assertIn("callback_query", self.params["allowed_updates"])
        self.assertEqual(json.load(open(f"{STORE}/unwetter_ki_tg_offset.json"))["offset"], 11)
        self.assertEqual(self.alarm()[0][0]["device_keys"], [KEY])

    def test_android_anmelden_nur_laute_alarme(self):
        antwort, bark, ntfy, _ = self.bot(f"/start a_{KANAL}")
        self.assertIn("Angemeldet (Android-Handy)", antwort[0]); self.assertEqual((bark, ntfy[0]["topic"], ntfy[0]["priority"]), ([], KANAL, 5))
        self.assertEqual([(x["topic"], x["priority"]) for x in self.alarm()[1]], [(KANAL, 5)])
        self.assertEqual((self.alarm(minute=61), self.alarm(minute=121)), (([], []), ([], [])))   # Erinnerung nur in Telegram

    def test_falscher_schluessel(self):
        antwort, *_ = self.bot(f"/start i_{KEY}", bark=400); self.assertIn("kennt diesen Schlüssel nicht", antwort[0]); self.assertEqual(anmeldung.empfaenger("i"), [])
        for text in ("/start i_kurz", f"/start x_{KEY}", f"/start i_{KEY}/../x", f"/start a_{KEY}"):
            antwort, bark, ntfy, _ = self.bot(text); self.assertIn("unvollständig", antwort[0], text); self.assertEqual((bark, ntfy), ([], []))

    def test_stoerung_bleibt_angemeldet(self):
        antwort, *_ = self.bot(f"/start i_{KEY}", aus=("day.app",)); self.assertIn("Störung", antwort[0]); self.assertEqual(anmeldung.empfaenger("i"), [KEY])
        self.assertIn("unterwegs", self.bot("Test")[0][0])

    def test_doppelt_und_probepause(self):
        antwort, bark, _, michael = self.bot(f"/start i_{KEY}", f"/start i_{KEY}", "test")
        self.assertEqual((len(bark), len(michael)), (1, 0)); self.assertIn("schon angemeldet", antwort[2]); self.assertIn("eine Minute", antwort[3])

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

    def test_weckruf_zuletzt_und_zweites_klingeln(self):
        self.bot(f"/start i_{KEY}"); rufe = []
        with mock.patch("requests.post", side_effect=lambda url, json=None, **kw: rufe.append((url, json)) or Resp({"ok": True})), mock.patch.object(helpers.time, "sleep"), mock.patch.object(helpers.threading, "Timer") as timer:
            helpers.alarm_manager(self.CFG, "ROT", "STURM", "Böen 100", "", 0, 100)
            bark = next(i for i, (u, _) in enumerate(rufe) if "day.app" in u)
            self.assertEqual([j["disable_notification"] for u, j in rufe if "sendMessage" in u], [False, True, True]); self.assertFalse(any(not j["disable_notification"] for u, j in rufe[bark:] if "sendMessage" in u))
            sek, fn, args, kw = timer.call_args.args
            self.assertEqual(sek, 45); fn(*args, **kw); erst, zweit = [j for u, j in rufe if "day.app" in u]; self.assertEqual(erst, zweit); self.assertEqual((erst["device_keys"], erst["call"], bool(erst["id"])), ([KEY], "1", True))
            timer.reset_mock(); helpers.sende_weckruf(self.CFG, "t", "x", leise=True); timer.assert_not_called()

    def test_antwort_des_bots_ist_leise(self):
        with mock.patch.object(helpers, "sende_telegram", return_value=True) as tg: self.bot(f"/start i_{KEY}", "Test")
        self.assertTrue(tg.call_args_list); self.assertTrue(all(c.kwargs.get("leise") for c in tg.call_args_list))

    def test_ausfall_von_ntfy_haelt_nicht_auf(self):
        with mock.patch.object(anmeldung, "empfaenger", lambda art: [f"k{i}" for i in range(50)] if art == "a" else []):
            self.assertEqual(len(self.alarm(aus=("ntfy",))[1]), 6)

    def knopf(self, data, person=5):
        rufe = []
        upd = {"update_id": 99, "callback_query": {"id": "1", "data": data, "from": {"id": person}, "message": {"chat": {"id": person}, "message_id": 3}}}
        with mock.patch("requests.post", side_effect=lambda url, json=None, **kw: rufe.append((url, json)) or Resp({"ok": True})), mock.patch("requests.get", return_value=Resp({"ok": True, "result": [upd]})):
            helpers.poll_telegram_feedback(self.CFG)
        return rufe

    def geraet(self, nr): return next(g for g in anmeldung.uebersicht()["liste"] if g["nr"] == nr)

    def test_uebersicht_ohne_schluessel_und_kennung(self):
        self.bot(f"/start i_{KEY}", person=998877); self.bot(f"/start a_{KANAL}", person=6, name="Berta")
        u = anmeldung.uebersicht(); self.assertEqual((u["iphone"], u["android"], u["neu"], u["probleme"], u["offen"]), (1, 1, 2, 0, True))
        self.assertEqual([(g["nr"], g["name"], g["handy"], g["tage"], g["probe"]["erg"]) for g in u["liste"]], [(2, "Berta", "Android-Handy", 0, "ok"), (1, "Anna <b>", "iPhone", 0, "ok")])
        for geheim in (KEY, KANAL, "998877"): self.assertNotIn(geheim, json.dumps(u))

    def test_neue_anmeldung_meldet_home_assistant(self):
        with mock.patch.object(helpers, "sende_ha_wecker") as ha:
            self.bot(f"/start i_{KEY}", f"/start i_{KEY}")
        self.assertEqual(ha.call_count, 1); self.assertIn("Nummer 1", ha.call_args.args[2]); self.assertTrue(ha.call_args.kwargs["leise"])

    def test_verwalten(self):
        self.bot(f"/start i_{KEY}", f"/start a_{KANAL}")
        with mock.patch.object(helpers, "sende_telegram") as tg:
            self.assertIn("heißt jetzt Oma Resi", anmeldung.benenne_um(1, " Oma Resi ")); self.assertIn("Namen eintragen", anmeldung.benenne_um(1, " "))
            self.assertIn("ist entfernt", anmeldung.entferne_nr(self.CFG, 1)); self.assertEqual(tg.call_args.args[0]["telegram_chat_id"], "5")
            self.assertIn("nicht mehr angemeldet", anmeldung.entferne_nr(self.CFG, 1))
        self.assertEqual((anmeldung.empfaenger("i"), anmeldung.empfaenger("a")), ([], [KANAL]))
        self.assertNotIn("Oma", open(anmeldung.VERLAUF).read() + open(anmeldung.DATEI).read())   # nach dem Entfernen bleibt kein Name
        self.bot(f"/start i_{KEY2}", person=6); self.assertEqual(self.geraet(3)["name"], "Anna <b>")   # Nummern werden nie neu vergeben

    def test_von_hand_ohne_telegram(self):
        def post(url, json=None, **kw):
            r = Resp({"ok": True}); r.status_code = 400 if json.get("device_key") == KEY2 else 200; return r
        with mock.patch("requests.post", side_effect=post):
            self.assertIn("Eingetragen", anmeldung.von_hand("Oma", "https://api.day.app/" + KEY + "/Push")); self.assertIn("schon angemeldet", anmeldung.von_hand("Oma", KEY))
            self.assertIn("vollständigen Schlüssel", anmeldung.von_hand("Oma", "kurz")); self.assertIn("Nicht eingetragen", anmeldung.von_hand("Opa", KEY2))
        self.assertEqual(anmeldung.empfaenger("i"), [KEY]); self.assertEqual(self.geraet(1)["weg"], "von Hand")
        with mock.patch.object(helpers, "sende_telegram") as tg: anmeldung.entferne_nr(self.CFG, 1); tg.assert_not_called()

    def test_geklingelt_nachfrage(self):
        antwort = self.bot(f"/start i_{KEY}")[0]; self.assertEqual(len(antwort), 2); self.assertIn("laut geklingelt", antwort[1])
        self.assertEqual(len(self.bot("hallo")[0]), 1)
        self.knopf("hoer_nein_1", person=6); self.assertIsNone(self.geraet(1)["gehoert"])   # fremdes Handy
        rufe = self.knopf("hoer_nein_1"); self.assertEqual((self.geraet(1)["gehoert"], self.geraet(1)["problem"]), ("nein", "nicht gehört")); self.assertEqual([k["text"][2:] for k in self.naechste(rufe)["reply_markup"]["inline_keyboard"][0]], ["Stumm", "Nicht stören", "Normal"]); self.knopf("stumm_ruhe_1"); self.assertEqual(self.geraet(1)["stumm"], "ruhe"); self.assertIn("Kritische Hinweise", self.naechste(self.knopf("handy_nein_1"))["text"])

    def naechste(self, rufe): return next(j for u, j in rufe if u.endswith("editMessageText"))

    def test_fragen_nach_dem_probealarm(self):
        frage = self.bot(f"/start a_{KANAL}")[0][1]; self.assertIn("Wofür?", frage); self.assertIn("freiwillig", frage)
        r = self.naechste(self.knopf("hoer_ja_1")); self.assertIn("Wie oft", r["text"]); self.assertEqual([k["callback_data"] for k in r["reply_markup"]["inline_keyboard"][0]], ["oft_1_1", "oft_5_1", "oft_mehr_1"])
        self.assertIn("eingestellt", self.naechste(self.knopf("oft_mehr_1"))["text"]); r = self.naechste(self.knopf("stumm_ja_1")); self.assertIn("Welches Modell", r["text"]); self.assertIn("Samsung", r["text"])
        self.assertIn("funktioniert", self.bot("Samsung  Galaxy\nA54")[0][0]); g = self.geraet(1)
        self.assertEqual((g["gehoert"], g["oft"], g["stumm"], g["modell"], g["problem"]), ("ja", "öfter", "ja", "Samsung Galaxy A54", ""))
        self.assertIn("anmelden/", self.bot("Samsung")[0][0])   # nur einmal gefragt, danach wieder normale Antwort
        anmeldung._letzte_probe.clear(); self.assertEqual(len(self.bot("Test")[0]), 2); g = self.geraet(1); self.assertEqual((g["gehoert"], g["oft"], g["stumm"], g["modell"]), (None, "", None, "Samsung Galaxy A54"))
        r = self.naechste(self.knopf("stumm_nein_1")); self.assertNotIn("reply_markup", r)   # Modell ist bekannt: nicht noch einmal fragen
        self.bot("Stopp"); self.assertNotIn("Samsung", open(anmeldung.DATEI).read() + open(anmeldung.VERLAUF).read())

    def test_bot_antwortet_waehrend_der_fragen_sofort(self):
        uhr, abfragen = [1000.0], []
        nachricht = [{"update_id": 5, "message": {"text": "hallo", "chat": {"id": 5, "type": "private"}}}]
        def lauf(folge):
            abfragen.clear()
            def get(url, params=None, timeout=0, **kw):
                abfragen.append(params["timeout"]); uhr[0] += params["timeout"]
                if len(abfragen) > len(folge): return Resp({"ok": True, "result": []})
                if folge[len(abfragen) - 1] is None: raise requests.ConnectionError("aus")
                return Resp({"ok": True, "result": folge[len(abfragen) - 1]})
            with mock.patch("requests.get", side_effect=get), mock.patch.object(helpers, "sende_telegram", return_value=True), mock.patch.object(helpers, "DIALOG_SEK", 60), mock.patch.object(helpers.time, "time", lambda: uhr[0]):
                helpers.poll_telegram_feedback(self.CFG)
            return abfragen
        self.assertEqual(lauf([[]]), [1])                              # ruhig: eine kurze Abfrage wie bisher
        self.assertEqual(lauf([nachricht]), [1] + [10] * 6)            # danach 60 s lang sofort reagieren
        self.assertEqual(lauf([nachricht, None]), [1, 10])             # Störung: aufhören, der nächste Takt übernimmt
        self.assertLessEqual(len(lauf([nachricht] * 100)), 32)         # nie länger als 5 Minuten

    def test_nur_einmal_geklingelt_und_ueberspringen(self):
        self.bot(f"/start a_{KANAL}"); self.knopf("hoer_ja_1"); self.knopf("oft_1_1"); self.assertEqual(self.geraet(1)["problem"], "nur kurz")
        self.knopf("stumm_ja_1"); r = self.naechste(self.knopf("handy_nein_1")); self.assertIn("dauerhaft alarmieren", r["text"]); self.assertEqual(self.geraet(1)["modell"], "")
        self.knopf("stumm_ja_1"); self.assertEqual(self.knopf("oft_7_1"), [])

    def test_modell_frage_verfaellt_und_befehle_gehen_vor(self):
        self.bot(f"/start a_{KANAL}"); self.knopf("stumm_ja_1"); self.assertIn("Minute", self.bot("Test")[0][0]); self.assertEqual(self.geraet(1)["modell"], "")
        d = anmeldung._lade(); d["5"][0]["frage"] = "2026-01-01 00:00"; anmeldung._speichere(d); self.assertIn("anmelden/", self.bot("Pixel 8")[0][0]); self.assertEqual(self.geraet(1)["modell"], "")

    def test_fragen_nach_probealarm_aus_home_assistant(self):
        self.bot(f"/start a_{KANAL}"); self.bot(f"/start i_{KEY}", person=6)
        with mock.patch("requests.post", return_value=Resp({"ok": True})): anmeldung.von_hand("Oma", KEY2)
        with mock.patch("requests.post", return_value=Resp({"ok": True})), mock.patch.object(helpers, "sende_telegram", return_value=True) as tg:
            anmeldung.probe_nr(1, self.CFG); self.assertEqual([c.args[0]["telegram_chat_id"] for c in tg.call_args_list], ["5"])
            tg.reset_mock(); anmeldung.frage_nach(self.CFG, [1, 2, 3, 9]); self.assertEqual([c.args[0]["telegram_chat_id"] for c in tg.call_args_list], ["5", "6"])

    def test_zustellung_je_handy(self):
        self.bot(f"/start i_{KEY}"); self.bot(f"/start i_{KEY2}", person=6)
        daten = {"data": [{"code": 200, "device_key": KEY}, {"code": 400, "device_key": KEY2, "message": "failed to get device token: x"}]}
        with mock.patch("requests.post", return_value=Resp(daten)), mock.patch.object(helpers.time, "sleep"):
            helpers.sende_weckruf(self.CFG, "t", "x"); self.assertEqual([self.geraet(n)["alarm"]["erg"] for n in (1, 2)], ["ok", "schluessel"]); self.assertEqual(anmeldung.uebersicht()["probleme"], 1)
            self.assertIn("an 1 von 2", anmeldung.probe_alle())

    def test_anmeldung_geschlossen(self):
        anmeldung.setze_offen(False); self.assertIn("keine neuen Handys", self.bot(f"/start i_{KEY}")[0][0]); self.assertEqual(anmeldung.empfaenger("i"), [])
        self.assertEqual(self.lauf()["anmeldung"], {"bot": ""}); anmeldung.setze_offen(True); self.bot(f"/start i_{KEY}"); self.assertEqual(anmeldung.empfaenger("i"), [KEY])

    def test_botname_im_status_ohne_schluessel(self):
        self.bot(f"/start i_{KEY}")
        with mock.patch("requests.get", return_value=Resp({"ok": True, "result": {"username": "TestBot"}})): self.assertEqual(anmeldung.bot_name(self.CFG), "TestBot")
        st = self.lauf(); self.assertEqual(st["anmeldung"], {"bot": "TestBot"}); self.assertNotIn(KEY, json.dumps(st, default=str))


if __name__ == "__main__":
    unittest.main()
