"""v2.9.7: Alarm-Sicherheit (Entwarnung, Eskalation, Zustellung), Ersatzbetrieb Bright Sky, DWD-Einordnung. Offline, nur Sandbox."""
import json, os, time, unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
import pandas as pd
import requests
from test_review_fixes import Basis, CFG_ENTRY, Resp, STORE, helpers, make_get, open_meteo, uk

HEIM = CFG_ENTRY["ort"]


def bs_echt(regen=0.0, boeen=20.0, temp=12.0, tz="UTC", tage=14):
    """Antwort wie die echte Bright-Sky-API: Feld wind_gust_speed, ohne tz-Parameter UTC-Zeiten; Regen nur in den nächsten 3 h."""
    z = timezone.utc if tz == "UTC" else datetime.now().astimezone().tzinfo
    jetzt = datetime.now().astimezone().replace(minute=0, second=0, microsecond=0)
    out = []
    for i in range(-tage * 24, 5 * 24):
        ts = (jetzt + timedelta(hours=i)).astimezone(z)
        out.append({"timestamp": ts.isoformat(), "temperature": temp, "dew_point": 5.0, "precipitation": regen if 0 <= i < 3 else 0.0,
                    "wind_speed": 12.0, "wind_direction": 250, "wind_gust_speed": boeen, "relative_humidity": 75, "pressure_msl": 1010.0, "sunshine": 0})
    return {"weather": out}


