"""v3.0.0: Waldbrand-Ring, Regenfaktor, keine Löschung. Offline, nur Sandbox."""
import json, os, time, unittest
from datetime import datetime, timedelta
from unittest import mock
import requests
from test_review_fixes import Basis, CFG_ENTRY, DATEN, Resp, STORE, helpers, uk
from test_v297 import V297, HEIM
from unwetter_ki import sparten, waechter


class TestV300(Basis):
    def test_waldbrand_ring(self):
        for stufe, pct in ((1, 0), (2, 25), (3, 50), (5, 100)):
            with mock.patch.object(sparten, "waldbrand_stufe", return_value=stufe):
                self.assertEqual(self.lauf()["gefahren_index"]["waldbrand_prozent"], pct)

    def test_regenfaktor_ohne_station_ist_eins(self):
        json.dump({"bias": {m: 1.5 for m in waechter.MODELLE}, "treffer_quote": {}}, open(f"{STORE}/unwetter_ki_mos.json", "w"))
        st = self.lauf(regen=1.0)
        self.assertEqual(set(st["ki_mos"]["bias"].values()), {1.0})
        self.assertEqual(st["forecast_7d"][1]["regen_ki"], 24.0)

    def test_regenfaktor_aus_station(self):
        os.makedirs(DATEN, exist_ok=True)
        json.dump({"gewichte": {m: 33.3 for m in waechter.MODELLE}, "anteil_messung_pct": 34, "regenstunden": 17,
                   "bias": {m: 0.75 for m in waechter.MODELLE}}, open(waechter.GEWICHTE_DATEI, "w"))
        self.assertEqual(self.lauf(regen=1.0)["forecast_7d"][1]["regen_ki"], 18.0)

    def test_alte_daten_bleiben(self):
        alt = (datetime.now() - timedelta(days=900)).strftime("%Y-%m-%dT%H:%M")
        con = sparten._con()
        con.execute("INSERT INTO messung VALUES (?,?,?,?,?)", (alt, 1, 0, 0, 1000)); con.execute("INSERT INTO pegel VALUES (?,?,?)", (alt, "Test", 10)); con.commit()
        waechter.aufraeumen(); sparten.tagesjob()
        self.assertEqual([con.execute(f"SELECT COUNT(*) FROM {t} WHERE zeit = ?", (alt,)).fetchone()[0] for t in ("messung", "pegel")], [1, 1])
        con.close()


class TestMoorboden(V297):
    """Ein Punkt im Moos (0,66 m³/m³) darf Ampel und KI-Risiko nicht hochtreiben; echte Nässe am Ort muss weiter zählen."""
    MOOR = "Fern SO (Eichenried)"

    def welt(self, moor=0.66, **kw):
        basis, (lat, lon) = super().welt(**kw), uk._messpunkte(HEIM, CFG_ENTRY["latitude"], CFG_ENTRY["longitude"])[self.MOOR]
        def get(url, params=None, timeout=None, **k):
            a = basis(url, params=params, timeout=timeout, **k)
            if "open-meteo" in url and ((params or {}).get("latitude"), (params or {}).get("longitude")) == (lat, lon) and "models" not in params:
                for f in ("soil_moisture_0_to_7cm", "soil_moisture_7_to_28cm"): a.json()["hourly"][f] = [moor] * len(a.json()["hourly"]["time"])
            return a
        return get

    def test_moor_zaehlt_wie_heimatpunkt(self):
        st, _ = self.l(boden=0.39)
        self.assertEqual((st["ampel"], st["spitzenwerte_trichter"]["bodensaettigung_prozent"]), ("GRUEN", 80))
        v = st["trichter_vergleich"]
        self.assertEqual([k for k in v if v[k]["moorboden"]], [self.MOOR])
        self.assertLess(st["gefahren_index"]["regen_prozent"], 70)

    def test_moor_bleibt_im_sommer_erkannt(self):
        self.l(boden=0.39); st, _ = self.l(minute=20, boden=0.24, moor=0.44)
        self.assertEqual(st["spitzenwerte_trichter"]["bodensaettigung_prozent"], 30)

    def test_moor_ohne_heimatpunkt_und_im_ersatzbetrieb(self):
        st, _ = self.l(boden=0.39, heim=False); self.assertEqual(st["spitzenwerte_trichter"]["bodensaettigung_prozent"], 80)
        self.l(boden=0.39); st, _ = self.l(minute=20, om=False); self.assertEqual(st["spitzenwerte_trichter"]["bodensaettigung_prozent"], 80)

    def test_echte_naesse_und_regen_zaehlen_weiter(self):
        st, _ = self.l(boden=0.45); self.assertEqual(st["spitzenwerte_trichter"]["bodensaettigung_prozent"], 100)
        st, msg = self.l(minute=20, boden=0.45, regen=15.0); self.assertEqual(st["ampel"], "ROT"); self.assertIn("FLUT", msg.upper())


