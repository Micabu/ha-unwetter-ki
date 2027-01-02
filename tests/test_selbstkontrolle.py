"""v3.0.0: Der Wächter prüft jede eigene Entscheidung nach (Anlass: unbegründetes ROT am 27.12.2026) + geschlossene Regel-Lücken. Offline, nur Sandbox."""
import json, os, random, time, unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
import requests
from test_review_fixes import CFG_ENTRY, Resp, STORE, helpers, uk
from test_v297 import V297

HEIM = CFG_ENTRY["ort"]
WARN = lambda ev, hl=None, **kw: {"event_de": ev, "headline_de": hl or f"Amtliche WARNUNG vor {ev}", **kw}
IN = lambda h: (datetime.now(timezone.utc) + timedelta(hours=h)).isoformat()


class Welt(V297):
    """Wie V297, dazu Station, Schneefall/Wettercode, Radar und ein DWD-Ausfall."""
    def welt(self, station=None, stunde=None, dwd_aus=False, **kw):
        basis = super().welt(**kw)
        def get(url, params=None, timeout=None, **k):
            if dwd_aus and "alerts?lat" in url: raise requests.ConnectionError("aus")
            if station is not None and "current_weather" in url:
                w = {"timestamp": IN(-0.2), "source_id": 1, "temperature": 5.0, **station}
                return Resp({"weather": w, "sources": [{"id": 1, "station_name": "Weihenstephan", "distance": station.get("distance", 3000)}]})
            r = basis(url, params=params, timeout=timeout, **k)
            if stunde and "open-meteo" in url and "models" not in (params or {}):
                j = r.json(); n = len(j["hourly"]["time"])
                j["hourly"].update({f: [v] * n for f, v in stunde.items()})
                return Resp(j)
            return r
        return get

    def funde(self, st): return {x["check"]: x for x in st["selbstkontrolle"]}

    def nachrichten(self):
        """Fängt die Nachrichten an Michaels Handy ab."""
        n = []
        p = mock.patch.object(helpers, "_ha_nachricht", lambda cfg, titel, text, data: n.append((titel, text, data["push"]["sound"])))
        p.start(); self.addCleanup(p.stop)
        return n


class TestFallVom27Dezember(Welt):
    STURM = [WARN("STURMBÖEN")]

    def test_alte_regel_faellt_jetzt_auf(self):
        n = self.nachrichten()
        with mock.patch.object(uk, "STURM_ROT", ("STURMBÖEN",)):  # Regel von 2.9.6
            st, tg = self.l(alerts=self.STURM, boeen=29.2)
            self.l(20, alerts=self.STURM, boeen=29.2)
        self.assertEqual(st["ampel"], "ROT"); self.assertIn("ALARM", tg)  # der Alarm wird nie unterdrückt
        f = self.funde(st)["Entscheidung"]
        self.assertIn("ROT nur wegen der DWD-Warnung", f["text"]); self.assertIn("29,2 km/h", f["text"])
        self.assertEqual(st["plausi"]["stufe"], "GELB")
        eigene = [x for x in n if "prüfen" in x[0]]
        self.assertEqual(len(eigene), 1, "nur eine Nachricht, nicht bei jedem Lauf")
        self.assertEqual(eigene[0][2], "none", "kein Ton, sonst bricht der Weckton ab")
        self.assertNotIn("Bitte prüfen", tg, "nicht an die Gruppe")

    def test_neue_regel_ist_gelb_ohne_befund(self):
        st, _ = self.l(alerts=self.STURM, boeen=29.2)
        self.assertEqual((st["ampel"], st["selbstkontrolle"]), ("GELB", []))


class TestSturmnacht(Welt):
    """01./02.01.2027: ROT war durch die amtliche Warnung begründet, die Selbstkontrolle meldete trotzdem mehrmals "bitte prüfen"."""
    def test_amtlicher_schwerer_sturm_ohne_befund(self):
        for ev, hl in (("SCHWERE STURMBÖEN", "Amtliche WARNUNG vor SCHWEREN STURMBÖEN"), ("ORKANARTIGE BÖEN", "Amtliche UNWETTERWARNUNG vor ORKANARTIGEN BÖEN")):
            with self.subTest(ev):
                n = self.nachrichten()
                st, tg = self.l(alerts=[WARN(ev, hl)], boeen=32.8)
                self.assertEqual((st["ampel"], st["selbstkontrolle"]), ("ROT", []))
                self.assertEqual([x["stufe"] for x in st["plausi"]["pruefungen"] if x["check"] == "Entscheidung"], ["GRUEN"])
                self.assertEqual([x for x in n if "prüfen" in x[0]], [])
                if ev.startswith("SCHWERE"): self.assertIn("ALARM", tg)  # Alarm unverändert


