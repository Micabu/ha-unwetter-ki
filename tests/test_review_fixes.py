"""Offline-Tests für die Review-Fixes K1-K5 (ohne Home Assistant, alle APIs gemockt).

ACHTUNG: Löscht /config/.storage und /config/unwetter_ki_daten! NUR in einer Sandbox, NIE auf dem Pi.
Aufruf (Sandbox/Container mit leerem /config):
    UNWETTER_TEST_SANDBOX=1 python3 -m unittest tests/test_review_fixes.py -v
Mit KOMP_SRC=/pfad/zu/custom_components lässt sich ein anderer Stand testen.
"""
import json, os, shutil, sys, types, unittest
from datetime import datetime, timedelta
from unittest import mock

import pandas as pd

KOMP_SRC = os.environ.get("KOMP_SRC", os.path.join(os.path.dirname(__file__), "..", "custom_components"))
CFG = "/config"
STORE, DATEN = f"{CFG}/.storage", f"{CFG}/unwetter_ki_daten"
if os.environ.get("UNWETTER_TEST_SANDBOX") != "1" or os.path.exists(f"{STORE}/core.config_entries"):
    raise SystemExit("Abbruch: Tests nur in einer Sandbox (UNWETTER_TEST_SANDBOX=1, kein echtes Home Assistant).")


def _stub_homeassistant():
    """Minimaler Ersatz für die HA-Module, die __init__.py importiert."""
    mods = {n: types.ModuleType(n) for n in ["homeassistant", "homeassistant.core", "homeassistant.config_entries",
                                             "homeassistant.helpers", "homeassistant.helpers.update_coordinator",
                                             "homeassistant.helpers.event"]}
    mods["homeassistant.core"].HomeAssistant = object
    mods["homeassistant.config_entries"].ConfigEntry = object
    mods["homeassistant.helpers.update_coordinator"].DataUpdateCoordinator = object
    mods["homeassistant.helpers.update_coordinator"].UpdateFailed = Exception
    mods["homeassistant.helpers.event"].async_track_time_interval = lambda *a, **k: None
    mods["homeassistant.helpers.event"].async_track_time_change = lambda *a, **k: None
    sys.modules.update(mods)


_stub_homeassistant()
sys.path.insert(0, os.path.abspath(KOMP_SRC))
import unwetter_ki as uk          # noqa: E402
from unwetter_ki import helpers   # noqa: E402

WEST = (48.4235, 11.6208)  # Nahring 5 km westlich der Testkoordinate
CFG_ENTRY = {"ort": "Sünzhausen", "latitude": 48.4235, "longitude": 11.6885, "radius_km": 2.5,
             "telegram_token": "TEST", "telegram_chat_id": "1"}


class Resp:
    def __init__(self, data=None, status=200, text=""):
        self._d, self.status_code, self.text = data, status, text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"HTTP {self.status_code}")

    def json(self):
        if self._d is None:
            raise ValueError("kein JSON")
        return self._d


def _stunden():
    start = pd.Timestamp.now().floor("h") - pd.Timedelta(hours=48)
    return [start + pd.Timedelta(hours=i) for i in range(48 + 7 * 24)]


def open_meteo(cape=0.0, regen=0.0, boden=0.30, temp=15.0):
    t = _stunden()
    n = len(t)
    h = {"time": [x.strftime("%Y-%m-%dT%H:%M") for x in t], "temperature_2m": [temp] * n, "dew_point_2m": [10.0] * n,
         "precipitation": [regen] * n, "soil_moisture_0_to_7cm": [boden] * n, "soil_moisture_7_to_28cm": [0.30] * n,
         "wind_speed_10m": [10.0] * n, "wind_direction_10m": [270.0] * n, "wind_gusts_10m": [30.0] * n, "cape": [cape] * n,
         "uv_index": [2.0] * n, "et0_fao_evapotranspiration": [0.1] * n, "precipitation_probability": [20] * n,
         "relative_humidity_2m": [70] * n, "pressure_msl": [1015.0] * n, "sunshine_duration": [0] * n}
    return {"hourly": h, "current": {"temperature_2m": 15.0, "precipitation": 0.0, "pressure_msl": 1012.0,
                                     "wind_speed_10m": 10.0, "wind_gusts_10m": 30.0}}