class TestAlarmregeln(V297):
    """Michael 26.12.: DWD-Sturmböen und DWD-Gewitter bei vollem Boden nur GELB, Wiederholungen bei Dauer-ROT leise."""
    def w(self, ev, hl, **kw):
        return self.l(alerts=[{"event_de": ev, "headline_de": hl}], **kw)

    def leise(self, n):
        return [p["disable_notification"] for p in self.posts[n:] if p and "text" in p]

    def test_dwd_sturmboeen(self):
        for ev, hl, soll in (("STURMBÖEN", "Amtliche WARNUNG vor STURMBÖEN", "GELB"), ("WINDBÖEN", "Amtliche WARNUNG vor WINDBÖEN", "GRUEN"),
                             ("SCHWERE STURMBÖEN", "Amtliche WARNUNG vor SCHWEREN STURMBÖEN", "ROT"), ("", "Amtliche WARNUNG vor SCHWEREN STURMBÖEN", "ROT"),
                             ("ORKANARTIGE BÖEN", "Amtliche UNWETTERWARNUNG vor ORKANARTIGEN BÖEN", "ROT")):
            st, m = self.w(ev, hl)
            self.assertEqual(st["ampel"], soll, hl); self.assertEqual(bool(m), soll == "ROT" and "STURM-" in m, hl)
            if soll != "GRUEN": self.assertIn(hl, st["ki_begruendung"])
            for f in os.listdir(STORE):
                if "alarm" in f: os.remove(f"{STORE}/{f}")

    def test_dwd_gewitter_bei_vollem_boden(self):
        for ev, hl, soll in (("GEWITTER", "Amtliche WARNUNG vor GEWITTER", "GELB"), ("STARKES GEWITTER", "Amtliche WARNUNG vor STARKEM GEWITTER", "GELB"),
                             ("SCHWERES GEWITTER mit HAGEL", "Amtliche UNWETTERWARNUNG vor SCHWEREM GEWITTER", "ROT"),
                             ("STARKES GEWITTER mit STARKREGEN", "Amtliche WARNUNG vor STARKEM GEWITTER", "ROT")):
            self.assertEqual(self.w(ev, hl, boden=0.44)[0]["ampel"], soll, ev)

    def test_eigene_grenzwerte_bleiben_rot(self):
        self.assertEqual(self.w("STURMBÖEN", "Amtliche WARNUNG vor STURMBÖEN", boeen=90.0)[0]["ampel"], "ROT")
        self.assertEqual(self.w("GEWITTER", "Amtliche WARNUNG vor GEWITTER", boden=0.44, regen=13.0)[0]["ampel"], "ROT")

    def test_wiederholung_leise_neues_laut(self):
        _, m = self.l(boeen=100.0); self.assertEqual(self.leise(0), [False, True, True]); self.assertEqual(m.count("Fehlwarnungen sind möglich"), 1)
        n = len(self.posts); self.l(61, boeen=100.0); self.assertEqual(self.leise(n), [], "stündlich war zu viel (Michael 02.01.2027)")
        n = len(self.posts); _, m = self.l(121, boeen=100.0); self.assertEqual(self.leise(n), [True]); self.assertIn("DAUERT AN", m)
        n = len(self.posts); _, m = self.l(131, boeen=100.0, regen=20.0, boden=0.44)   # neue Flutgefahr
        self.assertEqual(self.leise(n), [False, True, True]); self.assertIn("STURZFLUT", m)
        n = len(self.posts); self.l(160, boeen=100.0, regen=30.0, boden=0.44); self.assertEqual(self.leise(n), [False, True, True])   # deutlich mehr Regen

    def manager(self, minute, boeen=100, typ="STURM", ampel="ROT", r3h=0, tg=True):
        """Alarm-Ablauf direkt: [(stumm, erste Zeile)] der Telegram-Nachrichten und Zahl der Weckrufe."""
        tgs, weck, jetzt = [], [], 1.8e9 + minute * 60
        with mock.patch.object(helpers, "sende_telegram", lambda c, t, reply_markup=None, leise=False: (tgs.append((leise, t.split("\n")[0])), tg)[1]), mock.patch.object(helpers.time, "sleep"), \
             mock.patch.object(helpers, "sende_ha_wecker", lambda *a, **k: weck.append(k)), mock.patch.object(helpers, "sende_weckruf", lambda *a, **k: weck.append(k)), mock.patch.object(helpers.time, "time", lambda: jetzt):
            helpers.alarm_manager({"ort": "Sünzhausen"}, ampel, typ, "Grund", "", r3h, boeen)
        return tgs, len(weck)

    def test_sturmnacht_alle_zwei_stunden_eine_nachricht(self):
        """Nacht 01./02.01.2027 nachgespielt: Läufe alle 10 Min von 18:01 bis 07:51, vorher 14 x 3 Nachrichten."""
        boeen = lambda m: 32.8 if m < 90 else 41 if m < 120 else 60.1 if m < 200 else 85.3 if m < 340 else 91 if m < 600 else 65
        alle = {m: self.manager(m, boeen(m)) for m in range(0, 831, 10)}
        laut = {m: w for m, (_, w) in alle.items() if w}; self.assertEqual(laut, {0: 2}, "nur einmal laut")
        still = {m: t for m, (t, _) in alle.items() if t and m}
        self.assertTrue(all(len(t) == 1 and t[0][0] for t in still.values()), still)
        self.assertEqual([m for m, t in still.items() if "WIRD STÄRKER" in t[0][1]], [120, 200])
        self.assertEqual(sorted(still), [120, 200, 330, 460, 590, 720])

    def test_andere_gefahr_wartet_nicht_zwei_stunden(self):
        self.manager(0); t, w = self.manager(61, typ="HAGEL"); self.assertEqual((t[0][0], w), (False, 2))
        t, w = self.manager(71, typ="FLUT", r3h=30); self.assertEqual((t[0][0], w), (False, 2))

    def test_gestoerte_erinnerung_bleibt_leise(self):
        self.manager(0); self.assertEqual(self.manager(121, tg=False)[1], 0)
        t, w = self.manager(131); self.assertEqual(([x[0] for x in t], w), ([True], 0)); self.assertEqual(self.manager(141)[0], [])

    def test_nachgeholter_alarm_ist_laut(self):
        self.l(boeen=100.0, tg=False); n = len(self.posts); self.l(10, boeen=100.0); self.assertEqual(self.leise(n), [False, True, True])

    def test_iphone_wecker_leise(self):
        rufe = []
        async def ruf(dom, svc, payload, blocking): rufe.append(payload)
        import asyncio, threading
        loop = asyncio.new_event_loop(); threading.Thread(target=loop.run_forever, daemon=True).start()
        class H: services = type("S", (), {"async_call": staticmethod(ruf)})
        H.loop = loop
        with mock.patch.object(helpers, "_HASS", H):
            for leise in (False, True): helpers.sende_ha_wecker({"ha_notify_service": "notify.x"}, "t", "x", leise=leise)
        loop.call_soon_threadsafe(loop.stop)
        self.assertEqual(rufe[0]["data"]["push"]["sound"]["critical"], 1)
        self.assertEqual(rufe[1]["data"]["push"], {"sound": "none", "interruption-level": "passive"})