class TestSelbstkontrolle(Welt):
    def test_ruhige_lage_und_echte_alarme_ohne_befund(self):
        for kw in ({}, {"boeen": 95.0}, {"regen": 12.0, "boden": 0.44}, {"temp": 0.0, "regen": 2.0}, {"boeen": 65.0}):
            with self.subTest(kw):
                st, _ = self.l(**kw)
                self.assertEqual(st["selbstkontrolle"], [])
                self.assertIn("Entscheidung", [x["check"] for x in st["plausi"]["pruefungen"]])

    def test_zufallslagen_stimmen_mit_der_ampel_ueberein(self):
        z = random.Random(27)
        evs = ["STURMBÖEN", "ORKANBÖEN", "STARKREGEN", "GLATTEIS", "SCHNEEFALL", "SCHWERES GEWITTER", "WINDBÖEN", "FROST"]
        for i in range(120):
            kw = dict(regen=z.choice([0, 0, .5, 3, 7, 25]), boeen=z.choice([10, 50, 60, 84, 86, 130]), temp=z.choice([-5, -1, 0, .4, 3, 20, 36]), boden=z.choice([.12, .3, .44]),
                      alerts=[WARN(e) for e in z.sample(evs, z.choice([0, 0, 1, 2]))], stunde={"cape": z.choice([0, 1600]), "snowfall": z.choice([0, 3]), "weather_code": z.choice([0, 66])})
            with self.subTest(kw):
                st, _ = self.l(**kw)
                f = [x["text"] for x in st["selbstkontrolle"] if x["check"] == "Entscheidung" and "nur wegen der DWD" not in x["text"]]
                self.assertEqual(f, [])

    def pruefe(self, ampel, orte=None, dwd=(), verlauf=(), gruende=("x",), **s):
        w = {"regen_1h_mm": 0, "regen_3h_mm": 0, "regen_24h_mm": 0, "boeen_kmh": 20, "regen_risiko_prozent": 5, "bodensaettigung_prozent": 60}
        return uk.waechter.pruefe_entscheidung(ampel, orte or {HEIM: w}, {}, 0, (0, 0), 0, list(dwd), {**self.settings(), **s}, 1.0, False, "GRUEN", list(gruende), list(verlauf))

    def test_lange_rot_nur_ohne_sturmwarnung_melden(self):
        rot = [(datetime.now() - timedelta(minutes=10 * i), "ROT") for i in range(75, 0, -1)]
        warn = [{"event": "SCHWERE STURMBÖEN", "headline": "Amtliche WARNUNG vor SCHWEREN STURMBÖEN", "spaeter": False, "vorab": False}]
        lage = {HEIM: {"boeen_kmh": 60}}
        self.assertEqual(self.pruefe("ROT", lage, verlauf=rot, dwd=warn), [])
        checks = {x["check"]: x["stufe"] for x in self.pruefe("ROT", lage, verlauf=rot, dwd=[])}
        self.assertEqual(checks, {"Entscheidung": "ROT", "Dauer": "GELB"}, "Warnung vorbei, Ampel noch ROT: sofort melden")
        w = {"regen_1h_mm": 0, "boeen_kmh": 20}
        f = uk.waechter.pruefe_entscheidung("ROT", {HEIM: w}, {}, 0, (0, 0), 0, [{**warn[0], "event": "GLATTEIS", "headline": "Amtliche WARNUNG vor GLATTEIS"}], self.settings(), 1.0, False, "GRUEN", [], [], dwd_grund="DWD: Glatteis ab 5 Uhr.")
        self.assertIn("DWD: Glatteis ab 5 Uhr. Nächste 3 Stunden", f[0]["text"], "andere Warnungen werden weiter nachgefragt")
        for zusatz in ({"spaeter": True}, {"vorab": True}):
            self.assertTrue(self.pruefe("ROT", lage, verlauf=rot, dwd=[{**warn[0], **zusatz}]), zusatz)

    def test_findet_jede_art_von_widerspruch(self):
        hoch = {HEIM: {"boeen_kmh": 100}}
        self.assertIn("ohne erkennbaren Grund", self.pruefe("ROT")[0]["text"])
        self.assertEqual(self.pruefe("GELB", hoch)[0]["stufe"], "ROT")
        self.assertIn("Alarm fehlt", self.pruefe("GRUEN", hoch)[0]["text"])
        self.assertIn("GRÜN, obwohl", self.pruefe("GRUEN")[0]["text"])
        self.assertIn("GELB ohne", self.pruefe("GELB", gruende=())[0]["text"])
        self.assertEqual(self.pruefe("GRUEN", {HEIM: {"boeen_kmh": float("nan")}})[0]["check"], "Rechenwerte")
        self.assertEqual(self.pruefe("GELB", sturm_hinweis=90.0)[0]["check"], "Schwellen")
        self.assertEqual(self.pruefe("GRUEN", gruende=()), [])

    def test_fehlender_alarm_kommt_mit_ton(self):
        n = self.nachrichten()
        helpers.melde_selbstkontrolle(CFG_ENTRY, "GELB", self.pruefe("GELB", {HEIM: {"boeen_kmh": 100}}))
        self.assertEqual(n[0][2], "default")

    def test_flattern_und_dauer_rot(self):
        j = datetime.now()
        v = [(j - timedelta(minutes=10 * i), "GELB" if i % 2 else "GRUEN") for i in range(8, 0, -1)]
        self.assertIn("Wechsel", [x["check"] for x in self.pruefe("GRUEN", verlauf=v, gruende=())])
        rot = [(j - timedelta(minutes=10 * i), "ROT") for i in range(75, 0, -1)]
        self.assertIn("Dauer", [x["check"] for x in self.pruefe("ROT", {HEIM: {"boeen_kmh": 100}}, verlauf=rot)])
        self.assertEqual(self.pruefe("ROT", {HEIM: {"boeen_kmh": 100}}, verlauf=rot[-30:]), [])

    def test_amtliches_unwetter_ohne_rot_wird_gemeldet(self):
        st, _ = self.l(alerts=[WARN("GEWITTER", "Amtliche UNWETTERWARNUNG vor GEWITTER", severity="severe")])
        self.assertEqual(st["ampel"], "GELB"); self.assertIn("Amtliches Unwetter", self.funde(st))

    def test_stoerung_der_kontrolle_haelt_alarm_nicht_auf(self):
        with mock.patch.object(uk.waechter, "pruefe_entscheidung", side_effect=ValueError("kaputt")):
            st, tg = self.l(boeen=100.0)
        self.assertEqual(st["ampel"], "ROT"); self.assertIn("STURM", tg); self.assertIn("Selbstkontrolle", self.funde(st))