class V297(Basis):
    def welt(self, om=True, bs=True, heim=True, alerts=(), regen=0.0, boden=0.30, temp=15.0, boeen=20.0, trocken=False):
        basis = make_get()
        def get(url, params=None, timeout=None, **kw):
            p = params or {}
            heim_ruf = p.get("latitude") == CFG_ENTRY["latitude"] or f"lat={CFG_ENTRY['latitude']}&" in url
            if "open-meteo" in url:
                if not om or (heim_ruf and not heim): raise requests.ConnectionError("aus")
                if "models" in p: return Resp({"hourly": {}})
                j = open_meteo(regen=regen, boden=boden, temp=temp)
                n = 24 * (p.get("past_days", 2) + 7)
                start = pd.Timestamp.now().floor("h") - pd.Timedelta(days=p.get("past_days", 2))
                j["hourly"] = {k: [v[-1]] * n for k, v in j["hourly"].items() if k != "time"} | {"time": [(start + pd.Timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(n)]}
                j["hourly"]["wind_gusts_10m"] = [boeen] * n
                return Resp(j)
            if "brightsky" in url and "/weather" in url:
                if not bs or (heim_ruf and not heim): raise requests.ConnectionError("aus")
                return Resp(bs_echt(regen, boeen, temp, "Berlin" if "tz=" in url else "UTC"))
            if "alerts?lat" in url: return Resp({"alerts": list(alerts)})
            return basis(url, params=params, timeout=timeout, **kw)
        return get

    def l(self, minute=0, tg=True, **kw):
        n = len(self.posts)
        ctx = [mock.patch("requests.get", side_effect=self.welt(**kw)), mock.patch.object(time, "time", lambda t=time.time() + minute * 60: t)]
        if not tg: ctx.append(mock.patch("requests.post", side_effect=requests.ConnectionError("aus")))
        for c in ctx: c.start()
        try: st = uk._berechne_ki_daten({**CFG_ENTRY, "ha_notify_service": ""}, self.settings())
        finally:
            for c in reversed(ctx): c.stop()
        return st, " ".join(p.get("text", "") for p in self.posts[n:] if p)


class TestErsatzbetrieb(V297):
    def test_sturm_wird_auch_im_ersatzbetrieb_erkannt(self):
        st, msg = self.l(om=False, boeen=100.0)
        self.assertEqual(st["ampel"], "ROT"); self.assertIn("STURM", msg)

    def test_regen_zur_richtigen_stunde(self):
        st, _ = self.l(om=False, regen=7.0)
        self.assertEqual(st["trichter_vergleich"][HEIM]["regen_3h_mm"], 21.0)

    def test_boden_bleibt_bekannt(self):
        self.l(boden=0.44)
        st, _ = self.l(10, om=False)
        self.assertEqual(st["spitzenwerte_trichter"]["bodensaettigung_prozent"], 97)
        self.assertIn("Ersatzbetrieb", [x["check"] for x in st["plausi"]["pruefungen"]])
        self.assertEqual(st["trichter_vergleich"][HEIM]["quelle"], "Bright Sky (Ersatz)")

    def test_heimatpunkt_fehlt_kein_glatteis_im_sommer(self):
        st, msg = self.l(heim=False, regen=2.0, temp=22.0)
        self.assertNotIn("Glatteis", st["ki_begruendung"]); self.assertNotEqual(st["ampel"], "ROT"); self.assertEqual(msg, "")


class TestAlarmablauf(V297):
    def test_keine_entwarnung_bei_datenausfall(self):
        self.l(boeen=100.0)
        _, m = self.l(10, om=False, bs=False)
        self.assertNotIn("ENTWARNUNG", m); self.assertIn("WETTERDATEN FEHLEN", m)
        _, m = self.l(20, om=False, bs=False); self.assertEqual(m, "")
        _, m = self.l(30, boeen=100.0); self.assertEqual(m, "")

    def test_entwarnung_erst_nach_drei_ruhigen_laeufen(self):
        self.l(boeen=100.0)
        self.assertEqual([("ENTWARNUNG" in self.l(m)[1]) for m in (10, 20, 30, 40)], [False, False, True, False])

    def test_flackern_ohne_nachrichtenflut(self):
        self.l(boeen=86.0)
        self.assertEqual("".join(self.l(m, boeen=b)[1] for m, b in ((10, 80), (20, 86), (30, 80), (40, 86))), "")

    def test_flut_nach_sturm_sofort(self):
        self.l(boeen=100.0)
        _, m = self.l(10, boeen=100.0, regen=25.0)
        self.assertIn("STURZFLUT", m)
        _, m = self.l(20, boeen=100.0, regen=25.0); self.assertEqual(m, "")

    def test_nicht_zugestellter_alarm_wird_nachgeholt(self):
        self.l(boeen=100.0, tg=False)
        _, m = self.l(10, boeen=100.0); self.assertIn("STURM", m)
        _, m = self.l(20, boeen=100.0); self.assertEqual(m, "")

    def test_erinnerung_alle_zwei_stunden(self):
        self.l(boeen=100.0)
        self.assertEqual(self.l(50, boeen=100.0)[1], ""); self.assertEqual(self.l(110, boeen=100.0)[1], ""); self.assertIn("STURM", self.l(121, boeen=100.0)[1])

    def test_token_nicht_im_log(self):
        with self.assertLogs("unwetter_ki.helpers", "ERROR") as log, mock.patch("requests.post", side_effect=Exception("url /botGEHEIM/send")):
            self.assertIs(helpers.sende_telegram({"telegram_token": "GEHEIM", "telegram_chat_id": "1"}, "x"), False)
        self.assertNotIn("GEHEIM", " ".join(log.output))


class TestDwdEinordnung(V297):
    def w(self, ev, hl, **kw):
        return self.l(alerts=[{"event_de": ev, "headline_de": hl}], **kw)

    def test_schnee_unwetterwarnung_nur_gelb(self):
        st, m = self.w("STARKER SCHNEEFALL", "Amtliche UNWETTERWARNUNG vor STARKEM SCHNEEFALL", boden=0.44, temp=-3.0)
        self.assertEqual((st["ampel"], m), ("GELB", ""))

    def test_orkan_ist_sturm_nicht_flut(self):
        st, m = self.w("ORKANBÖEN", "Amtliche UNWETTERWARNUNG vor ORKANBÖEN", boden=0.44)
        self.assertEqual(st["ampel"], "ROT"); self.assertIn("STURM", m); self.assertNotIn("STURZFLUT", m)
        self.assertIn("ORKANBÖEN", st["ki_begruendung"])

    def test_starkregen_bei_vollem_boden_bleibt_rot(self):
        st, m = self.w("STARKREGEN", "Amtliche WARNUNG vor STARKREGEN", boden=0.44)
        self.assertEqual(st["ampel"], "ROT"); self.assertIn("STURZFLUT", m); self.assertNotIn("0.0mm/h", st["ki_begruendung"])


class TestTrockenheit(V297):
    def test_verkrusteter_boden_senkt_die_schwelle(self):
        st, _ = self.l(boden=0.17, temp=25.0)
        self.assertGreaterEqual(st["agrar"]["trocken_tage"], 13)
        rad = ({HEIM: 13.0}, True, {})
        with mock.patch.object(uk.waechter, "radar_brightsky", return_value=rad):
            st, _ = self.l(10, boden=0.17, temp=25.0)
        self.assertEqual(st["ampel"], "ROT"); self.assertIn("Ausgetrockneter Boden", st["ki_begruendung"])


if __name__ == "__main__":
    unittest.main()