class TestFernring(V297):
    """Der Fernring (15 km) allein löst höchstens GELB aus, Ort und Nahring weiter ROT."""
    def ein_punkt(self, punkt, heim=True, **werte):
        ll = uk._messpunkte(HEIM, CFG_ENTRY["latitude"], CFG_ENTRY["longitude"])[punkt]
        basis = V297.welt(self, heim=heim)
        def get(url, params=None, timeout=None, **k):
            a, p = basis(url, params=params, timeout=timeout, **k), params or {}
            if "open-meteo" in url and "models" not in p and (p.get("latitude"), p.get("longitude")) == ll:
                h = a.json()["hourly"]
                for f, w in werte.items(): h[f] = [w] * len(h["time"])
            return a
        with mock.patch.object(self, "welt", lambda **kw: get): return self.l()

    def test_fern_nur_gelb(self):
        for werte in ({"precipitation": 25.0}, {"wind_gusts_10m": 100.0}, {"cape": 2000.0, "precipitation": 4.0}):
            st, m = self.ein_punkt("Fern NW (Ilmmünster)", **werte)
            self.assertEqual((st["ampel"], m), ("GELB", ""), werte); self.assertIn("weiteren Umkreis", st["ki_begruendung"])

    def test_nahring_und_ort_bleiben_rot(self):
        for punkt in ("Sektor West (Kranzberg)", HEIM):
            st, m = self.ein_punkt(punkt, precipitation=25.0); self.assertEqual(st["ampel"], "ROT", punkt); self.assertIn("25.0mm/h", st["ki_begruendung"])
        self.assertEqual(self.ein_punkt("Sektor Süd (Neufahrn)", wind_gusts_10m=100.0)[0]["ampel"], "ROT")

    def test_nahe_punkte_fehlen(self):
        """Ohne einen einzigen nahen Punkt zählen die fernen, damit kein Alarm verloren geht."""
        nah = [n for n in uk._messpunkte(HEIM, 48, 11) if not n.startswith("Fern")]
        voll = uk._messpunkte(HEIM, CFG_ENTRY["latitude"], CFG_ENTRY["longitude"])
        with mock.patch.object(uk, "_messpunkte", lambda *a: {k: v for k, v in voll.items() if k not in nah}):
            self.assertEqual(self.l(boeen=100.0)[0]["ampel"], "ROT")


