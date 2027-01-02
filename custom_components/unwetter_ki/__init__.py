from .const import CONF_HEARTBEAT_URL
import logging, base64, json, time, tarfile, io, re
from datetime import datetime, timedelta
import requests, pandas as pd
import math
import os
import numpy as np
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.helpers.event import async_track_time_interval, async_track_time_change
from .const import DOMAIN, CONF_ORT, CONF_LAT, CONF_LON, CONF_RADIUS_KM, CONF_TG_TOKEN, CONF_TG_CHAT, CONF_GITHUB_REPO, CONF_GITHUB_TOKEN
from . import anmeldung, ki_modell, waechter, sparten, strasse, helpers, zugbahn
from .database import log_live_observation
from .helpers import daten_pfad, migriere_daten, sende_telegram, github_upload, alarm_manager, update_meldungen, get_tg_invite, _atomic_json_write, poll_telegram_feedback, lern_archiv_fortschreiben, test_cfg

_LOGGER = logging.getLogger(__name__)
PLATFORMS = ["sensor", "number", "select", "button", "switch", "text"]

# Bodenfeuchte-Skala (Rückwärtstest 15.12.2026): 0.15 m³/m³ = 0 % (trocken), 0.45 = 100 % (gesättigt).
# Vorher sm/0.42 -> an 71 % aller Tage ">= 80 % voll", Guardrail praktisch dauerhaft aktiv. Jetzt 31 %.
BODEN_TROCKEN_M3, BODEN_NASS_M3 = 0.15, 0.45

BODEN_CACHE = "/config/.storage/unwetter_ki_boden_cache.json"
BODEN_CACHE_MAX_H = 72  # Bodenfeuchte ändert sich langsam: im Ersatzbetrieb letzten Wert weiter nutzen
# Mineralböden fassen höchstens ~0,52 m³/m³ Wasser, Moorboden bis ~0,86. Er meldete dauerhaft 100 % und KI-Risiko 99 % (Eichenried, 26.12.2026)
MOOR_M3 = 0.55
STURM_ROT = ("SCHWERE STURM", "SCHWEREN STURM", "ORKAN")  # DWD-Texte, die allein schon ROT auslösen (ab 90 km/h)

def _boden_pct(sm):
    return min(100, max(0, round((float(sm) - BODEN_TROCKEN_M3) / (BODEN_NASS_M3 - BODEN_TROCKEN_M3) * 100)))

def _boden_m3(pct):
    return BODEN_TROCKEN_M3 + float(pct) / 100 * (BODEN_NASS_M3 - BODEN_TROCKEN_M3)

def _takt(st, settings):
    """Minuten bis zum nächsten Lauf: 5, solange eine starke Regenzelle unterwegs ist (Michael 22.12.), sonst 10."""
    return 5 if settings.get("zugbahn_alarm", False) and (st.get("zugbahn") or {}).get("stufe") in ("ORANGE", "ROT") else 10