def brightsky():
    t = _stunden()
    return {"weather": [{"timestamp": x.strftime("%Y-%m-%dT%H:%M:00+01:00"), "temperature": 12.0, "dew_point": 8.0,
                         "precipitation": 0.0, "wind_speed": 12.0, "wind_direction": 250, "wind_gust": 25.0,
                         "relative_humidity": 75, "pressure_msl": 1010.0, "sunshine": 0} for x in t]}


RADAR_PROJ = "+proj=stere +lat_0=90 +lat_ts=60 +lon_0=10 +a=6378137 +b=6356752.3142451802 +units=m +no_defs"


def radar_hdf5(punkte_mm, alter_min=10):
    """Synthetisches RADOLAN-RW-HDF5 (ODIM-Aufbau) mit Regen an bestimmten Punkten (Rohwert = mm*10)."""
    import io, h5py, numpy as np
    from pyproj import Proj
    proj, ul_lon, ul_lat = Proj(RADAR_PROJ), 3.6, 55.8
    ul_x, ul_y = proj(ul_lon, ul_lat)
    data = np.zeros((1200, 1100), dtype=np.uint16)
    for (lat, lon), mm in punkte_mm.items():
        x, y = proj(lon, lat)
        data[int((ul_y - y) / 1000), int((x - ul_x) / 1000)] = int(mm * 10)
    ts = datetime.utcnow() - timedelta(minutes=alter_min)
    buf = io.BytesIO()
    with h5py.File(buf, "w") as f:
        f.create_dataset("dataset1/data1/data", data=data)
        w = f["dataset1/data1"].create_group("what").attrs
        w["gain"], w["offset"], w["nodata"], w["undetect"] = 0.1, 0.0, 65535, 0
        g = f.create_group("where").attrs
        g["projdef"], g["xscale"], g["yscale"] = RADAR_PROJ.encode(), 1000.0, 1000.0
        g["UL_lon"], g["UL_lat"] = ul_lon, ul_lat
        f.create_group("what").attrs.update({"date": ts.strftime("%Y%m%d").encode(), "time": ts.strftime("%H%M%S").encode()})
    return buf.getvalue()


def modelle(icon_jetzt=0.0):
    """Modellabruf (past_days=2): ICON-D2 nur in der aktuellen Stunde nass, sonst trocken."""
    t = _stunden(); jetzt = pd.Timestamp.now().floor("h")
    return {"hourly": {"time": [x.strftime("%Y-%m-%dT%H:%M") for x in t],
                       "precipitation_icon_d2": [icon_jetzt if x == jetzt else 0.0 for x in t],
                       "precipitation_ecmwf_ifs025": [0.0] * len(t), "precipitation_gfs_seamless": [0.0] * len(t)}}


def ensemble(nass=0):
    t = [pd.Timestamp.now().floor("h").normalize() + pd.Timedelta(hours=i) for i in range(48)]
    h = {"time": [x.strftime("%Y-%m-%dT%H:%M") for x in t], "precipitation": [0.0] * 48}
    for m in range(1, 20):
        h[f"precipitation_member{m:02d}"] = [2.0 if m <= nass else 0.0] * 48
    return {"hourly": h}


def station():
    return {"weather": {"source_id": 7, "timestamp": "2026-12-16T15:00:00+00:00", "temperature": 4.2, "dew_point": 2.0,
                        "relative_humidity": 86, "pressure_msl": 1024.1, "wind_speed_10": 7.0, "wind_direction_10": 90,
                        "wind_gust_speed_10": 14.0, "wind_gust_speed_60": 31.0, "precipitation_10": 0.0, "precipitation_60": 0.1, "sunshine_60": 0,
                        "cloud_cover": 100, "visibility": 12000, "condition": "dry"},
            "sources": [{"id": 7, "station_name": "Weihenstephan", "dwd_station_id": "05404", "lat": 48.40, "lon": 11.69, "distance": 300}]}