class TestDwdAbruf(Welt):
    ORKAN = [WARN("ORKANBÖEN", expires=None)]

    def test_ausfall_entwarnt_nicht(self):
        st, _ = self.l(alerts=self.ORKAN); self.assertEqual(st["ampel"], "ROT")
        for m in (10, 20, 30, 40, 50):
            st, tg = self.l(m, dwd_aus=True)
            self.assertEqual(st["ampel"], "ROT"); self.assertNotIn("ENTWARNUNG", tg)
        self.assertIn("DWD-Warnungen", [x["check"] for x in st["plausi"]["pruefungen"] if x["stufe"] == "GELB"])

    def test_zwischenspeicher_endet_mit_der_warnung(self):
        json.dump({"ts": time.time(), "alerts": [WARN("ORKANBÖEN", expires=IN(-0.1))]}, open(uk.DWD_CACHE, "w"))
        st, _ = self.l(dwd_aus=True); self.assertEqual(st["ampel"], "GRUEN")
        json.dump({"ts": time.time() - 7 * 3600, "alerts": self.ORKAN}, open(uk.DWD_CACHE, "w"))
        st, _ = self.l(dwd_aus=True); self.assertEqual(st["ampel"], "GRUEN"); self.assertEqual(st["plausi"]["stufe"], "GELB")

    def test_uebung_aufhebung_und_leere_felder(self):
        st, _ = self.l(alerts=[WARN("ORKANBÖEN", status="test"), WARN("ORKANBÖEN", response_type="allclear"), {"event_de": None, "headline_de": None}])
        self.assertEqual(st["ampel"], "GRUEN")
        st, _ = self.l(alerts=[{"event_de": None, "headline_de": "Amtliche UNWETTERWARNUNG vor ORKANBÖEN"}])
        self.assertEqual(st["ampel"], "ROT", "eine Warnung ohne Kurzname darf die übrigen nicht verwerfen")

    def test_erst_kurz_vor_beginn_rot(self):
        st, tg = self.l(alerts=[WARN("ORKANBÖEN", onset=IN(10), expires=IN(20), severity="extreme")])
        self.assertEqual((st["ampel"], st["titel"], st["gefahren_orange"], st["selbstkontrolle"]), ("ORANGE", "VORWARNUNG", ["STURM"], [])); self.assertIn("(ab ", st["ki_begruendung"])
        self.assertIn("VORWARNUNG", tg); self.assertNotIn("ALARM", tg)
        st, _ = self.l(alerts=[WARN("ORKANBÖEN", "VORABINFORMATION UNWETTER vor ORKANBÖEN", onset=IN(1), expires=IN(20))]); self.assertEqual(st["ampel"], "GELB")
        st, _ = self.l(alerts=[WARN("ORKANBÖEN", onset=IN(2), expires=IN(20))]); self.assertEqual(st["ampel"], "ROT")

    SPAET = lambda self, ev, **kw: [WARN(ev, onset=IN(10), expires=IN(20), **kw)]

    def test_vorwarnung_einmal_dann_alarm(self):
        """Silvester 2026: SCHWERE STURMBÖEN 26 h vorher gewarnt, 2.9.6 ging sofort auf ROT."""
        w = self.SPAET("SCHWERE STURMBÖEN")
        with mock.patch.object(helpers, "sende_weckruf") as laut, mock.patch.object(helpers, "sende_ha_wecker") as ha:
            st, tg = self.l(alerts=w); self.assertEqual(st["ampel"], "ORANGE"); self.assertEqual(tg.count("VORWARNUNG"), 1)
            for m in (10, 20, 170, 310): self.assertEqual(self.l(m, alerts=w)[1], "", "keine Wiederholung")
            laut.assert_not_called(); ha.assert_not_called()
            st, tg = self.l(320, alerts=[WARN("SCHWERE STURMBÖEN", onset=IN(2), expires=IN(20))])
            self.assertEqual((st["ampel"], st["gefahren_orange"]), ("ROT", [])); self.assertIn("STURM- & ORKAN-ALARM", tg); laut.assert_called_once()

    def test_vorwarnung_nur_bei_spaeterem_rot(self):
        for ev, soll in (("STURMBÖEN", "GELB"), ("GEWITTER", "GELB"), ("STARKREGEN", "GELB"), ("EISREGEN", "ORANGE"), ("SCHWERES GEWITTER mit HAGEL", "ORANGE")):
            self.assertEqual(self.l(alerts=self.SPAET(ev))[0]["ampel"], soll, ev)

    def test_vorwarnung_bei_wechsel_und_akuter_gefahr(self):
        w = self.SPAET("ORKANBÖEN"); self.l(alerts=w); self.l(10)
        self.assertNotIn("VORWARNUNG", self.l(20, alerts=w)[1], "kurz verschwundene Warnung nicht neu melden")
        self.assertIn("VORWARNUNG", self.l(30, alerts=w + self.SPAET("GLATTEIS"))[1], "neue Gefahr melden")
        self.assertEqual(self.l(40, alerts=w, boeen=100.0)[0]["ampel"], "ROT")