def _wind_dir(deg):
    dirs = ["N", "NNO", "NO", "ONO", "O", "OSO", "SO", "SSO", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return dirs[int((deg + 11.25) / 22.5) % 16]

def _read_settings_file():
    import json
    try:
        with open("/config/.storage/unwetter_ki_settings.json", "r") as f:
            return json.load(f)
    except Exception:
        return {}

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.setdefault(DOMAIN, {})
    helpers.setze_hass(hass)  # v2.9.3: für den HA-App-Alarm aus dem Hintergrund-Thread
    settings = {"boden_schwelle": 80.0, "boden_trocken": 22.0, "regen_hinweis": 10.0, "regen_1h_alarm": 20.0, "regen_alarm": 28.0, "sturm_hinweis": 60.0, "sturm_alarm": 85.0, "spritz_wind": 15.0, "dauerregen_hinweis": 30.0, "dauerregen_alarm": 45.0, "empfindlichkeit": 50.0, "strategie": "KI-Gewichtet", "auto_ki": "Aktiv (Guardrails)", "design": "Dunkel"}
    settings.update(await hass.async_add_executor_job(_read_settings_file))
    # FIX K5: Ereignisse/Modelle einmalig nach /config/unwetter_ki_daten übernehmen (überschreibt nichts)
    await hass.async_add_executor_job(migriere_daten)
    async def async_update_data():
        try:
            st = await hass.async_add_executor_job(_berechne_ki_daten, entry.data, settings)
            coordinator.update_interval = timedelta(minutes=_takt(st, settings))
            return st
        except Exception as err:
            _LOGGER.error("Unwetter-KI Fehler: %s", err)
            raise UpdateFailed(f"Fehler: {err}") from err
    coordinator = DataUpdateCoordinator(hass, _LOGGER, name=f"Unwetter-KI {entry.data[CONF_ORT]}", update_method=async_update_data, update_interval=timedelta(minutes=10))
    await coordinator.async_config_entry_first_refresh()
    hass.data[DOMAIN][entry.entry_id] = {"coordinator": coordinator, "settings": settings}
    # v3.0.0: Teilnehmer des lauten Alarms für das Dashboard, alle 30 s neu gelesen
    async def _teilnehmer_lesen():
        try: return await hass.async_add_executor_job(anmeldung.uebersicht)
        except Exception as err: raise UpdateFailed(f"Anmeldungen nicht lesbar: {err}") from err
    teiln = DataUpdateCoordinator(hass, _LOGGER, name="Alarm-Teilnehmer", update_method=_teilnehmer_lesen, update_interval=timedelta(seconds=30))
    await teiln.async_refresh()
    hass.data[DOMAIN][entry.entry_id].update({"teilnehmer": teiln, "teilnehmer_wahl": {}})
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    async def _poll_tg(_now):
        await hass.async_add_executor_job(poll_telegram_feedback, entry.data)
    entry.async_on_unload(async_track_time_interval(hass, _poll_tg, timedelta(seconds=30)))
    # Nächtliches Neutraining 03:00 (stand in Doku/README, war aber nirgends eingeplant)
    async def _nachttraining(_now):
        if not settings.get("auto_lernen", False):
            return  # Schalter "KI-Auto-Lernmodus" aus
        from . import trainer
        await hass.async_add_executor_job(trainer.run_pipeline_in_background)
    entry.async_on_unload(async_track_time_change(hass, _nachttraining, hour=3, minute=0, second=0))
    # v2.8.0 Wächter-KI: täglicher Prüfbericht 06:05 (gestern), Modellgewichte neu, leise Telegram-Kurzfassung
    hass.data[DOMAIN][entry.entry_id]["archiv_bericht"] = await hass.async_add_executor_job(waechter.lade_archiv_bericht, None)
    async def _waechter_tag(_now):
        nutzer = {"icon_d2": settings.get("gewicht_icon", 70), "ecmwf_ifs025": settings.get("gewicht_ecmwf", 20), "gfs_seamless": settings.get("gewicht_gfs", 10)}
        schw = {k: settings.get(k) for k in ("regen_1h_alarm", "regen_alarm", "sturm_hinweis", "sturm_alarm")}
        try:
            b = await hass.async_add_executor_job(waechter.tagesjob, nutzer, schw)
            try:  # v2.9.0: Lernen in allen Sparten (Pegel, Temperatur/Böen, Glätte, Waldbrand)
                sp = await hass.async_add_executor_job(sparten.tagesjob)
                b["punkte"] = list(b.get("punkte") or []) + [f"Gelernt: {sp['text']}"]
            except Exception as err:
                _LOGGER.error("Sparten-Lernen: %s", err)
            hass.data[DOMAIN][entry.entry_id]["archiv_bericht"] = await hass.async_add_executor_job(waechter.lade_archiv_bericht, None)
            coordinator.async_update_listeners()
            # Michael 18.12.: Bericht NUR an ihn, nie an die Telegram-Gruppe -> HA-Benachrichtigung (+ HA-App, falls eingerichtet)
            if settings.get("waechter_nachricht", True):
                titel = f"Wächter-KI Prüfbericht {b['datum'][8:10]}.{b['datum'][5:7]}.: Note {b['note']}/100"
                txt = f"Stufe {b['stufe']}\n" + "\n".join(f"• {x}" for x in b["punkte"][:3])
                await hass.services.async_call("persistent_notification", "create", {"title": titel, "message": txt, "notification_id": "unwetter_ki_waechter"})
                srv = (entry.data.get("ha_notify_service") or "").strip()
                if srv:
                    dom, svc = srv.split(".", 1) if "." in srv else ("notify", srv)
                    try: await hass.services.async_call(dom, svc, {"title": titel, "message": txt})
                    except Exception as err: _LOGGER.warning("Wächter-Nachricht an %s: %s", srv, err)
        except Exception as err:
            _LOGGER.error("Wächter-Tagesbericht: %s", err)
    entry.async_on_unload(async_track_time_change(hass, _waechter_tag, hour=6, minute=5, second=0))
    return True

def _get_json(url, params=None, timeout=15, versuche=2):
    """FIX K3: Ein API-Fehler (Timeout, HTTP-Fehler, kaputtes JSON) liefert {} statt den ganzen Lauf abzubrechen.
    Kurze Störungen (503/Timeout, im HA-Log 16.12. gesehen) bekommen nach 3 s einen zweiten Versuch."""
    for n in range(versuche):
        try:
            r = requests.get(url, params=params, timeout=timeout)
            if r.status_code >= 500 and n + 1 < versuche:
                time.sleep(3); continue
            r.raise_for_status()
            data = r.json()
            return data if isinstance(data, dict) else {}
        except (requests.Timeout, requests.ConnectionError) as e:
            if n + 1 < versuche:
                time.sleep(3); continue
            _LOGGER.warning("API-Ausfall %s: %s", url.split("/")[2] if "//" in url else url, e)
        except Exception as e:
            _LOGGER.warning("API-Ausfall %s: %s", url.split("/")[2] if "//" in url else url, e)
            break
    return {}

def _modell_grenze(serie, art, protokoll, name):
    """v2.9.2 (Testplan M3): unmögliche Modellwerte (z. B. Regen > 150 mm/h, Böen > 250 km/h) aussortieren statt
    sie zu kappen (vorher wurde 300 mm/h zu 150 mm/h und löste ROT aus). Ausreißer -> 0 und Eintrag im Kontrolllicht."""
    lo, hi = waechter.GRENZEN[art]
    s = pd.to_numeric(serie, errors="coerce")
    # v2.9.4 (Testplan M12): Modelle liefern bei Trockenheit Rundungswerte knapp unter 0 (ECMWF -0,03 mm) -> still 0
    s = s.where(~((s < lo) & (s >= lo - 0.5)), lo)
    schlecht = s.isna() | (s < lo) | (s > hi)
    melden = (s < lo) | (s > hi)
    if bool(melden.any()):
        w = s[melden]
        protokoll.append(f"{name}={float(w.loc[w.abs().idxmax()]):g}")
    return s.where(~schlecht, 0.0)


def _lade_json(pfad, default):
    """FIX K3: Kaputte/fehlende Status-Dateien dürfen den Lauf nicht abbrechen."""
    try:
        with open(pfad, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default

def _ausrichten(hh, key, t, ersatz):
    """Serie aus einer zweiten API-Antwort über die Uhrzeit auf die Hauptzeitachse t legen.
    Vorher per Position -> Modellwerte lagen 2 Tage daneben (Hauptabruf mit past_days=2, Modellabruf ohne).
    Lücken (z. B. ICON-D2 nur 48 h) werden mit der Hauptserie 'ersatz' gefüllt statt fortgeschrieben."""
    try:
        if not hh.get("time") or key not in hh:
            return ersatz
        s = pd.Series(pd.to_numeric(pd.Series(hh[key]), errors="coerce").values, index=pd.to_datetime(hh["time"]))
        s = s[~s.index.duplicated()]
        return pd.Series(s.reindex(t).values).fillna(ersatz).fillna(0)
    except Exception:
        return ersatz

# v2.9.5 (O1): Name = nächster größerer Ort, Richtung in Grad, Abstand in km
RING = (("Sektor Nord (Kirchdorf)", 0, 5), ("Sektor Ost (Freising)", 90, 5), ("Sektor Süd (Neufahrn)", 180, 5), ("Sektor West (Kranzberg)", 270, 5),
        ("Fern NW (Ilmmünster)", 315, 15), ("Fern NO (Attenkirchen)", 45, 15), ("Fern SO (Eichenried)", 135, 15), ("Fern SW (Haimhausen)", 225, 15))

def _messpunkte(ort, lat, lon):
    """Zentrum + Nahring (5 km) + Fernring (15 km), gleichmäßig um den eingestellten Ort. Vorher feste Koordinaten
    um einen Punkt 4,5 km nordöstlich des Dorfs (Süd nur 1,3 km, Nord 9 km entfernt)."""
    p = {ort: (lat, lon)}
    for name, grad, km in RING:
        w = math.radians(grad)
        p[name] = (round(lat + km * math.cos(w) / 111.2, 4), round(lon + km * math.sin(w) / (111.2 * math.cos(math.radians(lat))), 4))
    return p

def _modell_status(hh, jetzt):
    """v2.9.5: Zustand je Wettermodell für die drei Punkte der Webseite, VOR dem Auffüllen von Lücken geprüft
    (danach ist ein Ausfall nicht mehr erkennbar): ok | ausfall | unplausibel, bezogen auf die nächsten 3 Stunden."""
    erg = {}
    for m in waechter.MODELLE:
        try:
            s = pd.Series(pd.to_numeric(pd.Series(hh[f"precipitation_{m}"]), errors="coerce").values, index=pd.to_datetime(hh["time"]))
            w = s[(s.index >= jetzt) & (s.index < jetzt + pd.Timedelta(hours=3))]
            erg[m] = "ausfall" if len(w) < 3 or w.isna().any() else ("unplausibel" if (w > waechter.GRENZEN["regen"][1]).any() else "ok")
        except Exception:
            erg[m] = "ausfall"
    return erg

DWD_CACHE = "/config/.storage/unwetter_ki_dwd_cache.json"
DWD_CACHE_MAX_H = 6
DWD_VORLAUF_H = 3  # amtliche Warnungen lösen ROT erst so kurz vor Beginn aus, passend zum Blick der eigenen Vorhersage

def _dwd_warnungen(url):
    """DWD-Warnungen und Zustand (ok | cache | ausfall). Vorher zählte ein fehlgeschlagener Abruf als "keine Warnung"
    und hätte einen Orkan-Alarm entwarnt. Jetzt gelten die letzten bekannten Warnungen bis zu ihrem Ende weiter."""
    alerts = _get_json(url, timeout=10).get("alerts")
    if isinstance(alerts, list):
        _atomic_json_write(DWD_CACHE, {"ts": time.time(), "alerts": alerts})
        zustand = "ok"
    else:
        c = _lade_json(DWD_CACHE, {})
        zustand = "cache" if time.time() - c.get("ts", 0) < DWD_CACHE_MAX_H * 3600 else "ausfall"
        alerts = c.get("alerts") or [] if zustand == "cache" else []
    return [e for e in map(_dwd_eintrag, alerts) if e], zustand

def _dwd_eintrag(a):
    """Eine Warnung vereinheitlichen. Übungen, Aufhebungen und abgelaufene Warnungen fallen weg."""
    def zeit(k):
        try: return datetime.fromisoformat(str(a.get(k)).replace("Z", "+00:00")).astimezone()
        except ValueError: return None
    jetzt, beginn, ende = datetime.now().astimezone(), zeit("onset"), zeit("expires")
    ev, hl = a.get("event_de") or "", a.get("headline_de") or a.get("event_de") or ""
    if not hl or a.get("status") == "test" or a.get("response_type") == "allclear" or (ende and ende <= jetzt):
        return None
    # Eine Vorabinformation ist laut DWD "noch keine Warnung"
    vorab = "VORABINFORMATION" in hl.upper()
    spaeter = vorab or bool(beginn and beginn > jetzt + timedelta(hours=DWD_VORLAUF_H))
    e = {"event": ev, "headline": hl, "spaeter": spaeter, "vorab": vorab, "unwetter": a.get("severity") in ("severe", "extreme")}
    if beginn and beginn > jetzt:
        e["ab"] = f"{('Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So')[beginn.weekday()]} {beginn:%d.%m. %H:%M} Uhr"
    # v3.0.1: Zeitraum und amtliche Windstärke, damit der Alarmtext den echten Grund nennt
    e["von_iso"], e["bis_iso"] = (z.isoformat() if z else None for z in (beginn, ende))
    kmh = re.search(r"(?:zwischen (\d+) km/h[^.]*? und|bis|um) (\d+) km/h", a.get("description_de") or "") if "BÖEN" in (ev + hl).upper() else None
    if kmh: e["kmh"] = [int(x) for x in kmh.groups() if x]
    return e

def _warnung_zeit(iso, jetzt=None):
    """Uhrzeit, an einem anderen Tag mit Wochentag und Datum."""
    z, jetzt = datetime.fromisoformat(iso).astimezone(), jetzt or datetime.now().astimezone()
    tag = "" if z.date() == jetzt.date() else f"{('Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So')[z.weekday()]} {z:%d.%m.} "
    return f"{tag}{z:%H:%M} Uhr"

def _warnung_text(x):
    """Amtliche Warnung mit Windstärke und Beginn (läuft sie schon: mit Ende)."""
    teile = [" bis ".join(map(str, x["kmh"])) + " km/h" if len(x["kmh"]) > 1 else f"bis {x['kmh'][0]} km/h"] if x.get("kmh") else []
    if x.get("ab"): teile.append("ab " + _warnung_zeit(x["von_iso"]))
    elif x.get("bis_iso"): teile.append("gilt bis " + _warnung_zeit(x["bis_iso"]))
    return x["headline"] + (f" ({', '.join(teile)})" if teile else "")

def _boeen_im_zeitraum(reihen, warnungen, faktor=1.0):
    """Höchste eigene Böen-Vorhersage (km/h) im Zeitraum der Warnungen, None ohne Zeitraum oder Daten."""
    spitze = None
    for w in warnungen:
        if not (w.get("von_iso") and w.get("bis_iso")): continue
        von, bis = (pd.Timestamp(datetime.fromisoformat(w[k]).astimezone().replace(tzinfo=None)) for k in ("von_iso", "bis_iso"))
        von = max(von, pd.Timestamp.now()).floor("h")
        for t, boeen in reihen:
            werte = boeen[((t >= von) & (t <= bis))].dropna()
            if len(werte): spitze = max(spitze or 0.0, float(werte.max()) * faktor)
    return None if spitze is None else round(spitze)

STATION_LL = (48.4024, 11.6945)  # DWD-Station Weihenstephan (Freising)

def _get_besucher():
    """Aufrufzähler der Webseite (abacus, kostenlos), nur lesen ("get" erhöht nicht)."""
    v = _get_json("https://abacus." + "jasoncameron." + "dev/get/suenzhausen-wetter/visits", timeout=8, versuche=1).get("value")
    return int(v) if isinstance(v, (int, float)) else None


def _get_station():
    """Echte DWD-Messwerte der nächstgelegenen Station (Weihenstephan) über Bright Sky (kostenlos)."""
    j = _get_json("https://api." + "brightsky." + "dev/current_weather", params={"lat": STATION_LL[0], "lon": STATION_LL[1], "max_dist": 20000}, timeout=10)
    w = j.get("weather") or {}
    if not w:
        return {}
    src = next((x for x in (j.get("sources") or []) if x.get("id") == w.get("source_id")), (j.get("sources") or [{}])[0])
    def f(k, n=1, teiler=1.0):
        v = w.get(k)
        return round(float(v) / teiler, n) if isinstance(v, (int, float)) else None
    richt = w.get("wind_direction_10")
    return {"name": src.get("station_name") or "Weihenstephan", "dwd_id": src.get("dwd_station_id"), "lat": src.get("lat"), "lon": src.get("lon"),
            "hoehe_m": src.get("height"), "abstand_km": round((src.get("distance") or 0) / 1000, 1), "zeit": w.get("timestamp"),
            "temp": f("temperature"), "taupunkt": f("dew_point"), "feuchte": f("relative_humidity", 0), "druck": f("pressure_msl"),
            "wind": f("wind_speed_10"), "richtung": _wind_dir(float(richt)) if isinstance(richt, (int, float)) else None, "boeen": f("wind_gust_speed_10"), "boeen_60min": f("wind_gust_speed_60"),
            "regen_10min": f("precipitation_10"), "regen_60min": f("precipitation_60"), "sonne_60min": f("sunshine_60", 0),
            "wolken": f("cloud_cover", 0), "sicht_km": f("visibility", 1, 1000.0), "wetter": w.get("condition")}

def _messung_frisch(st):
    """(Böen km/h, Regen mm/h) der Station, sofern sie nah am Ort liegt und die Messung höchstens 45 Minuten alt ist, sonst (0, 0)."""
    try:
        alter = (datetime.now().astimezone() - datetime.fromisoformat(str(st.get("zeit")).replace("Z", "+00:00"))).total_seconds()
        if (st.get("abstand_km") or 0) <= 10 and -600 <= alter <= 2700:
            return float(st.get("boeen") or 0), float(st.get("regen_60min") or 0)
    except (TypeError, ValueError):
        pass
    return 0.0, 0.0

STUFEN = ("GRUEN", "GELB", "ROT")

def _plausi(st, heim, radar_ok, radar_mm, n_punkte):
    """Kontrolllicht: prüft, ob die Eingangsdaten zueinander passen (Modell vs. echte Messung, Ausfälle).
    Ändert die Ampel nicht, zeigt nur, wie verlässlich die aktuelle Bewertung ist."""
    pr = []
    add = lambda c, stufe, txt: pr.append({"check": c, "stufe": stufe, "text": txt})
    add("Messpunkte", "GRUEN" if n_punkte >= 9 else ("GELB" if n_punkte >= 5 else "ROT"), f"{n_punkte} von 9 Punkten ausgewertet")
    add("Radar", "GRUEN" if radar_ok else "GELB", "DWD-Radar aktuell" if radar_ok else "Radar fehlt oder veraltet: lokale Gewitterzellen werden evtl. nicht erkannt")
    if st.get("temp") is None:
        add("Station", "GELB", "Keine Messwerte der DWD-Station, Modell kann nicht gegengeprüft werden")
    else:
        try:
            alter = round((datetime.now().astimezone() - datetime.fromisoformat(str(st.get("zeit")))).total_seconds() / 60)
            add("Stationsalter", "GELB" if alter > 120 else "GRUEN", f"Messung vor {alter} Min.")
        except Exception:
            pass
        ht, hp = heim.get("temp_c"), heim.get("druck_hpa")
        if ht is not None:
            dt = round(abs(st["temp"] - ht), 1)
            add("Temperatur", "ROT" if dt >= 8 else ("GELB" if dt >= 5 else "GRUEN"), f"Modell {ht} °C, gemessen {st['temp']} °C (Abweichung {dt} °C)")
        if hp is not None and st.get("druck") is not None:
            dp = round(abs(st["druck"] - hp), 1)
            add("Luftdruck", "GELB" if dp >= 5 else "GRUEN", f"Modell {hp} hPa, gemessen {st['druck']} hPa")
        r_mess, r_sicht = st.get("regen_60min") or 0.0, max([heim.get("regen_jetzt_mm") or 0.0, heim.get("regen_1h_mm") or 0.0] + list(radar_mm.values()))
        add("Regen", "GELB" if (r_mess >= 1.0 and r_sicht < 0.2) else "GRUEN",
            f"Station misst {r_mess} mm/h, Modell und Radar sehen keinen Regen" if (r_mess >= 1.0 and r_sicht < 0.2) else f"Messung {r_mess} mm/h passt zu Modell/Radar ({round(r_sicht, 1)} mm/h)")
        b_mess, b_mod = st.get("boeen") or 0.0, heim.get("boeen_kmh") or 0.0
        if b_mess >= 50 and b_mod < b_mess - 30:
            add("Böen", "GELB", f"Station misst {b_mess} km/h Böen, Modell nur {b_mod} km/h")
    stufe = max((x["stufe"] for x in pr), key=STUFEN.index, default="GRUEN")
    fehler = [x["text"] for x in pr if x["stufe"] != "GRUEN"]
    return {"stufe": stufe, "text": "Alle Daten plausibel" if not fehler else "; ".join(fehler), "pruefungen": pr}

RADAR_MAX_ALTER_MIN = 120  # älteres Radarbild gilt als Ausfall

def _get_radar_punkte(punkte):
    """DWD-RADOLAN RW (Stundensumme mm) EINMAL laden und für mehrere Punkte auswerten.
    punkte: {name: (lat, lon)} -> ({name: mm/h}, ok). Rückwärtstest: lokale Zellen (01.09.2024,
    13,5 mm/h) sehen nur das Radar, deshalb jetzt für alle Nah-Punkte statt nur Sünzhausen."""
    url = "https://opendata.dwd.de/weather/radar/radolan/rw/"
    werte = {n: 0.0 for n in punkte}
    try:
        import h5py
        from pyproj import Proj
        r = requests.get(url, timeout=15)
        r.raise_for_status()
        dateien = sorted(re.findall(r'href="([^"]+\.hdf5)"', r.text), reverse=True)
        if not dateien:
            return werte, False
        fr = requests.get(url + dateien[0], timeout=45)
        fr.raise_for_status()
        with h5py.File(io.BytesIO(fr.content), 'r') as hdf:
            data = hdf['dataset1/data1/data'][()]
            what, where = hdf['dataset1/data1/what'].attrs, hdf['where'].attrs
            # Aktualität prüfen (ODIM: /what date+time), falls vorhanden
            try:
                w0 = hdf['what'].attrs
                _s = lambda v: v.decode() if isinstance(v, bytes) else str(v)
                ts = datetime.strptime(_s(w0['date']) + _s(w0['time'])[:4], "%Y%m%d%H%M")
                if (datetime.utcnow() - ts).total_seconds() > RADAR_MAX_ALTER_MIN * 60:
                    _LOGGER.warning("Radarbild veraltet (%s UTC)", ts)
                    return werte, False
            except Exception:
                pass
            gain, offset = what.get('gain', 0.1), what.get('offset', 0.0)
            nodata, undetect = int(what.get('nodata', 65535)), int(what.get('undetect', 0))
            pd_ = where.get('projdef')
            proj = Proj(pd_.decode('utf-8') if isinstance(pd_, bytes) else pd_)
            xscale, yscale = where.get('xscale', 1000.0), where.get('yscale', 1000.0)
            ul_x, ul_y = proj(where.get('UL_lon', 1.0), where.get('UL_lat', 56.0))
            ysize, xsize = data.shape
            for name, (lat, lon) in punkte.items():
                x, y = proj(lon, lat)
                col, row = int((x - ul_x) / xscale), int((ul_y - y) / yscale)
                if 0 <= row < ysize and 0 <= col < xsize:
                    patch = data[max(0, row-1):row+2, max(0, col-1):col+2]
                    ok = (patch != nodata) & (patch != undetect) & (patch > 0)
                    if ok.any():
                        werte[name] = round(float(np.max(patch[ok]) * gain + offset), 1)
        return werte, True
    except Exception as e:
        _LOGGER.error(f"Radar Fehler: {e}")
        return werte, False

WBI_URL = ("https://opendata." + "dwd.de/climate_environment/CDC/derived_germany/fire_danger_index/woodland/forecast/recent/"
           "derived_germany_fire_danger_index_woodland_forecast_recent_{st}_v2-3--0.csv.gz")
WBI_STATION = "5404"  # Weihenstephan-Dürnast

def _wbi_heute(text, heute):
    """DWD-CSV (StationsID;Termin;wbi_0..wbi_6, wbi_0 = Ausgabetag) -> Stufe 1-5 für heute, sonst None.
    Nimmt den neuesten Lauf; ist er n Tage alt, gilt wbi_n (außerhalb der Saison: None)."""
    kopf, best = None, None
    for zeile in text.splitlines():
        teile = [t.strip() for t in zeile.split(";")]
        if kopf is None:
            kopf = [t.lower() for t in teile]
            continue
        if len(teile) != len(kopf):
            continue
        z = dict(zip(kopf, teile))
        datum = re.sub(r"\D", "", z.get("termin", z.get("datum", "")))[:8]
        if len(datum) == 8 and datum <= heute and (best is None or datum > best[0]):
            best = (datum, z)
    if not best:
        return None
    n = (datetime.strptime(heute, "%Y%m%d") - datetime.strptime(best[0], "%Y%m%d")).days
    try:
        v = float(best[1].get(f"wbi_{n}", best[1].get("wbi", "") if n == 0 else "").replace(",", "."))
        return int(round(v)) if 1 <= v <= 5 else None
    except ValueError:
        return None

def _get_dwd_waldbrand(lat=None, lon=None):
    """v2.9.0: Amtlicher DWD-Waldbrandgefahrenindex (Stufe 1-5) für heute an der Station Weihenstephan,
    DWD Open Data, 3 h Zwischenspeicher. Fehler -> None (dann gilt nur die eigene Stufe)."""
    import gzip
    cf = "/config/.storage/unwetter_ki_wbi_cache.json"
    c = _lade_json(cf, {})
    heute = datetime.now().strftime("%Y%m%d")
    if time.time() - c.get("ts", 0) < 10800 and c.get("tag") == heute:
        return c.get("stufe")
    stufe = None
    try:
        r = requests.get(WBI_URL.format(st=WBI_STATION), timeout=15)
        r.raise_for_status()
        stufe = _wbi_heute(gzip.decompress(r.content).decode("utf-8", "replace"), heute)
    except Exception as err:
        _LOGGER.debug("DWD-Waldbrandindex: %s", err)
    _atomic_json_write(cf, {"ts": time.time(), "tag": heute, "stufe": stufe})
    return stufe

def _get_hydro_und_umkreis(lat, lon):
    cf = "/config/.storage/unwetter_ki_hydro_cache.json"
    try:
        c = json.load(open(cf, encoding="utf-8"))
        if time.time() - c.get("ts", 0) < 900: return c["pegel"], c["umkreis"]
    except Exception: pass
    pegel, stationen = {}, [("Moosach (Freising)", "freising-16518502", 40, 130), ("Glonn (Hohenkammer)", "hohenkammer-16686008", 35, 150), ("Amper (Inkofen)", "inkofen-16607001", 50, 220), ("Isar (Freising)", "freising-16006500", 15, 230)]
    hnd_base = "https://www." + "hnd.bayern." + "de/pegel/isar/"
    for label, slug, p_min, p_max in stationen:
        try:
            html = requests.get(f"{hnd_base}{slug}/tabelle?methode=wasserstand", timeout=8).text
            vals = [float(re.sub(r"<[^>]+>", "", b).strip().replace(",", ".")) for _, b in re.findall(r"<tr[^>]*>\s*<td[^>]*>(.*?)</td>\s*<td[^>]*>(.*?)</td>", html, re.S) if re.match(r"^\d+(?:[.,]\d+)?$", re.sub(r"<[^>]+>", "", b).strip())]
            if vals:
                w0, w1 = vals[0], vals[min(3, len(vals)-1)]
                diff = round(w0 - w1, 1)
                pegel[label] = {"cm": w0, "min_cm": p_min, "max_cm": p_max, "trend": "steigend" if diff >= 3 else ("fallend" if diff <= -3 else "stabil"), "diff_cm": diff}
        except Exception: pass
    umkreis, bs_a = [], "https://api." + "brightsky." + "dev/alerts"
    for n_name, dlat, dlon in [("Dachau", 0.0, -0.25), ("Pfaffenhofen", 0.18, -0.15), ("Erding", -0.10, 0.22), ("Landshut", 0.15, 0.35), ("München-Nord", -0.18, -0.05)]:
        try:
            al = requests.get(bs_a, params={"lat": round(lat+dlat, 3), "lon": round(lon+dlon, 3)}, timeout=6).json().get("alerts", [])
            for a in al:
                ev = a.get("event_de", "")
                if ev and f"{n_name}: {ev}" not in umkreis: umkreis.append(f"{n_name}: {ev}")
        except Exception: pass
    _atomic_json_write(cf, {"ts": time.time(), "pegel": pegel, "umkreis": umkreis})
    return pegel, umkreis

def _berechne_ki_daten(cfg_entry, settings_ref):
    # FIX K2: settings_ref = Original-Dict aus hass.data (Basiswerte). Die Kopie "settings"
    # bekommt die KI-Justage und wird NIE gespeichert, sonst wandern die Schwellen bei jedem Neustart.
    settings = dict(settings_ref)
    lat, lon = cfg_entry[CONF_LAT], cfg_entry[CONF_LON]
    
    # --- KI-JUSTAGE LADEN (Mit individuellen Sperren) ---
    try:
        with open("/config/.storage/unwetter_ki_ki_justage.json") as f:
            ki_data = json.load(f)
            
        # Mapping: Welcher Schalter sperrt welchen Wert?
        locks = {
            "boden_schwelle": settings.get("lock_boden_schwelle", False),
            "boden_trocken": settings.get("lock_boden_trocken", False),
            "regen_hinweis": settings.get("lock_regen_hinweis", False),
            "regen_1h_alarm": settings.get("lock_regen_1h", False),
            "regen_alarm": settings.get("lock_regen_3h", False),
            "sturm_hinweis": settings.get("lock_sturm_hinweis", False),
            "sturm_alarm": settings.get("lock_sturm_alarm", False)
        }
        
        # Wir überschreiben nur die Werte, die NICHT gesperrt sind
        for key, is_locked in locks.items():
            if not is_locked:
                settings[key] = ki_data.get(f"{key}_ki", settings[key])
                
    except Exception as e:
        _LOGGER.error(f"Fehler beim Laden der KI-Justage: {e}")
    d = cfg_entry[CONF_RADIUS_KM] / 111.0
    forecast_7d = []
    punkte = _messpunkte(cfg_entry[CONF_ORT], lat, lon)
    url_met = "https://api.open-meteo.com/v1/forecast"
    url_dwd = f"https://api.brightsky.dev/alerts?lat={lat}&lon={lon}"

    orte_erg, chart_24h, mod_detail, forecast_5d = {}, {"labels": [], "regen": {}, "boden": {}}, {"icon_d2": 0.0, "ecmwf_ifs025": 0.0, "gfs_seamless": 0.0}, []
    max_risiko, max_r3h, max_saett, max_trend, max_dauer, max_boeen, max_cape, max_eps_prob = 0.0, 0.0, 0, 0, 0, 0.0, 0.0, 0
    agrar = {"temp": 0.0, "temp_min": 0.0, "uv": 0.0, "wind_kmh": 0.0, "wind_dir": "W", "verdunstung": 0.0, "taupunkt": 0.0, "frost": False, "spritzwetter": "Gut"}

    # FIX K3: Variablen, die sonst nur im Sünzhausen-Durchlauf entstehen, vorbelegen (Punkt darf ausfallen)
    mos_data = {"bias": {}, "treffer_quote": {}}
    # FIX K4: live_data/radar_ok/Heimwerte vor der Schleife anlegen (Brightsky liefert kein "current")
    live_data = {}
    # Radar einmal für alle Nah-Punkte (Fernring nur Modelle)
    # v2.8.0: DWD-Radar RV über Bright Sky (alle 5 min + Vorschau 2 h), Rückfall auf RW-Stundenprodukt
    ausreisser = []
    nah = {n: ll for n, ll in punkte.items() if not n.startswith("Fern")}
    radar_mm, radar_ok, radar_vorschau = waechter.radar_brightsky(nah)
    radar_quelle = "DWD-Radar RV (5 Minuten, Bright Sky)"
    if not radar_ok:
        radar_mm, radar_ok = _get_radar_punkte(nah)
        radar_vorschau, radar_quelle = {}, "DWD-Radar RW (stündlich)"
    radar_mm = {n: (waechter.begrenze(v, "regen", ausreisser, f"Radar {n}") or 0.0) for n, v in radar_mm.items()}
    # v2.8.0: Modellgewichte aus Treffsicherheit gegen die DWD-Station (Schalter "Wächter-KI gewichtet Wettermodelle")
    wg = waechter.lade_gewichte() if settings.get("waechter_gewichte", True) else {}
    if (wg.get("anteil_messung_pct") or 0) > 0:
        settings["gewicht_icon"], settings["gewicht_ecmwf"], settings["gewicht_gfs"] = (wg["gewichte"][m] for m in waechter.MODELLE)
    arch_serien, arch_idx, heim_feat = None, 0, {}
    boeen_reihen = []  # (Zeiten, Böen) der nahen Punkte für den Zeitraum amtlicher Sturmwarnungen
    modell_status = {m: "ausfall" for m in waechter.MODELLE}
    schnee = eisregen = False
    home_press_now, home_press_3h, home_wind_now = 1013.0, 1013.0, 0.0
    jetzt = pd.Timestamp.now().floor("h")
    # v2.9.2 (Testplan M1): nach 2 gescheiterten Open-Meteo-Abrufen Rest direkt über Bright Sky,
    # sonst dauert ein Lauf bei langsamem Open-Meteo bis 12 min (länger als der 10-Minuten-Takt)
    om_fehler = 0
    # v2.9.7: Bright Sky kennt keine Bodenfeuchte -> letzten bekannten Wert je Punkt weiterführen (vorher 0 % Boden)
    boden_cache, ersatz = _lade_json(BODEN_CACHE, {}), set()
    boden_ref = None  # Bodenfeuchte des ersten Punkts mit normalem Boden (in der Regel der Heimatpunkt), gilt für Moor-Punkte
    for name, (plat, plon) in punkte.items():
        # FIX K3: Open-Meteo -> Brightsky-Fallback -> Punkt überspringen; kein Abbruch des ganzen Laufs
        om_ok = om_fehler < 2
        # v2.9.7: 14 Tage Rückblick am Heimatpunkt; mit 2 Tagen kam "trocken_tage" nie über 2 -> Verkrustungs-Regel (ab 5 Tagen)
        # und Trockenheit im Waldbrand-Index waren wirkungslos
        rueck = 14 if name == cfg_entry[CONF_ORT] else 2
        res = (_get_json(url_met, params={"latitude": plat, "longitude": plon, "past_days": rueck, "forecast_days": 7, "hourly": "temperature_2m,dew_point_2m,precipitation,soil_moisture_0_to_7cm,soil_moisture_7_to_28cm,wind_speed_10m,wind_direction_10m,wind_gusts_10m,cape,uv_index,et0_fao_evapotranspiration,precipitation_probability,relative_humidity_2m,pressure_msl,sunshine_duration,snowfall,weather_code", "timezone": "Europe/Berlin", "current": "temperature_2m,precipitation,pressure_msl,wind_speed_10m,wind_gusts_10m"}, timeout=20)) if om_ok else {}
        if om_ok and not res.get("hourly", {}).get("time"): om_fehler += 1
        if not res.get("hourly", {}).get("time"):
            bs = _get_json("https://api." + "brightsky." + f"dev/weather?lat={plat}&lon={plon}&date={(datetime.now()-timedelta(days=rueck)).strftime('%Y-%m-%d')}&last_date={(datetime.now()+timedelta(days=5)).strftime('%Y-%m-%d')}&tz=Europe/Berlin", timeout=20).get("weather") or []
            if not bs:
                _LOGGER.warning("Punkt %s übersprungen: Open-Meteo und Brightsky nicht erreichbar", name)
                continue
            res = {"hourly": {"time": [x["timestamp"][:16] for x in bs], "temperature_2m": [x.get("temperature") for x in bs], "dew_point_2m": [x.get("dew_point") for x in bs], "precipitation": [x.get("precipitation") for x in bs], "wind_speed_10m": [x.get("wind_speed") for x in bs], "wind_direction_10m": [x.get("wind_direction") for x in bs], "wind_gusts_10m": [x.get("wind_gust_speed") for x in bs], "relative_humidity_2m": [x.get("relative_humidity") for x in bs], "pressure_msl": [x.get("pressure_msl") for x in bs], "sunshine_duration": [(x.get("sunshine") or 0)*60 for x in bs]}}
            ersatz.add(name)
            bc = boden_cache.get(name) or {}
            if time.time() - bc.get("ts", 0) < BODEN_CACHE_MAX_H * 3600:
                res["hourly"].update({"soil_moisture_0_to_7cm": [bc["b1"]] * len(bs), "soil_moisture_7_to_28cm": [bc["b2"]] * len(bs)})
        h = res["hourly"]
        
        # --- LIVE DATEN & RADAR ABRUFEN ---
        if name == cfg_entry[CONF_ORT]:
            live_data = dict(res.get("current") or {})
            radar_rain = radar_mm.get(name, 0.0)
            if radar_rain > 0.1:
                live_data["precipitation"] = radar_rain
                
        t = pd.to_datetime(h["time"])
        # Nur exakter Name: vorher füllte "precipitation_probability" (%) Lücken in "precipitation" (mm)
        col = lambda k: pd.to_numeric(pd.Series(h[k]), errors="coerce").ffill().bfill().fillna(0) if k in h else pd.Series([0.0]*len(t))
        p, b1, b2, temp, dew = _modell_grenze(col("precipitation"), "regen", ausreisser, f"Modellregen {name}"), col("soil_moisture_0_to_7cm"), col("soil_moisture_7_to_28cm"), col("temperature_2m"), col("dew_point_2m")
        w_spd, w_dir, w_gst, cape, uv, et0 = col("wind_speed_10m"), col("wind_direction_10m"), col("wind_gusts_10m"), col("cape"), col("uv_index"), col("et0_fao_evapotranspiration")

        # FIX K3: Modell-/Ensemble-Abruf darf fehlen -> Fallback auf Hauptserie p bzw. eps_prob = 0
        m_res = (_get_json(url_met, params={"latitude": plat, "longitude": plon, "past_days": 2, "forecast_days": 7, "models": "icon_d2,ecmwf_ifs025,gfs_seamless", "hourly": "precipitation", "timezone": "Europe/Berlin"}).get("hourly", {})) if om_fehler < 2 else {}
        # Ensemble (ICON-D2-EPS, 20 Läufe) gibt es nur über die Ensemble-API; nur für den Heimatpunkt (spart Abrufe)
        eps_res = (_get_json("https://" + "ensemble-api." + "open-meteo.com/v1/ensemble", params={"latitude": plat, "longitude": plon, "forecast_days": 2, "models": "icon_d2", "hourly": "precipitation", "timezone": "Europe/Berlin"}).get("hourly", {}) if name == cfg_entry[CONF_ORT] else {}) if om_fehler < 2 else {}
        w_gst = _modell_grenze(w_gst, "boeen", ausreisser, f"Modellböen {name}")
        p_icon = _modell_grenze(_ausrichten(m_res, "precipitation_icon_d2", t, p), "regen", ausreisser, f"ICON {name}")
        p_ecmwf = _modell_grenze(_ausrichten(m_res, "precipitation_ecmwf_ifs025", t, p), "regen", ausreisser, f"ECMWF {name}")
        p_gfs = _modell_grenze(_ausrichten(m_res, "precipitation_gfs_seamless", t, p), "regen", ausreisser, f"GFS {name}")
        jetzt = pd.Timestamp.now().floor("h")
        idx_now = list(t == jetzt).index(True) if (t == jetzt).any() else min(rueck * 24, len(t) - 1)
        dauer = 0
        for i in range(idx_now, -1, -1):
            if p.iloc[i] >= 0.2: dauer += 1
            else: break

        # v3.0.0: Moorboden sagt nichts über die Hänge am Ort. Einmal erkannt, gilt der Punkt dauerhaft als Moor (auch wenn er im Sommer trockener ist)
        moor = bool((boden_cache.get(name) or {}).get("moor")) or max(float(b1.max()), float(b2.max())) > MOOR_M3
        if moor and boden_ref:
            b1, b2 = (pd.Series(r.reindex(t).ffill().bfill().values) for r in boden_ref)
        elif not moor and boden_ref is None and float(b1.iloc[idx_now]) > 0:
            boden_ref = (pd.Series(b1.values, index=t), pd.Series(b2.values, index=t))
        if name not in ersatz and "soil_moisture_0_to_7cm" in h and float(b1.iloc[idx_now]) > 0:
            boden_cache[name] = {"ts": time.time(), "b1": float(b1.iloc[idx_now]), "b2": float(b2.iloc[idx_now]), **({"moor": True} if moor else {})}
        saett = _boden_pct(b1.iloc[idx_now])
        trend = saett - _boden_pct(b1.iloc[max(0, idx_now-3)])
        m_werte = {"icon_d2": round(float(p_icon.iloc[idx_now:idx_now+3].sum()), 1), "ecmwf_ifs025": round(float(p_ecmwf.iloc[idx_now:idx_now+3].sum()), 1), "gfs_seamless": round(float(p_gfs.iloc[idx_now:idx_now+3].sum()), 1)}
        eps_m = [k for k in eps_res.keys() if k == "precipitation" or k.startswith("precipitation_member")]
        eps_prob = 0
        if eps_m and idx_now < len(t):
            r_3h_eps = []
            leer = pd.Series([float("nan")] * len(t))
            for m in eps_m:
                p_m = _ausrichten(eps_res, m, t, leer)
                if p_m.iloc[idx_now:idx_now+3].isna().all(): continue
                r_3h_eps.append(float(p_m.iloc[idx_now:idx_now+3].fillna(0).sum()))
            if not r_3h_eps: eps_m = []
        if eps_m and idx_now < len(t):
            eps_prob = round((sum(1 for x in r_3h_eps if x >= 0.5) / len(r_3h_eps)) * 100)
            max_eps_prob = max(max_eps_prob, eps_prob)

        chart_24h["regen"][name] = [round(float(x), 1) for x in p.iloc[max(0, idx_now-11):idx_now+13]]
        chart_24h["boden"][name] = [_boden_pct(x) for x in b1.iloc[max(0, idx_now-11):idx_now+13]]

        if name == cfg_entry[CONF_ORT]:
            mod_detail = m_werte
            modell_status = _modell_status(m_res, jetzt)
            arch_serien, arch_idx = {"t": t, "icon_d2": p_icon, "ecmwf_ifs025": p_ecmwf, "gfs_seamless": p_gfs, "temp": temp, "boeen": w_gst, "druck": col("pressure_msl")}, idx_now
            # FIX K4 (+M5): Druck/Wind von Sünzhausen merken statt col/idx_now der letzten Schleifenrunde
            _pr, _ws = col("pressure_msl"), col("wind_speed_10m")
            home_press_now, home_press_3h, home_wind_now = float(_pr.iloc[idx_now]), float(_pr.iloc[max(0, idx_now-3)]), float(_ws.iloc[idx_now])
            chart_24h["labels"] = [x.strftime("%H:%M") for x in t[max(0, idx_now-11):idx_now+13]]
            t_now, t_min24 = float(temp.iloc[idx_now]), float(temp.iloc[idx_now:idx_now+24].min())
            w_now, uv_max = float(w_spd.iloc[idx_now]), float(uv.iloc[idx_now:idx_now+24].max())
            agrar = {
                "temp": round(t_now, 1), "temp_min": round(t_min24, 1), "uv": round(uv_max, 1),
                "wind_kmh": round(w_now, 1), "wind_dir": _wind_dir(float(w_dir.iloc[idx_now])),
                "verdunstung": round(float(et0.iloc[idx_now:idx_now+24].sum()), 1), "taupunkt": round(float(dew.iloc[idx_now]), 1), "luftfeuchte": round(float(col("relative_humidity_2m").iloc[idx_now])), "regen_prob_3h": round(float(col("precipitation_probability").iloc[idx_now:idx_now+3].max())),
                "frost": t_min24 <= 1.5, "spritzwetter": "Ungünstig (Wind/Regen/Frost)" if (w_now > settings["spritz_wind"] or p.iloc[idx_now:idx_now+3].sum() > 0.5 or t_now < 5) else "Optimal (Befahrbar)",
                "front_regen_6h": round(float(p.iloc[idx_now+3:idx_now+6].sum()), 1), "boden_aufnahme": "Eingeschränkt (Frost)" if t_now <= 0 else ("Kritisch (kaum Aufnahme)" if saett >= 85 else ("Mäßig (teilgesättigt)" if saett >= 65 else "Gut (aufnahmefähig)")),
                "erosions_risiko": "Hoch" if (float(p.iloc[idx_now:idx_now+6].max()) >= 8.0 or (saett >= 80 and float(p.iloc[idx_now:idx_now+6].max()) >= 4.0)) else ("Mittel" if float(p.iloc[idx_now:idx_now+6].max()) >= 2.5 else "Gering"),
                "trocken_tage": next((d_i for d_i in range(0, idx_now//24 + 1) if float(p.iloc[max(0, idx_now-(d_i+1)*24):max(1, idx_now-d_i*24)].sum()) >= 0.5), idx_now//24)
            }
            # Niederschlagsart der nächsten 3 h: Schneefall in cm, 0,7 cm = 1 mm Wasser; Wettercodes 56/57/66/67 = gefrierender Regen
            p3 = float(p.iloc[idx_now:idx_now+3].sum())
            schnee = "snowfall" in h and p3 > 0 and float(col("snowfall").iloc[idx_now:idx_now+3].sum()) / 0.7 >= 0.7 * p3
            eisregen = bool(col("weather_code").iloc[idx_now:idx_now+3].isin([56, 57, 66, 67]).any())
            try: mos_data = json.load(open("/config/.storage/unwetter_ki_mos.json", encoding="utf-8"))
            except Exception: mos_data = {"bias": {}, "treffer_quote": {}}
            # v3.0.0: ohne genug Stationsmessungen Faktor 1,0. Der Wert der alten Schätzung (Modell gegen Modell) lag bei 1,5
            mos_data = {**mos_data, "bias": {m: 1.0 for m in waechter.MODELLE}}
            if (wg.get("anteil_messung_pct") or 0) > 0:
                mos_data = {**mos_data, "bias": wg["bias"], "modell_gewichte": wg["gewichte"], "quelle": "DWD-Station Weihenstephan"}
            press_all, rh_all, pprob_all = col("pressure_msl"), col("relative_humidity_2m"), col("precipitation_probability")
            sun = col("sunshine_duration")
            # Kalendertage (00-24 Uhr) statt rollender 24-h-Blöcke ab der aktuellen Stunde
            # (über Datumsvergleich, damit Sommer-/Winterzeit-Tage mit 23/25 h stimmen)
            tage = t.normalize(); tag0 = tage[idx_now]
            for day_i in range(7):
                sel = (tage == tag0 + pd.Timedelta(days=day_i)).nonzero()[0]
                s_i, e_i = (int(sel[0]), int(sel[-1]) + 1) if len(sel) else (len(t), len(t) + 1)
                if len(sel) >= 23 and e_i <= len(t):
                    b_ic, b_ec, b_gf = mos_data.get("bias", {}).get("icon_d2", 1.0), mos_data.get("bias", {}).get("ecmwf_ifs025", 1.0), mos_data.get("bias", {}).get("gfs_seamless", 1.0)
                    r_ic, r_ec, r_gf = float(p_icon.iloc[s_i:e_i].sum()) * b_ic, float(p_ecmwf.iloc[s_i:e_i].sum()) * b_ec, float(p_gfs.iloc[s_i:e_i].sum()) * b_gf
                    w_ic, w_ec, w_gf = settings.get("gewicht_icon",70), settings.get("gewicht_ecmwf",20), settings.get("gewicht_gfs",10); w_s = max(1.0, w_ic + w_ec + w_gf); r_ki = round((w_ic*r_ic + w_ec*r_ec + w_gf*r_gf)/w_s, 1)
                    diff = max(r_ic, r_ec, r_gf) - min(r_ic, r_ec, r_gf)
                    konf = "Hoch" if diff < 4.0 else ("Mittel" if diff < 10.0 else "Unsicher")
                    q_avg = sum(mos_data.get("treffer_quote", {}).values()) / max(1, len(mos_data.get("treffer_quote", {}))) if mos_data.get("treffer_quote") else 88.0
                    balken = 4 if (diff < 3.5 and q_avg >= 85 and day_i <= 2) else (3 if (diff < 8.0 and day_i <= 4) else (2 if diff < 15.0 else 1))
                    hr_list = [{"time": t[h_i].strftime("%H:%M"), "temp": round(float(temp.iloc[h_i]), 1), "dew": round(float(dew.iloc[h_i]), 1), "humidity": round(float(rh_all.iloc[h_i])), "precip": round(float(p.iloc[h_i]), 1), "precip_prob": round(float(pprob_all.iloc[h_i])), "wind": round(float(w_spd.iloc[h_i]), 1), "gusts": round(float(w_gst.iloc[h_i]), 1), "wind_dir": _wind_dir(float(w_dir.iloc[h_i])), "pressure": round(float(press_all.iloc[h_i]), 1)} for h_i in range(s_i, e_i)]
                    item = {"tag": t[s_i].strftime("%a %d.%m."), "datum_iso": t[s_i].strftime("%Y-%m-%d"), "t_min": round(float(temp.iloc[s_i:e_i].min()), 1), "t_max": round(float(temp.iloc[s_i:e_i].max()), 1), "regen_ki": r_ki, "konfidenz": konf, "treffsicherheit_balken": balken, "boeen": round(float(w_gst.iloc[s_i:e_i].max()), 0), "wind_max": round(float(w_spd.iloc[s_i:e_i].max()), 0), "wind_dir": _wind_dir(float(w_dir.iloc[s_i:e_i].median())), "sonne_std": round(float(sun.iloc[s_i:e_i].sum()) / 3600.0, 1), "druck_hpa": round(float(press_all.iloc[s_i:e_i].mean()), 1), "uv_max": round(float(uv.iloc[s_i:e_i].max()), 1), "verdunstung": round(float(et0.iloc[s_i:e_i].sum()), 1), "boden_prozent": _boden_pct(b1.iloc[s_i:e_i].mean()), "hourly": hr_list}
                    forecast_7d.append(item)
                    if day_i < 5: forecast_5d.append({k: v for k, v in item.items() if k != "hourly"})

        vals = list(m_werte.values())
        r3h = max(vals) if "Vorsichtig" in settings["strategie"] else (sorted(vals)[1] if "Konservativ" in settings["strategie"] else round((settings.get("gewicht_icon",70)*m_werte["icon_d2"] + settings.get("gewicht_ecmwf",20)*m_werte["ecmwf_ifs025"] + settings.get("gewicht_gfs",10)*m_werte["gfs_seamless"]) / max(1.0, settings.get("gewicht_icon",70)+settings.get("gewicht_ecmwf",20)+settings.get("gewicht_gfs",10)), 1))
        # --- LIVE-MODELL AUS model.json LADEN ---
        sc = [0.0, 0.0]
        try:
            model_path = daten_pfad("model.json")  # FIX K5
            if os.path.exists(model_path):
                with open(model_path) as f:
                    m = json.load(f)
                
                # Für die Live-Vorhersage berechnen wir die Maximalwerte der nächsten 24 Stunden
                p_icon_24h = p_icon.iloc[idx_now:idx_now+24]
                p_ecmwf_24h = p_ecmwf.iloc[idx_now:idx_now+24]
                p_gfs_24h = p_gfs.iloc[idx_now:idx_now+24]
                
                if len(p_icon_24h) > 0:
                    forecast_max_24h = pd.concat([p_icon_24h, p_ecmwf_24h, p_gfs_24h], axis=1).max(axis=1)
                else:
                    forecast_max_24h = pd.Series([0.0]*24)
                
                rain_1h_max = float(forecast_max_24h.max()) if len(forecast_max_24h) > 0 else 0.0
                rain_3h_max = float(forecast_max_24h.rolling(3).sum().max()) if len(forecast_max_24h) >= 3 else rain_1h_max * 3
                rain_6h_max = float(forecast_max_24h.rolling(6).sum().max()) if len(forecast_max_24h) >= 6 else rain_1h_max * 6
                
                sm_0 = float(b1.iloc[idx_now])
                sm_7 = float(b2.iloc[idx_now])
                runoff = rain_3h_max * sm_0
                
                press = col("pressure_msl")
                gust_24h = float(w_gst.iloc[idx_now:idx_now+24].max()) if len(w_gst) > idx_now else 0.0
                p_slice = press.iloc[max(0, idx_now-3):idx_now+24]
                p_drop = float((p_slice.shift(3) - p_slice).clip(lower=0).max()) if len(p_slice) >= 4 else 0.0
                try:
                    log_live_observation(t[idx_now].strftime("%Y-%m-%dT%H:00"), name, float(p.iloc[idx_now]), sm_0, sm_7, float(p_icon.iloc[idx_now]), float(p_ecmwf.iloc[idx_now]), float(p_gfs.iloc[idx_now]), float(w_gst.iloc[idx_now]), float(press.iloc[idx_now]))
                except Exception: pass
                feat_map = {"rain_1h": rain_1h_max, "rain_3h": rain_3h_max, "rain_6h": rain_6h_max, "rain_24h": float(forecast_max_24h.sum()), "soil_moisture_0": sm_0, "soil_moisture_7": sm_7, "runoff_index": runoff, "wind_gusts_max": gust_24h, "pressure_drop_3h": p_drop}
                if name == cfg_entry[CONF_ORT]: heim_feat = dict(feat_map)
                features = [feat_map.get(k, 0.0) for k in m.get("features", ["rain_1h", "rain_3h", "rain_6h", "soil_moisture_0", "soil_moisture_7", "runoff_index"])]
                
                z = m["intercept"] + sum(c * (val - mean) / scale for val, mean, scale, c in zip(features, m["mean"], m["scale"], m["coef"]))
                prob = 1 / (1 + math.exp(-max(-500, min(500, z))))
                sc = [1.0 - prob, prob]
            else:
                sc = ki_modell.score([r3h/3.0, r3h, float(p.iloc[max(0, idx_now-48):idx_now].sum()), float(b1.iloc[idx_now]), float(b2.iloc[idx_now])])
        except Exception as e:
            _LOGGER.error(f"Fehler bei der Live-KI-Berechnung: {e}")
            sc = ki_modell.score([r3h/3.0, r3h, float(p.iloc[max(0, idx_now-48):idx_now].sum()), float(b1.iloc[idx_now]), float(b2.iloc[idx_now])])
            
        risiko = min(100.0, round((sc[1] if isinstance(sc, list) else float(sc)) * 100 * (settings["empfindlichkeit"]/50.0), 1))
        # Dauerregen: größte 24-h-Summe im Fenster -23 h ... +24 h (gefallen + erwartet)
        r24 = round(float(p.iloc[max(0, idx_now-23):idx_now+25].rolling(24, min_periods=1).sum().max()), 1)
        boeen, c_max = float(w_gst[idx_now:idx_now+3].max()), float(cape.iloc[idx_now:idx_now+3].max())
        # FIX K1: CAPE-Maximum über alle Punkte übernehmen (vorher blieb max_cape immer 0 -> Hagel/Gewitter-Pfad tot)
        max_cape = max(max_cape, c_max)
        if not name.startswith("Fern"): boeen_reihen.append((t, w_gst))
        r1h_sek = round(max(float(p.iloc[idx_now:idx_now+3].max()), float(radar_mm.get(name, 0.0))), 1); r3h = max(r3h, r1h_sek); orte_erg[name] = {"regen_risiko_prozent": risiko, "regen_3h_mm": r3h, "regen_24h_mm": r24, "regen_1h_mm": r1h_sek, "regen_dauer_std": dauer, "bodensaettigung_prozent": saett, "boeen_kmh": round(boeen, 1)}
        # Alle Messkanäle des Punkts für die Web-Infostation (rein informativ, keine Logik hängt daran)
        _w = lambda s, n=1: round(float(s.iloc[idx_now]), n) if idx_now < len(s) else None
        orte_erg[name].update({"lat": plat, "lon": plon, "quelle": "Bright Sky (Ersatz)" if name in ersatz else "Open-Meteo",
            "temp_c": _w(temp), "taupunkt_c": _w(dew), "luftfeuchte_pct": _w(col("relative_humidity_2m"), 0), "druck_hpa": _w(col("pressure_msl")),
            "wind_kmh": _w(w_spd), "wind_dir": _wind_dir(float(w_dir.iloc[idx_now])), "boeen_jetzt_kmh": _w(w_gst), "cape": round(c_max),
            "regen_prob_pct": round(float(col("precipitation_probability").iloc[idx_now:idx_now+3].max())), "uv": _w(uv), "regen_jetzt_mm": _w(p),
            "boden_tief_pct": _boden_pct(b2.iloc[idx_now]), "moorboden": moor, "radar_mm_h": radar_mm.get(name), "modelle_3h_mm": m_werte, "ensemble_pct": eps_prob if eps_m else None})
    _atomic_json_write(BODEN_CACHE, boden_cache)
    # v2.9.7: fehlt nur der Heimatpunkt, Temperatur/Taupunkt der Nachbarpunkte nehmen (vorher 0 °C -> Glatteis-Alarm im Sommer)
    if orte_erg and cfg_entry[CONF_ORT] not in orte_erg:
        med = lambda k: round(float(np.median([v[k] for v in orte_erg.values() if v.get(k) is not None] or [10.0])), 1)
        agrar.update({"temp": med("temp_c"), "temp_min": med("temp_c"), "taupunkt": med("taupunkt_c")})
    # Datenlage für Entwarnungen: mindestens 5 Punkte mit vollständigen Daten
    daten_ok = len(orte_erg) - len(ersatz & set(orte_erg)) >= 5
    max_saett = max((v["bodensaettigung_prozent"] for v in orte_erg.values()), default=0)
    max_boeen = max((v["boeen_kmh"] for v in orte_erg.values()), default=0)
    # v2.9.0: gelernte Korrekturen (Vorhersage gegen Station); Böen nur nach oben
    sp_lern = sparten.lade(); sp_korr = sp_lern.get("korrektur") or {}
    max_boeen = round(max_boeen * max(1.0, sp_korr.get("boeen_faktor", 1.0)), 1)
    max_r3h = max((v["regen_3h_mm"] for v in orte_erg.values()), default=0)
    max_dauer = max((v["regen_dauer_std"] for v in orte_erg.values()), default=0)
    max_risiko = max((v["regen_risiko_prozent"] for v in orte_erg.values()), default=0)
    # v3.0.0: Messung schlägt Vorhersage. Misst die nahe DWD-Station mehr, als die Modelle sehen, zählt der Messwert
    station = _get_station()
    for k, art in (("temp", "temp"), ("taupunkt", "taupunkt"), ("druck", "druck"), ("boeen", "boeen"), ("wind", "wind"), ("regen_10min", "regen"), ("regen_60min", "regen")):
        if station.get(k) is not None:
            station[k] = waechter.begrenze(station[k], art, ausreisser, f"Station {k}")
    mess_boeen, mess_regen = _messung_frisch(station)
    max_boeen = max(max_boeen, mess_boeen)
    # v2.9.6: DWD-Glättewarnungen getrennt merken, der Filter unten hält sie aus der allgemeinen Warnliste heraus.
    # None = kein frischer Abruf (dann kein Eintrag im Lern-Abgleich)
    dwd_alle, dwd_zustand = _dwd_warnungen(url_dwd)
    dwd_glaette = any("GLÄTTE" in (e["headline"] + e["event"]).upper() for e in dwd_alle) if dwd_zustand == "ok" or dwd_alle else None
    dwd = []
    for e in dwd_alle:
        txt = (e["headline"] + e["event"]).upper()
        nur_wind = any(w in txt for w in ["WIND", "BÖEN", "BOEEN"]) and not any(w in txt for w in ["STURM", "ORKAN", "GEWITTER", "HAGEL", "REGEN"])
        if not any(x in e["headline"].upper() for x in ["NEBEL", "FROST", "GLÄTTE", "LEICHTEM SCHNEEFALL", "LEICHTER SCHNEEFALL"]) and not (nur_wind and max_boeen < settings["sturm_hinweis"]):
            dwd.append(e)
    west_r = max((orte_erg[k].get("regen_3h_mm", 0) for k in orte_erg if k != cfg_entry[CONF_ORT]), default=0)
    suenz_r = orte_erg.get(cfg_entry[CONF_ORT], {}).get("regen_3h_mm", 0)
    max_1h = max(max((float(orte_erg[k].get("regen_1h_mm", 0)) for k in orte_erg), default=0), mess_regen)
    # v2.8.0 Radar-Vorschau: Ist eine Regenzelle schon da (>= 5 mm/h), zählt die erwartete Stundensumme wie eine Messung.
    nc60 = max((float(v.get("naechste_60min_mm", 0)) for v in radar_vorschau.values()), default=0.0)
    if max(radar_mm.values(), default=0.0) >= 5.0:
        max_1h = max(max_1h, nc60)
    nc_gelb = nc60 >= 0.6 * settings["regen_1h_alarm"]
    # v3.0.0 (Michael 28.12.): DWD-Straßenstationen bis 15 km, vorerst nur Anzeige und Archiv. Ampel, Alarm und Lernen bleiben unberührt
    try: strassen = strasse.bewerte(strasse.hole(lat, lon), max(radar_mm.values(), default=0.0), settings["regen_1h_alarm"], settings["sturm_hinweis"])
    except Exception as err:  # eine reine Zusatzquelle darf den Lauf und damit den Alarm nie aufhalten
        _LOGGER.error("Straßenwetter: %s", err)
        strassen = strasse.bewerte([], 0.0, 0.0, 0.0)
    # Zugbahn: Zieht eine Regenzelle auf das Dorf zu? Gerechnet und archiviert wird immer, die Ampel ändert sie nur mit "zugbahn_alarm"
    zug = zugbahn.lauf(lat, lon, hoechstalter_s=240)
    zug_wirkt = bool(settings.get("zugbahn_alarm", False))
    zug_rot, zug_orange = zug_wirkt and zug["stufe"] == "ROT", zug_wirkt and zug["stufe"] == "ORANGE"
    # v2.9.1 (Testplan T14): künstliche Lage nur im Testmodus; Archive/Lernen bekommen sie nicht
    testmodus = bool(settings.get("testmodus", False))
    test_lage = settings.get("test_lage", "Keine") if testmodus else "Keine"
    if test_lage.startswith("Starkregen"):
        max_1h, max_r3h = max(max_1h, 30.0), max(max_r3h, 35.0)
    elif test_lage.startswith("Sturm"):
        max_boeen = max(max_boeen, 100.0)
    lage_kuenstlich = test_lage != "Keine"
    # v3.0.0 (Rückblick E3: 16 -> 10 unnötige ROT-Tage/Jahr, gleich viele Fluten erkannt): ROT nur durch Ort + Nahring (5 km),
    # der Fernring (15 km) kann höchstens GELB. Fehlen alle nahen Punkte, zählen ersatzweise alle.
    nah_erg = {k: v for k, v in orte_erg.items() if not k.startswith("Fern")} or orte_erg
    nah_max = lambda feld: max((float(v.get(feld) or 0) for v in nah_erg.values()), default=0.0)
    rot_1h, rot_r3h, rot_risiko = max(nah_max("regen_1h_mm"), mess_regen), nah_max("regen_3h_mm"), nah_max("regen_risiko_prozent")
    rot_boeen = max(round(nah_max("boeen_kmh") * max(1.0, sp_korr.get("boeen_faktor", 1.0)), 1), mess_boeen)
    if max(radar_mm.values(), default=0.0) >= 5.0: rot_1h = max(rot_1h, nc60)
    if test_lage.startswith("Starkregen"): rot_1h, rot_r3h = max_1h, max_r3h
    elif test_lage.startswith("Sturm"): rot_boeen = max_boeen
    t_akt, trock_d, front_6h = float(agrar.get("temp", 10)), int(agrar.get("trocken_tage", 0)), float(agrar.get("front_regen_6h", 0))
    auto_ki = "Aktiv" in settings.get("auto_ki", "Aktiv")
    voll = max_saett >= settings["boden_schwelle"]
    verkrustet = (max_saett <= settings["boden_trocken"]) and (trock_d >= 5)
    frost_boden = t_akt <= 0.0
    extrem_boden = voll or verkrustet or frost_boden
    eff_1h = 12.0 if (auto_ki and extrem_boden and settings["regen_1h_alarm"] > 12.0) else settings["regen_1h_alarm"]
    eff_3h = 18.0 if (auto_ki and extrem_boden and settings["regen_alarm"] > 18.0) else settings["regen_alarm"]
    # v2.9.7: "UNWETTER" allein zählte auch Unwetterwarnungen vor Schnee/Orkan als Sturzflut (Michael 17.12.: Schnee nur GELB)
    _wt = lambda x: (x.get("event", "") + " " + x.get("headline", "")).upper()
    # v3.0.0 (Michael 26.12.): Gewitter ohne Starkregen und einfache STURMBÖEN (ab 65 km/h) sind nur noch GELB (über len(dwd) > 0)
    regen_warnung = lambda x: any(w in _wt(x) for w in ["STARKREGEN", "DAUERREGEN"]) or ("TAUWETTER" in _wt(x) and "UNWETTERWARNUNG" in _wt(x))
    # Warnungen, die erst in Stunden beginnen, sind bis dahin ORANGE (Michael 31.12.), Vorabinformationen nur GELB
    dwd_akut = [x for x in dwd if not x["spaeter"]]
    dwd_stark = any(regen_warnung(x) for x in dwd_akut)
    # Michael 27.12.: amtliches Unwetter durch Regen bei aufnahmefähigem Boden bleibt GELB, die Gruppe bekommt eine leise Vorwarnung
    dwd_vorwarnung = next((x["headline"] for x in dwd_akut if x["unwetter"] and regen_warnung(x)), "")
    dwd_text = lambda *ws: next((_warnung_text(x) for x in dwd_akut if any(w in _wt(x) for w in ws)), "")
    dwd_sturm = any(any(w in _wt(x) for w in STURM_ROT) for x in dwd_akut)
    dwd_hagel = any(any(w in (x.get("event","")+x.get("headline","")).upper() for w in ["HAGEL","SCHWERES GEWITTER"]) for x in dwd_akut)
    # Michael 31.12.: Amtliche Warnung, die später ROT auslöst, zuerst als ORANGE mit einer leisen Nachricht ankündigen
    dwd_kommt = [(g, x) for x in dwd if x["spaeter"] and not x["vorab"] for g, an in (("FLUT", extrem_boden and regen_warnung(x)), ("HAGEL", any(w in _wt(x) for w in ("HAGEL", "SCHWERES GEWITTER"))),
                 ("STURM", any(w in _wt(x) for w in STURM_ROT)), ("GLATTEIS", any(w in _wt(x) for w in ("GLATTEIS", "EISREGEN")))) if an]
    gefahren_orange = list(dict.fromkeys([g for g, _ in dwd_kommt] + (["REGENZELLE"] if zug_orange else [])))
    # v3.0.1 (Michael 01.01.2027): ROT 3 h vor dem Sturm nannte nur die noch schwachen Böen der nächsten Stunden als Vorhersage.
    # Jetzt: alle Sturmwarnungen mit Stärke und Beginn, dazu die eigene Vorhersage für genau diesen Zeitraum
    sturm_warn = sorted((x for x in dwd if not x["vorab"] and any(w in _wt(x) for w in STURM_ROT)), key=lambda x: x.get("von_iso") or "")
    sturm_spitze = _boeen_im_zeitraum(boeen_reihen, sturm_warn, max(1.0, sp_korr.get("boeen_faktor", 1.0)))
    sturm_kommt = bool(sturm_warn) and all(x.get("ab") for x in sturm_warn)
    boeen_jetzt = max([float(v.get("boeen_jetzt_kmh") or 0) for v in nah_erg.values()] + [mess_boeen])
    sturm_grund = "DWD: " + " und ".join(dict.fromkeys(map(_warnung_text, sturm_warn))) + "."
    if sturm_kommt and orte_erg and boeen_jetzt < 45: sturm_grund += " Jetzt ist es noch ruhig, der Sturm kommt erst."
    if sturm_spitze is not None: sturm_grund += f" Eigene Vorhersage für diese Zeit: Böen bis etwa {sturm_spitze} km/h."
    sturm_kurz = ", ".join(([f"ab {_warnung_zeit(sturm_warn[0]['von_iso'])}"] if sturm_kommt else []) + ([f"laut DWD bis {max(x['kmh'][-1] for x in sturm_warn if x.get('kmh'))} km/h"] if any(x.get("kmh") for x in sturm_warn) else [])) or "DWD-Warnung"
    # Dauerregen-Regel (Rückwärtstest Dez 2023 verpasst): nur Nahbereich, nur bei vollem Boden
    max_r24 = max((orte_erg[k].get("regen_24h_mm", 0) for k in orte_erg if not k.startswith("Fern")), default=0)
    dauer_rot = voll and max_r24 >= settings.get("dauerregen_alarm", 45.0)
    dauer_gelb = voll and max_r24 >= settings.get("dauerregen_hinweis", 30.0)
    hang_flut = (rot_1h >= eff_1h) or (rot_r3h >= eff_3h) or (dwd_stark and extrem_boden) or dauer_rot
    sturm_alarm = rot_boeen >= settings["sturm_alarm"] or dwd_sturm
    hagel_alarm = (max_cape >= 1500 and (rot_r3h >= 3.0 or rot_1h >= 2.0)) or dwd_hagel
    # v2.9.5 (O4): alle akuten Gefahren für den passenden Handlungssatz auf der Webseite (alarm_typ nennt nur die wichtigste)
    gefahren_rot = [g for g, an in (("FLUT", hang_flut or zug_rot), ("HAGEL", hagel_alarm), ("STURM", sturm_alarm)) if an]
    alarm_typ = "FLUT" if hang_flut or zug_rot else ("HAGEL" if hagel_alarm else ("STURM" if sturm_alarm else "ALLGEMEIN"))
    nahe_grenze = (max_1h >= eff_1h * 0.8) or (max_r3h >= eff_3h * 0.8) or (max_saett >= settings["boden_schwelle"] - 5) or (max_boeen >= settings["sturm_alarm"] * 0.85)
    front_zieht_auf = (front_6h >= 6.0) or (west_r >= 8.0 and west_r > suenz_r + 2.5)
    ki_voralarm = nahe_grenze and front_zieht_auf
    rot = hang_flut or zug_rot or sturm_alarm or hagel_alarm or (rot_risiko >= 80 and (rot_r3h >= 8.0 or rot_1h >= 5.0))
    fern_alarm = not rot and ((max_1h >= eff_1h) or (max_r3h >= eff_3h) or (max_boeen >= settings["sturm_alarm"]) or (max_cape >= 1500 and (max_r3h >= 3.0 or max_1h >= 2.0)))
    gelb_gruende = [g for g, an in (("Unwetter im Umkreis", fern_alarm), ("Regen 3h", max_r3h >= settings["regen_hinweis"]), ("Regen 1h", max_1h >= 12.0), ("Dauerregen", dauer_gelb),
                                    ("Böen", max_boeen >= settings["sturm_hinweis"]), ("KI-Voralarm", ki_voralarm), ("KI-Risiko", max_risiko >= 70), ("DWD-Warnung", len(dwd) > 0), ("Radar-Vorschau", nc_gelb)) if an]
    gelb = bool(gelb_gruende)
    ampel = "ROT" if rot else ("GELB" if gelb else "GRUEN")
    titel = "AKUTE UNWETTERGEFAHR" if ampel == "ROT" else ("KI-VORALARM / AUFMERKSAMKEIT" if ampel == "GELB" else "LAGE RUHIG")
    guard_info = f" (KI-Guardrail aktiv: Schwelle auf {eff_1h}mm/h & {eff_3h}mm/3h gesenkt)" if (auto_ki and extrem_boden and (eff_1h < settings["regen_1h_alarm"] or eff_3h < settings["regen_alarm"])) else ""
    if hang_flut and verkrustet: begr = f"Sturzflut-Alarm: Ausgetrockneter Boden ({max_saett}%, {trock_d}d trocken) kann Starkregen ({rot_1h}mm/h, {rot_r3h}mm/3h) nicht aufnehmen!{guard_info}"
    elif hang_flut and rot_1h < eff_1h and rot_r3h < eff_3h and not dauer_rot: begr = f"DWD: {dwd_text('STARKREGEN', 'DAUERREGEN', 'TAUWETTER')}. Der Boden nimmt kaum noch Wasser auf ({max_saett}%{', gefroren' if frost_boden else ''}), Gefahr von Hangabfluss und vollen Gräben."
    elif hang_flut and frost_boden: begr = f"Sturzflut-Alarm: Gefrorener Boden ({t_akt}°C) leitet Regen ({rot_1h}mm/h, {rot_r3h}mm/3h) direkt ins Tal!{guard_info}"
    elif hang_flut and dauer_rot and rot_1h < eff_1h and rot_r3h < eff_3h: begr = f"Dauerregen-Flutalarm: {max_r24}mm in 24h auf gesättigten Boden ({max_saett}%) – Gräben, Bäche und Keller beobachten!"
    elif hang_flut: begr = f"Hangabfluss- & Flutalarm: {'Gesättigter Boden' if voll else 'Boden'} ({max_saett}%) + Starkregen ({rot_1h}mm/h, {rot_r3h}mm/3h).{guard_info}"
    elif zug_rot: begr = f"Starkregen-Alarm: {zug['text']} Eigene Rechnung und DWD-Radarvorschau sind sich einig." if zug["dwd"] else f"Starkregen-Alarm: {zug['text']}"
    elif hagel_alarm and max_cape < 1500: begr = f"DWD: {dwd_text('HAGEL', 'SCHWERES GEWITTER')}. Fahrzeuge und empfindliche Kulturen schützen."
    elif hagel_alarm: begr = f"Hagel- & Schwergewitter-Alarm: Hohe Gewitterenergie (CAPE {int(max_cape)}) im Anmarsch."
    elif sturm_alarm and rot_boeen < settings["sturm_alarm"]: begr = sturm_grund
    elif sturm_alarm and mess_boeen >= settings["sturm_alarm"]: begr = f"Sturm-Alarm: Die DWD-Station {station.get('name', '')} misst Böen bis {mess_boeen} km/h (Schwelle {settings['sturm_alarm']} km/h)."
    elif sturm_alarm: begr = f"Sturm-Alarm: Schwere Böen bis {rot_boeen} km/h erwartet (Schwelle {settings['sturm_alarm']} km/h)."
    elif rot: begr = f"KI-Unwetter-Warnung: Hohes ML-Risiko ({rot_risiko}%) bei {'gesättigtem ' if voll else ''}Boden ({max_saett}%) und einsetzendem Regen ({rot_1h}mm/h, {rot_r3h}mm/3h)."
    elif fern_alarm: begr = f"Unwetter im weiteren Umkreis (15 km): bis {max_1h}mm/h, {max_r3h}mm/3h, Böen {max_boeen}km/h. In {cfg_entry[CONF_ORT]} und im Umkreis von 5 km liegen die Werte unter den Alarmgrenzen."
    elif dauer_gelb and not ki_voralarm: begr = f"Dauerregen-Hinweis: {max_r24}mm in 24h bei vollem Boden ({max_saett}%). Pegel und Gräben im Blick behalten."
    elif ki_voralarm: begr = f"KI-Voralarm: Werte liegen knapp unter Grenzwert (Boden {max_saett}%, 1h {max_1h}mm, Böen {max_boeen}km/h) und es zieht eine weitere Front nach (+{front_6h}mm/6h, West {west_r}mm)."
    elif nc_gelb and not rot: begr = f"Radar-Vorschau: In der nächsten Stunde bis {nc60} mm Regen erwartet, eine Regenzelle zieht heran. Gräben und Keller im Blick behalten."
    elif gelb and dwd: begr = "Amtliche DWD-Warnung aktiv: " + dwd[0]["headline"] + (f" (ab {dwd[0]['ab']})" if dwd[0].get("ab") else "")
    elif gelb: begr = f"Beobachtung: Erhöhte Werte (Boden {max_saett}%, Regen {max_r3h}mm/3h, Böen {max_boeen}km/h" + (f", bis {max_r24}mm in 24h erwartet" if max_r24 >= 10 else "") + (f", KI-Risiko {max_risiko}%" if max_risiko >= 70 else "") + "). KI überwacht Frontenverlauf."
    else:
        b_status = "randvoll" if max_saett >= 80 else ("teilgesättigt" if max_saett >= 65 else "aufnahmefähig")
        begr = f"Alles im grünen Bereich: Boden bei {max_saett}% ({b_status}), Regen {max_1h}mm/h (3h: {max_r3h}mm), Böen {max_boeen}km/h."
    uv_v, tp_v, tmin_v = float(agrar.get("uv",0)), float(agrar.get("taupunkt",0)), float(agrar.get("temp_min",5))
    # v2.9.0: Temperatur-Korrektur nur in Richtung "vorsichtiger" (Glätte/Frost kälter, Hitze wärmer)
    t_gl, tmin_v, t_hz, _ = sparten.wende_temp_an(t_akt, tmin_v, t_akt, 0.0, {k: v for k, v in sp_korr.items() if k != "boeen_faktor"}, datetime.now().hour)
    # Michael 17.12.: ROT nur bei Glatteis/Eisregen, Schneefall (DWD) nur GELB
    dwd_gl = any(any(w in (x.get("event","")+x.get("headline","")).upper() for w in ["GLATTEIS","EISREGEN"]) for x in dwd_akut)
    dwd_schnee = any("SCHNEE" in (x.get("event","")+x.get("headline","")).upper() for x in dwd)
    dwd_glatt_gelb = dwd_schnee or bool(dwd_glaette)
    # Eigene Einschätzung ohne DWD: nur sie geht in den Lern-Abgleich, sonst vergleicht sich der DWD mit sich selbst
    # v3.0.0: Fällt überwiegend Schnee, bleibt es bei GELB (Michael 17.12.), vorher löste jeder kräftige Schneefall um 0 °C ROT aus.
    # Ohne einen einzigen Wetterpunkt steht die Temperatur auf dem Startwert 0 °C, dann keine eigene Einschätzung
    glatt_eigen = "GRUEN" if not orte_erg else "ROT" if (-1.5<=t_gl<=0.5 and (rot_1h>=1.5 or rot_r3h>=3.0) and (eisregen or not schnee)) else ("GELB" if (eisregen or tmin_v<=0.5 and (max_r3h>=0.2 or abs(t_gl-tp_v)<=1.2 or front_6h>=0.3)) else "GRUEN")
    glatt = "ROT" if (dwd_gl or glatt_eigen=="ROT") else ("GELB" if (dwd_glatt_gelb or glatt_eigen=="GELB") else "GRUEN")
    gl_txt = "Akute Glatteis-/Eisregengefahr" if glatt=="ROT" else (("Schneeglätte möglich (DWD)" if dwd_schnee else ("Glätte möglich (DWD-Warnung)" if dwd_glaette else "Reif- & Überfrierungsglätte möglich")) if glatt=="GELB" else "Kein Glatteisrisiko")
    uv_l = ("Extrem (11+)","ORANGE") if uv_v>=11 else (("Sehr hoch (8-10)","ORANGE") if uv_v>=8 else (("Hoch (6-7)","GELB") if uv_v>=6 else (("Mäßig (3-5)","GELB") if uv_v>=3 else ("Niedrig (0-2)","GRUEN"))))
    wb_p = (2 if trock_d>=10 else (1 if trock_d>=5 else 0)) + (2 if max_saett<=25 else (1 if max_saett<=40 else 0)) + (1 if t_hz>=27 else 0) + (1 if max_boeen>=35 else 0)
    # v2.9.0: gelernter Ausgleich gegen den DWD-Waldbrandindex; amtliche Stufe ist Untergrenze
    wb_dwd = _get_dwd_waldbrand(lat, lon) if jetzt.month in range(3, 11) else None
    wb_st = sparten.waldbrand_stufe(wb_p, (sp_lern.get("waldbrand") or {}).get("ausgleich", 0), wb_dwd)
    # Waldbrand/Hitze/UV nie ROT (kein Weckalarm), höchstens ORANGE = Vorwarnung (Michael 16.12.)
    wb_l = {5: ("Stufe 5 · Sehr hoch","ORANGE"), 4: ("Stufe 4 · Hoch","ORANGE"), 3: ("Stufe 3 · Mittel","GELB"), 2: ("Stufe 2 · Gering","GRUEN")}.get(wb_st, ("Stufe 1 · Sehr gering","GRUEN"))
    hitze = "ORANGE" if t_hz>=35 else ("GELB" if t_hz>=30 else "GRUEN")
    frost_sp = ("ROT" if tmin_v<=-2.0 else ("GELB" if tmin_v<=1.0 else "GRUEN")) if jetzt.month in [4,5,6,7,8,9,10] else "GRUEN"
    if rot and not gefahren_rot: gefahren_rot = ["FLUT"]  # hohes Flut-KI-Risiko mit Regen
    if glatt=="ROT": 
        gefahren_rot.append("GLATTEIS")
        ampel, titel = "ROT", "AKUTE UNWETTERGEFAHR"
        gl_grund = f"Glatteis-Alarm: Akute Glatteis-/Eisregengefahr bei {t_akt}°C und Niederschlag ({rot_r3h}mm/3h)!" if glatt_eigen=="ROT" else f"DWD: {dwd_text('GLATTEIS', 'EISREGEN')}. Straßen und Wege können spiegelglatt sein."
        begr = f"{begr} {gl_grund}" if rot else gl_grund
    elif (dwd_kommt or zug_orange or wb_l[1]=="ORANGE" or hitze=="ORANGE") and ampel in ("GRUEN", "GELB"):
        ampel, titel = "ORANGE", "VORWARNUNG"
        teile = ([f"Waldbrandgefahr {wb_l[0]} ({trock_d} Tage trocken, Boden {max_saett}%)"] if wb_l[1]=="ORANGE" else []) + ([f"Hitze {t_akt}°C"] if hitze=="ORANGE" else [])
        amtlich = " und ".join(dict.fromkeys(f"{x['headline']} (ab {x['ab']})" for _, x in dwd_kommt))
        vorw = (f"Vorwarnung: {amtlich}. Noch kein Alarm, ROT kommt frühestens {DWD_VORLAUF_H} Stunden vor Beginn." if amtlich else "") + (" " if amtlich and teile else "") + ("Vorwarnung: " + " und ".join(teile) + ". Kein Unwetteralarm." if teile else "")
        if zug_orange: vorw = f"Vorwarnung: {zug['text']} Noch kein Alarm." + (f" {vorw}" if vorw else "")
        begr = vorw if "Alles im grünen Bereich" in begr or (amtlich and begr.startswith("Amtliche DWD-Warnung aktiv")) else f"{vorw} {begr}"
    gelb_gruende += [g for g, an in (("Glätte", glatt=="GELB"), ("Waldbrand", wb_l[1]=="GELB"), ("Hitze", hitze=="GELB"), ("Spätfrost", frost_sp in ("GELB", "ROT"))) if an]
    if ampel=="GRUEN" and gelb_gruende:
        ampel, titel = "GELB", "KI-VORALARM / AUFMERKSAMKEIT"

    # Text-Korrektur: Wenn die Ampel im Nachhinein auf Gelb/Rot gesetzt wurde, Text anpassen
    if ampel != "GRUEN" and "Alles im grünen Bereich" in begr:
        if frost_sp in ("GELB", "ROT"):
            begr = f"Spätfrost-Hinweis: Tiefstwert bis {tmin_v}°C erwartet. Bitte empfindliche Pflanzen schützen."
        elif glatt == "GELB" and dwd_glaette:
            begr = f"Amtliche DWD-Warnung vor Glätte: Tiefstwert bis {tmin_v}°C erwartet (jetzt {t_akt}°C). Bitte Vorsicht auf Straßen und Gehwegen."
        elif glatt == "GELB":
            begr = f"Glättegefahr: Tiefstwert bis {tmin_v}°C erwartet (jetzt {t_akt}°C), feuchte Witterung. Bitte Vorsicht auf Straßen und Gehwegen."
        elif hitze == "GELB":
            begr = f"Hitzehinweis: Temperaturen bis {t_akt}°C. Bitte auf ausreichend Flüssigkeit achten."
        else:
            begr = f"Erhöhte Aufmerksamkeit: Boden {max_saett}%, Regen {max_r3h}mm/3h, Böen {max_boeen}km/h."
    # v2.9.2 (Testplan M2): ohne einen einzigen Wetterpunkt ist das System blind -> keine erfundene Begründung
    # (vorher z. B. "Glättegefahr bei 0 °C" aus Vorbelegungen), sondern klare Meldung; GELB als Vorsicht, nie GRÜN
    if not orte_erg and ampel != "ROT":
        ampel, titel = "ORANGE" if dwd_kommt or zug_orange else "GELB", "KEINE WETTERDATEN"
        begr = ("Keine Wetterdaten: Die Wetterdienste sind gerade nicht erreichbar, die Lage kann nicht bewertet werden. "
                + ("Radar meldet bis " + str(round(max(radar_mm.values()), 1)) + " mm/h. " if radar_mm and max(radar_mm.values()) > 0 else "")
                + "Bitte amtliche Warnungen (DWD WarnWetter, NINA) beachten." + (f" {vorw}" if dwd_kommt or zug_orange else ""))
    # Meldungsarchiv nur EINMAL pro Lauf mit dem endgültigen Ergebnis füllen (vorher GRÜN+GELB im Wechsel)
    analog = waechter.aehnliche_lagen(heim_feat, _lade_json(daten_pfad("gelernte_ereignisse.json"), [])) if heim_feat else {"anteil_pct": None, "text": "Keine Merkmale"}
    hochgestuft = False
    if settings.get("waechter_hochstufen", False) and ampel == "GRUEN" and (analog.get("anteil_pct") or 0) >= 40 and max(heim_feat.get("rain_24h", 0), max_r24) >= 10:
        ampel, titel, hochgestuft = "GELB", "KI-VORALARM / AUFMERKSAMKEIT", True
        begr = f"Wächter-KI: {analog['text']}. Erhöhte Aufmerksamkeit, obwohl die festen Grenzwerte noch nicht erreicht sind."
    if testmodus:
        titel, begr = "TESTBETRIEB – " + titel, "TEST, keine echte Warnung: " + begr
    meldungen = _lade_json("/config/.storage/unwetter_ki_meldungen.json", []) if lage_kuenstlich else update_meldungen(ampel, titel, begr, {"boden_pct": max_saett, "regen_1h": max_1h, "regen_3h": max_r3h, "boeen": round(max_boeen, 1), "temp": t_akt, "front_6h": front_6h},
                                                                                                                         sturmwarnung=any(w in _wt(x) for x in dwd for w in ("STURM", "ORKAN")))
    h_txt = "Hitzewarnung" if hitze!="GRUEN" else "Normal"
    f_txt = "Frostgefahr" if frost_sp!="GRUEN" else "Kein Frost"
    gefahren_check = {"glatteis": {"stufe": glatt, "text": gl_txt}, "uv": {"stufe": uv_l[1], "text": f"UV {uv_v} · {uv_l[0]}"}, "waldbrand": {"stufe": wb_l[1], "text": f"{wb_l[0]} ({trock_d}d trocken, Boden {max_saett}%" + (f", DWD Stufe {wb_dwd})" if wb_dwd else ")")}, "hitze": {"stufe": hitze, "text": f"{t_akt}°C · {h_txt}"}, "spaetfrost": {"stufe": frost_sp, "text": f"Min {tmin_v}°C · {f_txt}"}}
    mod_hits = sum(1 for v in mod_detail.values() if v >= 0.2)
    ki_regen_prob = max(max_eps_prob, min(100, round((float(agrar.get("regen_prob_3h", 0)) * 0.4) + ((mod_hits / 3.0) * 100 * 0.6))))
    if max_r3h >= 0.3 and ki_regen_prob < 65: ki_regen_prob = 75
    # --- LIVE DATEN SICHER LADEN ---
    # FIX K4: keine locals()-Konstrukte mehr, live_data ist immer ein Dict
    l_rain = waechter.begrenze(live_data.get("precipitation") or 0, "regen", ausreisser, "Regen jetzt") or 0.0
    l_temp = float(live_data.get("temperature_2m") or t_akt)
    l_press = float(live_data.get("pressure_msl") or home_press_now)
    l_wind = float(live_data.get("wind_speed_10m") or home_wind_now)
    l_gusts = float(live_data.get("wind_gusts_10m") or 0)
    press_drop = home_press_3h - l_press
    def _ml_sub(fn, fmap):
        try:
            mp = daten_pfad(fn)  # FIX K5
            if not os.path.exists(mp): return 0
            md = json.load(open(mp, encoding="utf-8"))
            z = md["intercept"] + sum(c * (fmap.get(k, 0.0) - mn) / sc for k, mn, sc, c in zip(md["features"], md["mean"], md["scale"], md["coef"]))
            return min(100, round((1 / (1 + math.exp(-max(-500, min(500, z))))) * 100))
        except Exception: return 0
    _fm = {"wind_gusts_max": max_boeen, "pressure_drop_3h": max(0.0, round(press_drop, 1)), "rain_3h": max_r3h, "convective_burst": max_1h * (1.0 if jetzt.month in [4,5,6,7,8,9] else 0.0), "soil_moisture_0": _boden_m3(max_saett)}  # M4: Modell erwartet m³/m³, nicht %
    ki_sturm_pct = _ml_sub("model_sturm.json", _fm) if max_boeen >= 45 else 0
    ki_hagel_pct = _ml_sub("model_hagel.json", _fm) if (max_cape >= 600 or (jetzt.month in [4,5,6,7,8,9] and max_1h >= 5.0)) else 0

    # --- TEST-HINWEIS BERECHNEN ---
    jetzt = datetime.now()
    test_tag = int(settings.get("test_tag", 1))
    test_monat = int(settings.get("test_monat", 1))
    heute_str = jetzt.strftime("%d.%m.%Y")
    test_aktiv = settings.get("test_alarm_aktiv", True)
    test_hinweis = ""
    
    if test_aktiv:
        try:
            test_datum = datetime(jetzt.year, test_monat, test_tag)
            if test_datum < jetzt.replace(hour=0, minute=0, second=0, microsecond=0):
                test_datum = datetime(jetzt.year + 1, test_monat, test_tag)
            delta_tage = (test_datum - jetzt.replace(hour=0, minute=0, second=0, microsecond=0)).days
            if 0 < delta_tage <= 10:
                test_hinweis = f"🧪 Hinweis: In {delta_tage} Tag(en) (am {test_datum.strftime('%d.%m.')}) wird der jährliche Test-Alarm ausgelöst."
        except ValueError:
            pass

    pegel_region, nachbar_warnungen = _get_hydro_und_umkreis(lat, lon)
    plausi = _plausi(station, orte_erg.get(cfg_entry[CONF_ORT], {}), radar_ok, radar_mm, len(orte_erg))
    plausi["pruefungen"].append({"check": "Straßenstationen", "stufe": "GRUEN", "text": f"{strassen['anzahl']} Straßenstationen im Umkreis liefern Werte" if strassen["anzahl"]
                                 else "Straßenstationen gerade nicht abrufbar (nur Zusatzquelle)"})
    if orte_erg and not daten_ok:
        plausi["pruefungen"].append({"check": "Ersatzbetrieb", "stufe": "GELB", "text": "Hauptwetterdienst gestört, Ersatzdaten vom DWD: Boden zuletzt bekannter Wert, Gewitterenergie fehlt"})
        plausi["stufe"] = max((x["stufe"] for x in plausi["pruefungen"]), key=STUFEN.index)
        plausi["text"] = "; ".join(x["text"] for x in plausi["pruefungen"] if x["stufe"] != "GRUEN")
    if ausreisser:
        plausi["pruefungen"].append({"check": "Ausreißer", "stufe": "GELB", "text": "Unmögliche Werte aussortiert: " + ", ".join(ausreisser[:5])})
        plausi["stufe"] = max((x["stufe"] for x in plausi["pruefungen"]), key=STUFEN.index)
        plausi["text"] = "; ".join(x["text"] for x in plausi["pruefungen"] if x["stufe"] != "GRUEN")
    if dwd_zustand != "ok":
        plausi["pruefungen"].append({"check": "DWD-Warnungen", "stufe": "GELB", "text": "DWD-Warnungen gerade nicht abrufbar, " + ("letzter bekannter Stand gilt weiter" if dwd_zustand == "cache" else "amtliche Warnungen fehlen")})
    funde = []
    if orte_erg and not lage_kuenstlich:
        try:
            funde = waechter.pruefe_entscheidung(ampel, orte_erg, radar_mm, nc60, (mess_boeen, mess_regen), max_cape, dwd, settings, sp_korr.get("boeen_faktor", 1.0),
                                                 extrem_boden and auto_ki, glatt_eigen, gelb_gruende + (["Ähnliche Lagen"] if hochgestuft else []), waechter.letzte_ampeln(),
                                                 dwd_grund=sturm_grund if dwd_sturm and alarm_typ == "STURM" else "", zug_grund=zug["text"] if zug_rot else "")
        except Exception as err:
            _LOGGER.error("Selbstkontrolle: %s", err)
            funde = [{"check": "Selbstkontrolle", "stufe": "GELB", "text": "Die Entscheidung konnte nicht nachgeprüft werden"}]
        plausi["pruefungen"] += funde or [{"check": "Entscheidung", "stufe": "GRUEN", "text": "Ampel passt zu Messwerten, Vorhersage und amtlichen Warnungen"}]
    if funde or dwd_zustand != "ok":
        plausi["stufe"] = max((x["stufe"] for x in plausi["pruefungen"]), key=STUFEN.index)
        plausi["text"] = "; ".join(x["text"] for x in plausi["pruefungen"] if x["stufe"] != "GRUEN")
    schw = {k: settings[k] for k in ("regen_1h_alarm", "regen_alarm", "sturm_alarm", "sturm_hinweis")}
    bew = waechter.bewerte_lauf(ampel, plausi["stufe"], radar_ok, station.get("temp") is not None, mod_detail, schw,
                                {"max_1h": max_1h, "max_r3h": max_r3h, "max_boeen": max_boeen}, analog, len(ausreisser))
    gew_jetzt = {"icon_d2": settings.get("gewicht_icon", 70), "ecmwf_ifs025": settings.get("gewicht_ecmwf", 20), "gfs_seamless": settings.get("gewicht_gfs", 10)}
    # v2.8.1: Webseite zeigt die tatsächlich genutzte Gewichtung (nicht die alte MOS-Schätzung) und ihre Herkunft
    mos_data = {**mos_data, "modell_gewichte": gew_jetzt, "gewichte_quelle": "station" if (wg.get("anteil_messung_pct") or 0) > 0 else "vorgabe",
                "gewichte_messanteil_pct": wg.get("anteil_messung_pct") or 0, "gewichte_regenstunden": wg.get("regenstunden") or 0}
    bericht = waechter.lade_bericht()
    sp_vorschl = sparten._lade(sparten.VORSCHLAG_DATEI, {}).get("offen", [])
    lern_log = _lade_json("/config/.storage/unwetter_ki_lern_log.json", {})
    ki_justage = _lade_json("/config/.storage/unwetter_ki_ki_justage.json", {})
    try: lern_archiv = lern_archiv_fortschreiben(lern_log, ki_justage, mos_data)
    except Exception as err:
        _LOGGER.error("Lern-Archiv: %s", err); lern_archiv = []
    status = {
        "aktualisiert": datetime.now().strftime("%d.%m.%Y %H:%M Uhr"), "timestamp_iso": datetime.now().isoformat(),
        "ampel": ampel, "titel": titel, "ki_begruendung": begr,
        "modell_check": f"{sum(1 for v in mod_detail.values() if v >= 2.0)}/3 Modelle Regen (ICON:{mod_detail['icon_d2']}mm, ECMWF:{mod_detail['ecmwf_ifs025']}mm, GFS:{mod_detail['gfs_seamless']}mm)",
        "modell_status": modell_status, "gefahren_rot": gefahren_rot, "gefahren_orange": gefahren_orange if ampel == "ORANGE" else [],
        "spezial_warnung": begr if ampel != "GRUEN" else "", "agrar": agrar, "gefahren_check": gefahren_check, "forecast_5d": forecast_5d, "forecast_7d": forecast_7d, "ki_mos": mos_data, "chart_24h": chart_24h,
        "gefahren_index": {"regen_wahrscheinlichkeit_prozent": ki_regen_prob, "ensemble_regen_prozent": max_eps_prob, "regen_prozent": max_risiko, "sturm_prozent": max(min(100, round((max_boeen/95)*100)), ki_sturm_pct), "hagel_prozent": max(65 if max_cape>=1500 else (35 if max_cape>=800 else 0), ki_hagel_pct), "blitz_gewitter_prozent": min(80, round((max_cape/1500)*100)), "waldbrand_prozent": round((wb_st - 1) / 4 * 100)},
        "spitzenwerte_trichter": {"regen_3h_mm": max_r3h, "regen_24h_mm": max_r24, "regen_dauer_std": max_dauer, "bodensaettigung_prozent": max_saett, "max_boeen_kmh": round(max_boeen, 1)},
        "trichter_vergleich": orte_erg, "dwd_warnungen_freising": dwd, "selbstkontrolle": funde, "meldungen": meldungen, "tg_invite": get_tg_invite(cfg_entry), "anmeldung": {"bot": anmeldung.bot_name(cfg_entry) if anmeldung.ist_offen() else ""},
        "live": {"rain": l_rain, "temp": l_temp, "pressure": l_press, "wind": l_wind, "gusts": l_gusts, "press_drop": round(press_drop, 1)},
        "station": station, "plausi": plausi, "besucher": _get_besucher(), "koordinaten": {n: list(ll) for n, ll in punkte.items()}, "version": "3.1.1", "testmodus": testmodus,
        "radar_punkte_mm_h": radar_mm, "station_status": {"radar": radar_ok, "weihstephan": bool(station.get("temp") is not None), "quelle_live": "Open-Meteo (Modell, aktuelle Stunde)", "models": "ok" in modell_status.values(), "sektoren": list(orte_erg.keys())},
        "test_hinweis": test_hinweis, "pegel_region": pegel_region, "nachbar_warnungen": nachbar_warnungen, "lern_log": lern_log, "ki_justage": ki_justage, "lern_archiv": lern_archiv,
        "radar_vorschau": radar_vorschau, "strassen": strassen, "zugbahn": {**zug, "wirkt": zug_wirkt},
        # v2.9.0: was die KI in den einzelnen Sparten gelernt hat (Webseite/Lern-Archiv)
        "sparten_lernen": {"text": sp_lern.get("text"), "stand": sp_lern.get("stand"), "korrektur": sp_korr, "waldbrand_dwd": wb_dwd,
                           "waldbrand_ausgleich": (sp_lern.get("waldbrand") or {}).get("ausgleich", 0), "pegel": sp_lern.get("pegel") or {},
                           "vorschlaege_offen": len(sp_vorschl)},
        # Kurzfassung für Claudes Gegenprüfung (wird auf der Webseite nicht angezeigt)
        "pruefbericht_kurz": {k: bericht.get(k) for k in ("datum", "note", "stufe", "punkte")} if bericht else {},
        # Nur für Home Assistant, wird nicht hochgeladen (Michael 18.12.: Archiv nur in HA)
        "_ha": {"vertrauen_pct": bew["vertrauen_pct"], "vertrauen_gruende": bew["gruende"], "zeugnis": bew["zeugnis"], "analog": analog,
                "hochgestuft": hochgestuft, "radar_quelle": radar_quelle, "radar_vorschau_max_mm": nc60, "ausreisser": ausreisser,
                "gewichte": gew_jetzt, "gewichte_info": wg, "bericht": bericht,
                "sparten_lernen": sp_lern, "pegel_vorschlag": sp_vorschl[0] if sp_vorschl else None, "pegel_vorschlaege": sp_vorschl}
    }
    upload = github_upload(cfg_entry, {k: v for k, v in status.items() if not k.startswith("_")})
    try:
        if arch_serien is not None and not lage_kuenstlich:
            waechter.archiviere(arch_serien, arch_idx, gew_jetzt, station,
                                {"ampel": ampel, "begr": begr, "max_1h": max_1h, "max_r3h": max_r3h, "max_boeen": round(max_boeen, 1), "risiko": max_risiko,
                                 "radar_heim": radar_mm.get(cfg_entry[CONF_ORT]), "radar_nc60": nc60, "plausi": plausi["stufe"], "ausreisser": len(ausreisser),
                                 "vertrauen": bew["vertrauen_pct"], "analog": analog.get("anteil_pct"), "hochgestuft": hochgestuft})
    except Exception as err:
        _LOGGER.error("Wächter-Archiv: %s", err)
    try: strasse.archiviere(strassen, waechter.ARCHIV_DB)
    except Exception as err: _LOGGER.error("Straßenwetter-Archiv: %s", err)
    try:  # v2.9.0: Pegel + Glätte/Waldbrand (eigen vs. DWD) fürs Sparten-Lernen archivieren
        sparten.archiviere(pegel_region, {sparten.GLAETTE: (sparten.STUFEN.index(glatt_eigen), None if dwd_glaette is None else (3 if dwd_gl else (1 if dwd_glatt_gelb else 0))),
                                          "waldbrand": (wb_st, wb_dwd)})
    except Exception as err:
        _LOGGER.error("Sparten-Archiv: %s", err)
    alarm_manager(test_cfg(cfg_entry) if testmodus else cfg_entry, ampel, alarm_typ, begr, status["modell_check"], rot_r3h, rot_boeen, daten_ok=daten_ok, radar_ok=radar_ok, vorwarnung=dwd_vorwarnung, kommt=gefahren_orange,
                  sturm_info=sturm_kurz if dwd_sturm and rot_boeen < settings["sturm_alarm"] else "",
                  flut_info=zug["text"] if zug_rot and not hang_flut else "", zug_ende=zug.get("beendet") if zug_wirkt else None)
    helpers.melde_selbstkontrolle(test_cfg(cfg_entry) if testmodus else cfg_entry, ampel, funde)  # nach dem Alarm, sonst stört die Nachricht den Weckton
    try: helpers.pruefe_webseite(cfg_entry, upload)
    except Exception as err: _LOGGER.error("Webseiten-Prüfung: %s", err)
    _atomic_json_write("/config/.storage/unwetter_ki_heartbeat.json", {"last_run": time.time()})
    hb_url = (cfg_entry.get(CONF_HEARTBEAT_URL) or "").strip()
    if hb_url:
        try: requests.get(hb_url, timeout=8)
        except Exception: pass

    # --- JÄHRLICHER TEST-ALARM (basierend auf Tag & Monat) ---
    jetzt = datetime.now()
    test_tag = int(settings.get("test_tag", 1))
    test_monat = int(settings.get("test_monat", 1))
    heute_str = jetzt.strftime("%d.%m.%Y")
    
    if test_aktiv and jetzt.day == test_tag and jetzt.month == test_monat:
        # FIX K2: Marker im Original-Dict prüfen/setzen, nicht in der Kopie -> kein Wiederholen alle 20 min
        if settings_ref.get("letzter_test_alarm") != heute_str:
            # Wir rufen den Alarm-Manager direkt auf
            alarm_manager(cfg_entry, "ROT", "TEST", 
                          f"🧪 <b>JÄHRLICHER TEST-ALARM:</b> Dies ist ein automatischer Funktionstest des Unwetter-Wächters für den {heute_str}. Bitte keine Panik, alles funktioniert einwandfrei!", 
                          "System-Test", 15.0, 50.0)
            # Datum speichern, damit er nicht alle 10 Minuten erneut klingelt
            settings_ref["letzter_test_alarm"] = heute_str
            _atomic_json_write("/config/.storage/unwetter_ki_settings.json", settings_ref)
            _LOGGER.warning(f"Jährlicher Test-Alarm für {heute_str} wurde ausgelöst!")

    return status
    