def make_get(om="ok", bs="ok", cape=0.0, regen=0.0, boden=0.30, radar=None, icon_jetzt=None, eps_nass=None, st=False, temp=15.0):
    """om/bs: 'ok' | 'down' (Exception) | 'http500' | 'html' (kein JSON)."""
    def fehler(art):
        if art == "down":
            raise ConnectionError("Timeout")
        return Resp(None, 500) if art == "http500" else Resp(None, 200, "<html>")

    def get(url, params=None, timeout=None, **kw):
        if "open-meteo" in url:
            if om != "ok":
                return fehler(om)
            if "ensemble" in url:
                return Resp(ensemble(eps_nass) if eps_nass is not None else {"hourly": {}})
            if params and "models" in params:
                return Resp(modelle(icon_jetzt) if icon_jetzt is not None else {"hourly": {}})
            return Resp(open_meteo(cape, regen, boden, temp))
        if "brightsky" in url and "/weather" in url:
            return fehler(bs) if bs != "ok" else Resp(brightsky())
        if "brightsky" in url and "current_weather" in url:
            return Resp(station() if st else {})
        if "brightsky" in url:
            return Resp({"alerts": []})
        if "opendata.dwd" in url:
            if radar is None:
                raise ConnectionError("Radar aus")
            if url.endswith(".hdf5"):
                r = Resp({}, 200, "")
                r.content = radar
                return r
            return Resp({}, 200, '<a href="raa01-rw_10000-2612152250-dwd---bin.hdf5">x</a>')
        return Resp({}, 200, "")
    return get