class TestMessungUndNiederschlagsart(Welt):
    def test_gemessener_sturm_zaehlt(self):
        st, tg = self.l(station={"wind_gust_speed_10": 95.0})
        self.assertEqual((st["ampel"], st["selbstkontrolle"]), ("ROT", [])); self.assertIn("misst Böen bis 95.0", st["ki_begruendung"]); self.assertIn("STURM", tg)

    def test_alte_ferne_oder_unmoegliche_messung_zaehlt_nicht(self):
        for stat in ({"wind_gust_speed_10": 95.0, "timestamp": IN(-2)}, {"wind_gust_speed_10": 95.0, "distance": 15000}, {"wind_gust_speed_10": 655.0}):
            with self.subTest(stat):
                self.assertEqual(self.l(station=stat)[0]["ampel"], "GRUEN")

    def test_schneefall_ist_kein_eisregen(self):
        st, tg = self.l(temp=-0.5, regen=2.0, stunde={"snowfall": 1.4, "weather_code": 73})
        self.assertEqual((st["ampel"], tg), ("GELB", "")); self.assertEqual(st["gefahren_check"]["glatteis"]["stufe"], "GELB")

    def test_eisregen_und_regen_um_null_bleiben_rot(self):
        for extra in ({"snowfall": 0.0, "weather_code": 63}, {"snowfall": 1.4, "weather_code": 66}, None):
            with self.subTest(extra):
                self.assertEqual(self.l(temp=-0.5, regen=2.0, stunde=extra)[0]["ampel"], "ROT")

    def test_glatteis_verdeckt_flut_nicht(self):
        st, _ = self.l(temp=0.0, regen=14.0, boden=0.44)
        self.assertIn("flut", st["ki_begruendung"].lower()); self.assertIn("Glatteis", st["ki_begruendung"])

    def test_eisregen_warnung_ohne_wetterdaten(self):
        st, _ = self.l(om=False, bs=False, alerts=[WARN("GLATTEIS")])
        self.assertEqual(st["ampel"], "ROT"); self.assertIn("GLATTEIS", st["ki_begruendung"])


