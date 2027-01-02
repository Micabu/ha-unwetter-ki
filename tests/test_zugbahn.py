"""Zugbahn aus dem Radar: echte Gewitter 2024 (DWD RADKLIM YW), Abruf, Ampel und Meldungen. Offline, nur Sandbox."""
import base64, json, os, sqlite3, unittest, zlib
from datetime import datetime, timedelta, timezone
from unittest import mock
import numpy as np
import requests
from test_review_fixes import CFG_ENTRY, DATEN, Basis, Resp, STORE, helpers, uk
from test_v297 import V297
from unwetter_ki import waechter, zugbahn as zb

LAGEN = np.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "zugbahn_2024.npz"))
LEER = np.zeros((91, 91))


def fleck(x, y, mm_h=90.0, r=3, n=45):
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1]
    return np.where(np.hypot(xx - x, yy - y) <= r, mm_h, 0.0)


def zug(x, y, vx, vy, **kw):
    return [fleck(x - k * vx, y - k * vy, **kw) for k in (3, 2, 1, 0)]


def spiele(name, dwd=None):
    """Echte Bilderfolge durchspielen: [(Zeit, Ergebnis)], Zustand."""
    b = {datetime.fromtimestamp(int(t) * 60, timezone.utc): f / 10 for t, f in zip(LAGEN[name + "_t"], LAGEN[name])}
    zu, out, t = {}, [], min(b)
    while t <= max(b) + timedelta(minutes=30):
        out.append((t, zb.schritt(zu, t, [b.get(t - timedelta(minutes=5 * k), LEER) for k in (3, 2, 1, 0)], dwd)))
        t += timedelta(minutes=5)
    return out, zu


class TestRechnung(unittest.TestCase):
    def test_bewegung(self):
        for vx, vy in ((3, 0), (-2, 4), (0, -5), (0, 0)):
            (b,), g = zb.bewegungen(zug(10, 10, vx, vy), zb.zellen(fleck(10, 10)))
            for w in (b, g): self.assertLess(np.hypot(w[0] - vx, w[1] - vy), 0.35)

    def test_ankunft_und_abstand(self):
        (z,), _ = zb.verfolge(zug(-30, 0, 3, 0))                     # 36 km/h von Westen, Rand 27 km entfernt
        self.assertAlmostEqual(z["ankunft_min"], 50, delta=8); self.assertLess(z["naechster_km"], 1.5)
        (z,), _ = zb.verfolge(zug(-30, 12, 3, 0))
        self.assertAlmostEqual(z["naechster_km"], 9, delta=2)
        (z,), _ = zb.verfolge(zug(-20, 0, -3, 0))                    # zieht weg
        self.assertAlmostEqual(z["naechster_km"], 17, delta=1)

    def test_rot_nur_wenn_beide_einig(self):
        t, d = [{"naechster_km": 1, "ankunft_min": 30, "summe_mm": 15, "mm_h": 90}], {"naechster_km": 2.0, "ankunft_min": 30, "summe_mm": 8.0}
        self.assertEqual(zb.einstufen(t, d)[0], "ROT")
        self.assertEqual(zb.einstufen(t, {**d, "naechster_km": 12.0})[0], "ORANGE")
        self.assertEqual(zb.einstufen(t, {**d, "naechster_km": None, "ankunft_min": None})[0], "ORANGE")
        self.assertEqual([zb.einstufen(t, None, v)[0] for v in (False, True)], ["ORANGE", "ROT"])   # ohne DWD erst beim zweiten Bild
        self.assertEqual(zb.einstufen([], {**d, "summe_mm": 12.0})[0], "ORANGE")
        self.assertEqual(zb.einstufen([{**t[0], "summe_mm": 3, "mm_h": 30}], d)[0], "KEINE")        # kurzer Schauer

    def test_text_ohne_starke_zelle(self):
        t = lambda mm: zb.schritt({}, datetime.now(timezone.utc), [LEER, LEER, LEER, LEER + mm])["text"]
        self.assertEqual(t(0), "Keine starke Regenzelle auf dem Weg zum Dorf.")
        self.assertEqual(t(1.8), "Keine starke Regenzelle auf dem Weg zum Dorf. Im Dorf regnet es leicht (bis 1,8 mm/h).")
        self.assertIn("regnet es mäßig", t(5.0))

    def test_leeres_und_lueckenhaftes_bild(self):
        self.assertEqual(zb.schritt({}, datetime.now(timezone.utc), [None, None, None, LEER])["stufe"], "KEINE")
        zb.schritt({}, datetime.now(timezone.utc), [None, None, None, fleck(0, 0)])


