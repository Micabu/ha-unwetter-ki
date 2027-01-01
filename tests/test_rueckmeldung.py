"""v3.0.0: Treffer/Fehlalarm-Knöpfe sind Stimmen und ändern das Lernen nicht sofort. Offline, nur Sandbox."""
import json, os
from unittest import mock
from test_review_fixes import Basis, DATEN, Resp, STORE, helpers
from unwetter_ki import rueckmeldung, trainer

ZEIT, GRUPPE = "2026-12-28 10:00", -100123


class TestRueckmeldung(Basis):
    CFG = {"telegram_token": "T", "telegram_chat_id": str(GRUPPE), "ort": "Test"}

    def druck(self, *drucke, chat=GRUPPE):
        """drucke: (Person, Knopfdaten). Gibt die gesendeten Anfragen zurück."""
        upd = [{"update_id": 50 + i, "callback_query": {"id": "1", "data": d, "from": {"id": p}, "message": {"chat": {"id": chat}, "message_id": 3}}}
               for i, (p, d) in enumerate(drucke)]
        rufe = []
        with mock.patch("requests.post", side_effect=lambda url, json=None, **k: rufe.append((url, json)) or Resp({"ok": True})), \
             mock.patch("requests.get", return_value=Resp({"ok": True, "result": upd})), mock.patch.object(trainer, "run_pipeline_in_background") as tr:
            helpers._poll_telegram(self.CFG)
        tr.assert_not_called()
        return rufe

    def alarm(self): return rueckmeldung._lade()[ZEIT]

    def test_eine_stimme_pro_person_und_kein_sofort_lernen(self):
        vorher = trainer.lade_ereignisse()
        rueckmeldung.merke_alarm(ZEIT, "STURM", 0, 90)
        rufe = self.druck((1, f"ki_fehlalarm_{ZEIT}"), (1, f"ki_treffer_{ZEIT}"), (1, f"ki_treffer_{ZEIT}"), (2, f"ki_fehlalarm_{ZEIT}"))
        self.assertEqual(rueckmeldung.zaehle(self.alarm()), (1, 1))
        self.assertEqual(trainer.lade_ereignisse(), vorher)
        knoepfe = [j for u, j in rufe if "editMessageReplyMarkup" in u]
        self.assertEqual(len(knoepfe), 3)                                    # der doppelte Druck ändert nichts
        self.assertEqual([k["text"] for k in knoepfe[-1]["reply_markup"]["inline_keyboard"][0]], ["✅ Treffer (1)", "❌ Fehlalarm (1)"])

    def test_mehrheit(self):
        for t, f, soll in ((10, 3, "treffer"), (3, 10, "fehlalarm"), (2, 0, "offen"), (5, 4, "offen"), (2, 1, "treffer")):
            self.assertEqual(rueckmeldung.mehrheit({"stimmen": {**{f"t{i}": "treffer" for i in range(t)}, **{f"f{i}": "fehlalarm" for i in range(f)}}}), soll)

    def test_ungueltig_blockiert_den_bot_nicht(self):
        rueckmeldung.merke_alarm(ZEIT, "FLUT", 30, 0)
        self.druck((1, "ki_treffer_quatsch"), (1, "ki_treffer_2020-01-01 00:00"))
        self.druck((1, f"ki_treffer_{ZEIT}"), chat=999)                      # fremder Chat
        self.assertEqual(rueckmeldung.zaehle(self.alarm()), (0, 0))
        self.assertEqual(json.load(open(f"{STORE}/unwetter_ki_tg_offset.json"))["offset"], 52)

    def test_absturz_merkt_sich_die_stelle(self):
        with mock.patch.object(rueckmeldung, "stimme", side_effect=ValueError): self.druck((1, f"ki_treffer_{ZEIT}"))
        self.assertEqual(json.load(open(f"{STORE}/unwetter_ki_tg_offset.json"))["offset"], 51)

    def test_beschaedigte_datei(self):
        os.makedirs(DATEN, exist_ok=True); open(rueckmeldung.DATEI, "w").write("{kaputt")
        rueckmeldung.merke_alarm(ZEIT, "FLUT", 30, 0); self.druck((1, f"ki_treffer_{ZEIT}"))
        self.assertEqual(open(rueckmeldung.DATEI).read(), "{kaputt")

    def test_echter_alarm_wird_vermerkt_test_nicht(self):
        with mock.patch("requests.post", return_value=Resp({"ok": True})), mock.patch.object(helpers.time, "sleep"), mock.patch.object(helpers.threading, "Timer"):
            helpers.alarm_manager({**self.CFG, "_testmodus": True}, "ROT", "STURM", "Böen", "", 0, 100)
            self.assertFalse(os.path.exists(rueckmeldung.DATEI))
            os.path.exists(f := f"{STORE}/unwetter_ki_alarm_state.json") and os.remove(f)
            helpers.alarm_manager(self.CFG, "ROT", "STURM", "Böen", "", 0, 100)
        self.assertEqual([a["typ"] for a in rueckmeldung._lade().values()], ["STURM"])