class Basis(unittest.TestCase):
    def setUp(self):
        for d in (STORE, DATEN):
            shutil.rmtree(d, ignore_errors=True)
        os.makedirs(STORE)
        self.posts = []
        self.patches = [mock.patch("requests.post", side_effect=lambda *a, **k: (self.posts.append(k.get("json")), Resp({}))[1]),
                        mock.patch("time.sleep", lambda s: None)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def lauf(self, settings=None, **kw):
        s = settings if settings is not None else self.settings()
        with mock.patch("requests.get", side_effect=make_get(**kw)):
            return uk._berechne_ki_daten(CFG_ENTRY, s)

    @staticmethod
    def settings(**extra):
        s = {"boden_schwelle": 80.0, "boden_trocken": 22.0, "regen_hinweis": 10.0, "regen_1h_alarm": 20.0,
             "regen_alarm": 28.0, "sturm_hinweis": 60.0, "sturm_alarm": 85.0, "spritz_wind": 15.0,
             "empfindlichkeit": 50.0, "strategie": "KI-Gewichtet", "auto_ki": "Aktiv (Guardrails)", "design": "Dunkel",
             "test_alarm_aktiv": False}
        s.update(extra)
        return s


class TestK1Cape(Basis):
    def test_cape_fliesst_in_hagel_und_blitz(self):
        st = self.lauf(cape=2000.0, regen=1.5)
        gi = st["gefahren_index"]
        self.assertEqual(gi["blitz_gewitter_prozent"], 80)
        self.assertGreaterEqual(gi["hagel_prozent"], 65)
        self.assertEqual(st["ampel"], "ROT")          # hagel_alarm: CAPE>=1500 und r3h>=3

    def test_ohne_cape_null(self):
        self.assertEqual(self.lauf(cape=0.0)["gefahren_index"]["blitz_gewitter_prozent"], 0)


class TestK2TestAlarm(Basis):
    def test_nur_einmal_und_basiswerte_bleiben(self):
        heute = datetime.now()
        json.dump({"boden_schwelle_ki": 60.0, "regen_alarm_ki": 15.0}, open(f"{STORE}/unwetter_ki_ki_justage.json", "w"))
        ref = self.settings(test_alarm_aktiv=True, test_tag=heute.day, test_monat=heute.month)
        for _ in range(3):
            self.lauf(settings=ref)
        tests = [p for p in self.posts if p and "JÄHRLICHER TEST-ALARM" in p.get("text", "")]
        entw = [p for p in self.posts if p and "ENTWARNUNG" in p.get("text", "")]
        self.assertEqual(len(tests), 1)
        self.assertEqual(len(entw), 0)
        self.assertEqual(ref["letzter_test_alarm"], heute.strftime("%d.%m.%Y"))
        gespeichert = json.load(open(f"{STORE}/unwetter_ki_settings.json"))
        self.assertEqual(gespeichert["boden_schwelle"], 80.0)   # nicht der KI-Wert 60
        self.assertEqual(gespeichert["regen_alarm"], 28.0)


class TestK3K4Ausfall(Basis):
    def test_open_meteo_down_brightsky_fallback(self):
        for art in ("down", "http500", "html"):
            with self.subTest(art=art):
                st = self.lauf(om=art)
                self.assertEqual(len(st["trichter_vergleich"]), 9)
                self.assertEqual(st["live"]["pressure"], 1010.0)   # Heim-Druck aus Brightsky, kein NameError

    def test_alles_down_liefert_trotzdem_status(self):
        st = self.lauf(om="down", bs="down")
        self.assertEqual(st["trichter_vergleich"], {})
        self.assertIn(st["ampel"], ("GRUEN", "GELB", "ROT"))
        self.assertTrue(os.path.exists(f"{STORE}/unwetter_ki_heartbeat.json"))


class TestBodenUndDauerregen(Basis):
    def test_boden_skala(self):
        self.assertEqual(uk._boden_pct(0.15), 0)
        self.assertEqual(uk._boden_pct(0.45), 100)
        self.assertEqual(uk._boden_pct(0.30), 50)       # alt: 71 %
        self.assertAlmostEqual(uk._boden_m3(50), 0.30)

    def test_dauerregen_rot_bei_vollem_boden(self):
        st = self.lauf(regen=2.0, boden=0.44)             # 48 mm/24h, 97 %
        self.assertEqual(st["ampel"], "ROT")
        self.assertTrue(st["ki_begruendung"].startswith("Dauerregen-Flutalarm"))
        self.assertEqual(st["spitzenwerte_trichter"]["regen_24h_mm"], 48.0)

    def test_dauerregen_gelb(self):
        st = self.lauf(regen=1.5, boden=0.44)             # 36 mm/24h
        self.assertEqual(st["ampel"], "GELB")

    def test_kein_dauerregen_bei_trockenem_boden(self):
        st = self.lauf(regen=2.0, boden=0.30)
        self.assertFalse(st["ki_begruendung"].startswith("Dauerregen"))


class TestRadar(Basis):
    def test_lokale_zelle_am_sektorpunkt_loest_aus(self):
        # 13,5 mm/h nur am Sektor West (wie 01.09.2024), Modelle trocken, Boden voll
        st = self.lauf(boden=0.44, radar=radar_hdf5({WEST: 13.5}))
        self.assertTrue(st["station_status"]["radar"])
        self.assertEqual(st["radar_punkte_mm_h"]["Sektor West (Kranzberg)"], 13.5)
        self.assertEqual(st["trichter_vergleich"]["Sektor West (Kranzberg)"]["regen_1h_mm"], 13.5)
        self.assertEqual(st["ampel"], "ROT")                   # voller Boden: Schwelle 12 mm/h
        self.assertNotIn("Fern NW (Ilmmünster)", st["radar_punkte_mm_h"])

    def test_heim_radar_in_live(self):
        st = self.lauf(radar=radar_hdf5({(48.4235, 11.6885): 4.2}))
        self.assertEqual(st["live"]["rain"], 4.2)

    def test_veraltetes_radar_gilt_als_ausfall(self):
        st = self.lauf(boden=0.44, radar=radar_hdf5({WEST: 13.5}, alter_min=300))
        self.assertFalse(st["station_status"]["radar"])
        self.assertEqual(st["radar_punkte_mm_h"]["Sektor West (Kranzberg)"], 0.0)


class TestK5Datenablage(Basis):
    def test_migration_und_fallback(self):
        komp = helpers.KOMP_DIR
        self.assertEqual(helpers.daten_pfad("model_hagel.json"), os.path.join(komp, "model_hagel.json"))
        helpers.migriere_daten()
        for fn in ("gelernte_ereignisse.json", "model_hagel.json", "model_sturm.json"):
            self.assertTrue(os.path.exists(f"{DATEN}/{fn}"), fn)
        self.assertEqual(helpers.daten_pfad("model_hagel.json"), f"{DATEN}/model_hagel.json")
        json.dump([["X", "Y"]], open(f"{DATEN}/gelernte_ereignisse.json", "w"))
        helpers.migriere_daten()                                   # darf nicht überschreiben
        self.assertEqual(json.load(open(f"{DATEN}/gelernte_ereignisse.json")), [["X", "Y"]])

    def test_vorfall_melden_schreibt_nach_daten_dir(self):
        from unwetter_ki import trainer
        vorher = len(trainer.lade_ereignisse())
        self.assertEqual(trainer.melde_kritischen_tag(), vorher + 1)
        self.assertEqual(len(json.load(open(f"{DATEN}/gelernte_ereignisse.json"))), vorher + 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestV250(Basis):
    def test_modellwerte_zeitlich_richtig(self):
        # vorher lag der Modellabruf 2 Tage daneben -> Regen JETZT wurde nicht erkannt
        d = self.lauf(icon_jetzt=6.0)
        self.assertIn("ICON:6.0mm", d["modell_check"])

    def test_ensemble_ueber_ensemble_api(self):
        d = self.lauf(eps_nass=10)
        self.assertEqual(d["gefahren_index"]["ensemble_regen_prozent"], 50)

    def test_meldung_nur_einmal_pro_lauf(self):
        # Frost-Hinweis (Text-Korrektur-Pfad) darf nicht GRÜN+GELB doppelt ins Archiv schreiben
        s = self.settings()
        with mock.patch("requests.get", side_effect=make_get()):
            with mock.patch.object(uk, "update_meldungen", wraps=uk.update_meldungen) as um:
                uk._berechne_ki_daten(CFG_ENTRY, s)
        self.assertEqual(um.call_count, 1)

    def test_station_weihenstephan(self):
        d = self.lauf(st=True)
        self.assertEqual(d["station"]["temp"], 4.2)
        self.assertEqual(d["station"]["richtung"], "O")
        self.assertTrue(d["station_status"]["weihstephan"])
        self.assertFalse(self.lauf()["station_status"]["weihstephan"])

    def test_alle_messkanaele_je_punkt(self):
        d = self.lauf()
        v = d["trichter_vergleich"]["Sünzhausen"]
        for k in ("lat", "lon", "temp_c", "luftfeuchte_pct", "druck_hpa", "wind_kmh", "cape", "boden_tief_pct", "modelle_3h_mm"):
            self.assertIn(k, v)
        self.assertEqual(len(d["koordinaten"]), 9)

    def test_pipeline_sperre(self):
        from unwetter_ki import trainer
        with mock.patch("subprocess.Popen") as po:
            trainer.run_pipeline_in_background(); trainer.run_pipeline_in_background()
        self.assertEqual(po.call_count, 1)

    def test_hitze_orange_ohne_alarmserie(self):
        d = self.lauf(temp=36.0)
        self.assertEqual(d["ampel"], "ORANGE")
        self.assertEqual(d["gefahren_check"]["hitze"]["stufe"], "ORANGE")
        tg = [p for p in self.posts if p and "text" in p]
        self.assertEqual(len(tg), 1)
        self.assertTrue(tg[0]["disable_notification"])
        self.lauf(temp=36.0)  # zweiter Lauf: keine weitere Nachricht
        self.assertEqual(len([p for p in self.posts if p and "text" in p]), 1)

    def test_hitze_34_nur_gelb(self):
        self.assertEqual(self.lauf(temp=34.0)["ampel"], "GELB")

    def test_plausi_ohne_station_gelb(self):
        d = self.lauf()
        self.assertEqual(d["plausi"]["stufe"], "GELB")
        self.assertIn("Keine Messwerte", d["plausi"]["text"])

    def test_plausi_temperatur_weicht_stark_ab(self):
        d = self.lauf(st=True)  # Modell 15 °C, Station 4,2 °C
        self.assertEqual(d["plausi"]["stufe"], "ROT")
        self.assertIn("Abweichung 10.8", d["plausi"]["text"])

    def test_plausi_passt(self):
        d = self.lauf(st=True, temp=5.0)
        chk = {x["check"]: x["stufe"] for x in d["plausi"]["pruefungen"]}
        self.assertEqual(chk["Temperatur"], "GRUEN")
