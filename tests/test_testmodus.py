"""v2.9.1 Testmodus + Test-Chat (Testplan T14/E15). Nur Sandbox, wie test_review_fixes.py:
    UNWETTER_TEST_SANDBOX=1 python3 -m unittest tests/test_testmodus.py -v
"""
import json, os

from tests.test_review_fixes import Basis, uk, CFG_ENTRY, STORE  # noqa: F401
from unwetter_ki import helpers

TEST_CHAT = "999"


class TestTestmodus(Basis):
    def lauf_tm(self, **extra):
        alt = dict(CFG_ENTRY)
        CFG_ENTRY["telegram_test_chat_id"] = extra.pop("chat", TEST_CHAT)
        try:
            return self.lauf(self.settings(**extra))
        finally:
            CFG_ENTRY.clear(); CFG_ENTRY.update(alt)

    def chats(self):
        return [p.get("chat_id") for p in self.posts if p and "chat_id" in p]

    def test_test_cfg_ohne_chat_sendet_nichts(self):
        helpers.sende_telegram(helpers.test_cfg({**CFG_ENTRY, "telegram_test_chat_id": ""}), "x")
        self.assertEqual(self.chats(), [])

    def test_knopf_ohne_test_chat_bleibt_beim_alten_ziel(self):
        self.assertIs(helpers.test_cfg(CFG_ENTRY, pflicht=False), CFG_ENTRY)

    def test_kuenstlicher_starkregen_nur_an_test_chat(self):
        st = self.lauf_tm(testmodus=True, test_lage="Starkregen (30 mm/h)")
        self.assertEqual(st["ampel"], "ROT")
        self.assertTrue(st["testmodus"])
        self.assertTrue(st["titel"].startswith("TESTBETRIEB"))
        self.assertTrue(self.chats())
        self.assertEqual(set(self.chats()), {TEST_CHAT})
        self.assertTrue(all(p["text"].startswith(helpers.TEST_PREFIX) for p in self.posts if p and "text" in p))
        self.assertTrue(os.path.exists(os.path.join(STORE, "unwetter_ki_alarm_test.json")))
        self.assertFalse(os.path.exists(os.path.join(STORE, "unwetter_ki_alarm.json")))
        self.assertFalse(os.path.exists(os.path.join(STORE, "unwetter_ki_meldungen.json")))

    def test_nach_dem_test_keine_entwarnung_an_gruppe(self):
        self.lauf_tm(testmodus=True, test_lage="Starkregen (30 mm/h)")
        self.posts.clear()
        st = self.lauf_tm(testmodus=False)
        self.assertNotEqual(st["ampel"], "ROT")
        self.assertEqual(self.chats(), [])

    def test_lage_wirkt_nur_im_testmodus(self):
        st = self.lauf_tm(testmodus=False, test_lage="Starkregen (30 mm/h)")
        self.assertNotEqual(st["ampel"], "ROT")
        self.assertFalse(st["testmodus"])

    def test_kuenstlicher_sturm(self):
        st = self.lauf_tm(testmodus=True, test_lage="Sturm (100 km/h)")
        self.assertEqual(st["ampel"], "ROT")
        self.assertEqual(set(self.chats()), {TEST_CHAT})

    def test_testmodus_ohne_test_chat_sendet_nichts(self):
        st = self.lauf_tm(testmodus=True, test_lage="Starkregen (30 mm/h)", chat="")
        self.assertEqual(st["ampel"], "ROT")
        self.assertEqual(self.chats(), [])