class TestVorwarnung(Welt):
    REGEN = [WARN("HEFTIGER STARKREGEN", "Amtliche UNWETTERWARNUNG vor HEFTIGEM STARKREGEN", severity="severe")]

    def test_einmal_leise_dann_laut_bei_eigenen_werten(self):
        n = len(self.posts)
        st, tg = self.l(alerts=self.REGEN)
        self.assertEqual((st["ampel"], st["selbstkontrolle"]), ("GELB", [])); self.assertIn("VORWARNUNG", tg)
        self.assertTrue([p for p in self.posts[n:] if "VORWARNUNG" in p.get("text", "")][0]["disable_notification"])
        for m in range(10, 300, 40): self.assertEqual(self.l(m, alerts=self.REGEN)[1], "")
        st, tg = self.l(310, alerts=self.REGEN, regen=25.0)
        self.assertEqual(st["ampel"], "ROT"); self.assertIn("HANGABFLUSS-ALARM", tg); self.assertNotIn("VORWARNUNG", tg)
        self.assertNotIn("VORWARNUNG", " ".join(self.l(m, alerts=self.REGEN)[1] for m in range(320, 380, 10)))
        for m in (520, 550): self.l(m)  # Entwarnung (ohne Radar erst nach 2 h)
        self.assertIn("VORWARNUNG", self.l(900, alerts=self.REGEN)[1], "am nächsten Tag wieder")

    def test_nicht_bei_einfacher_oder_spaeterer_warnung(self):
        for a in (WARN("STARKREGEN", severity="moderate"), {**self.REGEN[0], "onset": IN(8), "expires": IN(12)}):
            with self.subTest(a): self.assertEqual(self.l(alerts=[a])[1], "")

    def test_voller_boden_bleibt_rot(self):
        st, tg = self.l(alerts=self.REGEN, boden=0.44)
        self.assertEqual(st["ampel"], "ROT"); self.assertNotIn("VORWARNUNG", tg)

    def test_telegram_gestoert_wird_nachgeholt(self):
        self.l(alerts=self.REGEN, tg=False)
        self.assertIn("VORWARNUNG", self.l(10, alerts=self.REGEN)[1])


class TestRadarAusfall(Welt):
    def am(self, ampel, minute, radar_ok, typ="FLUT"):
        n = len(self.posts)
        with mock.patch.object(time, "time", lambda t=self.t0 + minute * 60: t):
            helpers.alarm_manager({**CFG_ENTRY, "ha_notify_service": ""}, ampel, typ, "x", "y", 30, 20, radar_ok=radar_ok)
        return " ".join(p.get("text", "") for p in self.posts[n:] if p)

    def test_flut_ohne_radar_erst_spaeter_entwarnt(self):
        self.t0 = time.time()
        self.am("ROT", 0, True)
        texte = [self.am("GELB", m, False) for m in range(10, 111, 10)]
        self.assertNotIn("ENTWARNUNG", " ".join(texte)); self.assertIn("WETTERDATEN FEHLEN", texte[0])
        self.assertIn("ENTWARNUNG", " ".join(self.am("GELB", m, False) for m in range(130, 180, 10)))

    def test_sturm_braucht_kein_radar(self):
        self.t0 = time.time()
        self.am("ROT", 0, True, "STURM")
        self.assertIn("ENTWARNUNG", " ".join(self.am("GRUEN", m, False, "STURM") for m in range(10, 60, 10)))


if __name__ == "__main__":
    unittest.main()