class TestEchteLagen(unittest.TestCase):
    def test_starkregen_wird_vorher_erkannt(self):
        for name in ("treffer", "flut"):
            v, zu = spiele(name)
            regen = next(t for t, e in v if e["regen_jetzt_mm_h"] >= 15)
            orange = next(t for t, e in v if e["stufe"] != "KEINE"); rot = next(t for t, e in v if e["stufe"] == "ROT")
            self.assertLess(orange, regen, name); self.assertLessEqual(rot, regen + timedelta(minutes=10), name)
            self.assertEqual(zu["beendet"]["art"], "getroffen", name)

    def test_vorbeizug_kein_rot(self):
        v, zu = spiele("vorbei")
        self.assertEqual({e["stufe"] for _, e in v}, {"KEINE", "ORANGE"})
        self.assertEqual(zu["beendet"]["art"], "vorbei"); self.assertRegex(zu["beendet"]["text"], r"etwa \d+ km im \w+ vorbeigezogen")


def bright_sky(folge, lat=None, n=88):
    """Antwort wie die echte Schnittstelle: Zeile 0 = Norden, Dorf in der Mitte, 0,01 mm je 5 Minuten. folge: {Zeit: Feld (Norden oben = letzte Zeile)}"""
    def get(url, params=None, timeout=None, **kw):
        k = min(n, params["distance"] // 1000)
        zeit = lambda s: datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        recs = []
        for t, f in folge.items():
            if zeit(params["date"]) <= t <= zeit(params["last_date"]):
                g = np.zeros((2 * n + 1, 2 * n + 1)); h = f.shape[0] // 2; g[n - h:n + h + 1, n - h:n + h + 1] = f
                g = g[n - k:n + k + 1, n - k:n + k + 1][::-1]
                recs.append({"timestamp": t.isoformat(), "precipitation_5": base64.b64encode(zlib.compress(np.rint(g / 0.12).astype("<u2").tobytes())).decode()})
        return Resp({"bbox": [800, 500, 800 + 2 * k, 500 + 2 * k], "latlon_position": {"x": k + 0.4, "y": k + 0.6}, "radar": recs})
    return get


def folge(jetzt, x, y, vx, vy, **kw):
    t0 = jetzt.replace(minute=jetzt.minute // 5 * 5, second=0, microsecond=0)
    return {t0 + timedelta(minutes=5 * k): fleck(x + k * vx, y + k * vy, **kw) for k in range(-8, 19)}


class TestAbruf(Basis):
    def setUp(self):
        super().setUp(); self.jetzt = datetime.now(timezone.utc)

    def l(self, f, **kw):
        with mock.patch("requests.get", side_effect=bright_sky(f) if isinstance(f, dict) else f): return zb.lauf(48.388, 11.6593, jetzt=self.jetzt, **kw)

    def test_treffer_mit_richtung_und_archiv(self):
        e = self.l(folge(self.jetzt, -8, 16, 1, -2, r=5))
        self.assertEqual((e["stufe"], e["eigen"]["richtung"]), ("ROT", "Nordwesten"), e)
        self.assertLessEqual(e["dwd"]["naechster_km"], 5)
        con = sqlite3.connect(zb.ARCHIV_DB); self.assertGreaterEqual(con.execute("SELECT COUNT(*) FROM zugbahn_gemessen").fetchone()[0], 3); con.close()

    def test_vorhersage_zaehlt_nicht_als_messung(self):
        f = folge(self.jetzt, -8, 16, 1, -2, r=5); neu = max(t for t in f if t <= self.jetzt); echt = bright_sky(f)
        def get(url, params=None, **kw):
            a = echt(url, params=params, **kw)
            for x in a.json()["radar"]: x["source"] = "RADARCOMP::RV::" + min(datetime.fromisoformat(x["timestamp"]), neu - timedelta(minutes=5)).isoformat()
            return a
        self.assertEqual(datetime.fromisoformat(self.l(get)["stand"]), neu - timedelta(minutes=5))

    def test_zwischenspeicher(self):
        a = self.l(folge(self.jetzt, -8, 16, 1, -2, r=5))
        b = self.l(mock.Mock(side_effect=AssertionError("kein Abruf")), hoechstalter_s=240)
        self.assertEqual(a, b)

    def test_ausfall_und_fehlwerte(self):
        self.assertEqual(self.l(requests.ConnectionError("aus"))["stufe"], "UNBEKANNT")
        alt = {t - timedelta(hours=2): f for t, f in folge(self.jetzt, 0, 0, 0, 0).items()}
        self.assertEqual(self.l(alt)["stufe"], "UNBEKANNT")
        self.assertEqual(self.l({t: np.where(f > 0, 7800.0, 0) for t, f in folge(self.jetzt, 0, 0, 0, 0).items()})["stufe"], "KEINE")


class TestAmpel(V297):
    """Wirkung auf Ampel und Nachrichten, nur mit eingeschaltetem zugbahn_alarm."""
    def z(self, stufe, minute=0, ende=None, an=True, **kw):
        e = {"stufe": stufe, "text": "Starke Regenzelle 20 km im Westen.", "eigen": {}, "dwd": {"naechster_km": 1}, "zellen": 1, "stand": None, "beendet": ende or {}}
        with mock.patch.object(zb, "lauf", return_value=e), mock.patch.object(waechter, "radar_brightsky", return_value=({}, True, {})), mock.patch.object(self, "settings", lambda: {**Basis.settings(), "zugbahn_alarm": an}):
            return self.l(minute=minute, **kw)

    def ende(self, minute, nr="a"):
        return {"id": nr, "zeit": (datetime.now(timezone.utc) + timedelta(minutes=minute)).isoformat(), "text": "Die Regenzelle ist 6 km im Norden vorbeigezogen. Die Vorwarnung ist aufgehoben."}

    def test_ausgeschaltet_ohne_wirkung(self):
        st, msg = self.z("ROT", an=False, ende=self.ende(0))
        self.assertEqual((st["ampel"], msg), ("GRUEN", "")); self.assertEqual(st["zugbahn"]["stufe"], "ROT"); self.assertEqual(uk._takt(st, {}), 10)

    def test_vorwarnung_dann_vorbeizug(self):
        st, msg = self.z("ORANGE")
        self.assertEqual((st["ampel"], st["gefahren_orange"], msg.count("VORWARNUNG")), ("ORANGE", ["REGENZELLE"], 1))
        self.assertTrue(all(p["disable_notification"] for p in self.posts if p and "text" in p)); self.assertEqual(uk._takt(st, {"zugbahn_alarm": True}), 5)
        self.assertEqual(self.z("ORANGE", 5)[1], "")
        st, msg = self.z("KEINE", 30, self.ende(30)); self.assertEqual(st["ampel"], "GRUEN"); self.assertIn("6 km im Norden", msg)
        self.assertEqual(self.z("KEINE", 40, self.ende(30))[1], "")
        self.assertIn("VORWARNUNG", self.z("ORANGE", 60, self.ende(30))[1])       # nächste Zelle wird wieder angekündigt

    def test_rot_und_entwarnung_mit_ausgang(self):
        st, msg = self.z("ROT")
        self.assertEqual((st["ampel"], st["gefahren_rot"]), ("ROT", ["FLUT"])); self.assertIn("Starke Regenzelle", msg); self.assertNotIn("nehmen keinen Regen", msg)
        self.assertFalse([x for x in st["selbstkontrolle"] if x["check"] == "Entscheidung"], st["selbstkontrolle"])
        self.assertEqual(self.z("KEINE", 10, self.ende(10))[1], "")
        msg = self.z("KEINE", 40, self.ende(10))[1]
        self.assertEqual((msg.count("ENTWARNUNG"), msg.count("6 km im Norden"), msg.count("REGENZELLE VORBEI")), (1, 1, 0))

    def test_ohne_vorwarnung_keine_schlussmeldung(self):
        self.assertEqual(self.z("KEINE", 0, self.ende(0))[1], "")

    def test_radar_ausfall_ohne_wirkung(self):
        self.assertEqual(self.z("UNBEKANNT")[0]["ampel"], "GRUEN")


if __name__ == "__main__":
    unittest.main()