class TestWeckruf(V297):
    """Bark/ntfy: neuer Alarm laut, Wiederholung und Entwarnung leise, Testmodus nie ans Dorf, Ausfall stört Telegram nicht."""
    CFG = {**CFG_ENTRY, "ha_notify_service": "", "bark_keys": "K1, K2,", "ntfy_topic": "dorf"}

    def alarm(self, ampel="ROT", typ="STURM", minute=0, cfg=None, kaputt=False):
        rufe = []
        def post(url, json=None, **kw):
            rufe.append((url, json))
            if kaputt and "telegram" not in url: raise requests.ConnectionError("aus")
            return Resp({"ok": True})
        with mock.patch("requests.post", side_effect=post), mock.patch.object(helpers.time, "sleep"), mock.patch.object(helpers.time, "time", lambda t=time.time() + minute * 60: t):
            helpers.alarm_manager(cfg or self.CFG, ampel, typ, "Böen 100", "", 0, 100)
        return [j for u, j in rufe if "day.app" in u], [j for u, j in rufe if "ntfy" in u], [j for u, j in rufe if "telegram" in u]

    def test_neu_laut_dann_leise(self):
        b, n, _ = self.alarm()
        self.assertEqual([(x["device_keys"], x["level"], x["call"]) for x in b], [(["K1", "K2"], "critical", "1")]); self.assertEqual([(x["topic"], x["priority"]) for x in n], [("dorf", 5)])
        self.assertIn("Fehlwarnungen sind möglich", b[0]["body"])
        self.assertEqual(self.alarm(minute=20)[:2], ([], []))
        b, n, _ = self.alarm(minute=121); self.assertEqual((b, n), ([], []))  # Erinnerung nur noch in Telegram
        self.alarm("GRUEN", minute=70); b, n, _ = self.alarm("GRUEN", minute=95); self.assertEqual((b[0]["title"], b[0]["level"], n[0]["priority"]), ("✅ Entwarnung", "passive", 2))

    def test_testmodus_weckt_nur_testgeraet(self):
        b, n, _ = self.alarm(cfg=helpers.test_cfg({**self.CFG, "telegram_test_chat_id": "7"})); self.assertEqual((b[0]["device_keys"], n), (["K1"], []))
        self.assertTrue(b[0]["title"].startswith("TEST"))

    def test_probealarm_ist_als_test_erkennbar(self):
        b, _, _ = self.alarm(typ="TEST"); self.assertIn("TEST-ALARM", b[0]["title"])

    def test_ausfall_stoert_telegram_nicht(self):
        b, n, t = self.alarm(kaputt=True); self.assertEqual((len(b), len(n)), (2, 2)); self.assertGreaterEqual(len(t), 3)

    def test_hoechstens_zehn_geraete_je_anfrage(self):
        b, _, _ = self.alarm(cfg={**self.CFG, "bark_keys": ",".join(f"K{i}" for i in range(23))}); self.assertEqual([len(x["device_keys"]) for x in b], [10, 10, 3])

    def test_ohne_eintrag_kein_aufruf(self):
        self.assertEqual(self.alarm(cfg=CFG_ENTRY)[:2], ([], []))


if __name__ == "__main__":
    unittest.main()
