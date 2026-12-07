import logging, base64, json
from datetime import datetime, timedelta
import requests, pandas as pd
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .const import DOMAIN, CONF_ORT, CONF_LAT, CONF_LON, CONF_RADIUS_KM, CONF_TG_TOKEN, CONF_TG_CHAT, CONF_GITHUB_REPO, CONF_GITHUB_TOKEN
from . import ki_modell

_LOGGER = logging.getLogger(__name__)
PLATFORMS = ["sensor", "number", "select", "button"]

def _wind_dir(deg):
    dirs = ["N", "NNO", "NO", "ONO", "O", "OSO", "SO", "SSO", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return dirs[int((deg + 11.25) / 22.5) % 16]

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.setdefault(DOMAIN, {})
    settings = {"boden_schwelle": 80.0, "regen_hinweis": 4.0, "regen_alarm": 12.0, "empfindlichkeit": 50.0, "strategie": "KI-Gewichtet", "design": "Dunkel"}
    async def async_update_data():
        try:
            return await hass.async_add_executor_job(_berechne_ki_daten, entry.data, settings)
        except Exception as err:
            _LOGGER.error("Unwetter-KI Fehler: %s", err)
            raise UpdateFailed(f"Fehler: {err}") from err
    coordinator = DataUpdateCoordinator(hass, _LOGGER, name=f"Unwetter-KI {entry.data[CONF_ORT]}", update_method=async_update_data, update_interval=timedelta(minutes=10))
    await coordinator.async_config_entry_first_refresh()
    hass.data[DOMAIN][entry.entry_id] = {"coordinator": coordinator, "settings": settings}
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True

def _berechne_ki_daten(cfg_entry, settings):
    lat, lon = cfg_entry[CONF_LAT], cfg_entry[CONF_LON]
    d = cfg_entry[CONF_RADIUS_KM] / 111.0
    punkte = {cfg_entry[CONF_ORT]: (lat, lon), "Sektor West (Viehhausen)": (lat - d * 0.3, lon - d * 1.2), "Sektor Süd (Gremertshausen)": (lat - d * 0.8, lon - d * 0.1)}
    url_met = "https://api.open-meteo.com/v1/forecast"
    url_dwd = f"https://api.brightsky.dev/alerts?lat={lat}&lon={lon}"

    orte_erg, chart_24h, mod_detail, forecast_5d = {}, {"labels": [], "regen": {}, "boden": {}}, {"icon_d2": 0.0, "ecmwf_ifs025": 0.0, "gfs_seamless": 0.0}, []
    max_risiko, max_r3h, max_saett, max_trend, max_dauer, max_boeen, max_cape = 0.0, 0.0, 0, 0, 0, 0.0, 0.0
    agrar = {"temp": 0.0, "temp_min": 0.0, "uv": 0.0, "wind_kmh": 0.0, "wind_dir": "W", "verdunstung": 0.0, "taupunkt": 0.0, "frost": False, "spritzwetter": "Gut"}

    for name, (plat, plon) in punkte.items():
        res = requests.get(url_met, params={
            "latitude": plat, "longitude": plon, "past_days": 2, "forecast_days": 5,
            "hourly": "temperature_2m,dew_point_2m,precipitation,soil_moisture_0_to_7cm,soil_moisture_7_to_28cm,wind_speed_10m,wind_direction_10m,wind_gusts_10m,cape,uv_index,et0_fao_evapotranspiration",
            "timezone": "Europe/Berlin"
        }, timeout=20).json()
        h = res["hourly"]
        t = pd.to_datetime(h["time"])
        col = lambda k: pd.DataFrame({key: pd.to_numeric(pd.Series(v), errors="coerce") for key, v in h.items() if key == k or key.startswith(k + "_")}).bfill(axis=1).iloc[:, 0].ffill().bfill().fillna(0) if any(key == k or key.startswith(k + "_") for key in h) else pd.Series([0]*len(t))
        p, b1, b2, temp, dew = col("precipitation"), col("soil_moisture_0_to_7cm"), col("soil_moisture_7_to_28cm"), col("temperature_2m"), col("dew_point_2m")
        w_spd, w_dir, w_gst, cape, uv, et0 = col("wind_speed_10m"), col("wind_direction_10m"), col("wind_gusts_10m"), col("cape"), col("uv_index"), col("et0_fao_evapotranspiration")

        m_res = requests.get(url_met, params={"latitude": plat, "longitude": plon, "forecast_days": 5, "models": "icon_d2,ecmwf_ifs025,gfs_seamless", "hourly": "precipitation", "timezone": "Europe/Berlin"}, timeout=15).json().get("hourly", {})
        p_icon = pd.to_numeric(pd.Series(m_res.get("precipitation_icon_d2", p)), errors="coerce").ffill().bfill().fillna(0)
        p_ecmwf = pd.to_numeric(pd.Series(m_res.get("precipitation_ecmwf_ifs025", p)), errors="coerce").ffill().bfill().fillna(0)
        p_gfs = pd.to_numeric(pd.Series(m_res.get("precipitation_gfs_seamless", p)), errors="coerce").ffill().bfill().fillna(0)
        jetzt = pd.Timestamp.now().floor("h")
        idx_now = list(t == jetzt).index(True) if (t == jetzt).any() else 48
        dauer = 0
        for i in range(idx_now, -1, -1):
            if p.iloc[i] >= 0.2: dauer += 1
            else: break

        saett = min(100, max(0, round((float(b1.iloc[idx_now]) / 0.42) * 100)))
        trend = saett - min(100, max(0, round((float(b1.iloc[max(0, idx_now-3)]) / 0.42) * 100)))
        m_werte = {"icon_d2": round(float(p_icon.iloc[idx_now:idx_now+3].sum()), 1), "ecmwf_ifs025": round(float(p_ecmwf.iloc[idx_now:idx_now+3].sum()), 1), "gfs_seamless": round(float(p_gfs.iloc[idx_now:idx_now+3].sum()), 1)}

        chart_24h["regen"][name] = [round(float(x), 1) for x in p.iloc[max(0, idx_now-11):idx_now+13]]
        chart_24h["boden"][name] = [min(100, max(0, round((float(x)/0.42)*100))) for x in b1.iloc[max(0, idx_now-11):idx_now+13]]

        if name == cfg_entry[CONF_ORT]:
            mod_detail = m_werte
            chart_24h["labels"] = [x.strftime("%H:%M") for x in t[max(0, idx_now-11):idx_now+13]]
            t_now, t_min24 = float(temp.iloc[idx_now]), float(temp.iloc[idx_now:idx_now+24].min())
            w_now, uv_max = float(w_spd.iloc[idx_now]), float(uv.iloc[idx_now:idx_now+24].max())
            agrar = {
                "temp": round(t_now, 1), "temp_min": round(t_min24, 1), "uv": round(uv_max, 1),
                "wind_kmh": round(w_now, 1), "wind_dir": _wind_dir(float(w_dir.iloc[idx_now])),
                "verdunstung": round(float(et0.iloc[idx_now:idx_now+24].sum()), 1), "taupunkt": round(float(dew.iloc[idx_now]), 1),
                "frost": t_min24 <= 1.5, "spritzwetter": "Ungünstig (Wind/Regen/Frost)" if (w_now > 15 or p.iloc[idx_now:idx_now+3].sum() > 0.5 or t_now < 5) else "Optimal (Befahrbar)",
                "boden_aufnahme": "Eingeschränkt (Frost)" if t_now <= 0 else ("Kritisch (kaum Aufnahme)" if saett >= 85 else ("Mäßig (teilgesättigt)" if saett >= 65 else "Gut (aufnahmefähig)")),
                "erosions_risiko": "Hoch" if (float(p.iloc[idx_now:idx_now+6].max()) >= 8.0 or (saett >= 80 and float(p.iloc[idx_now:idx_now+6].max()) >= 4.0)) else ("Mittel" if float(p.iloc[idx_now:idx_now+6].max()) >= 2.5 else "Gering"),
                "trocken_tage": next((d_i for d_i in range(0, idx_now//24 + 1) if float(p.iloc[max(0, idx_now-(d_i+1)*24):max(1, idx_now-d_i*24)].sum()) >= 0.5), idx_now//24)
            }
            for day_i in range(5):
                s_i, e_i = idx_now + day_i*24, idx_now + (day_i+1)*24
                if e_i <= len(t):
                    r_ic, r_ec, r_gf = float(p_icon.iloc[s_i:e_i].sum()), float(p_ecmwf.iloc[s_i:e_i].sum()), float(p_gfs.iloc[s_i:e_i].sum())
                    r_ki = round(0.45*r_ec + 0.35*r_ic + 0.20*r_gf, 1)
                    diff = max(r_ic, r_ec, r_gf) - min(r_ic, r_ec, r_gf)
                    konf = "Hoch" if diff < 4.0 else ("Mittel" if diff < 10.0 else "Unsicher")
                    forecast_5d.append({"tag": t[s_i].strftime("%a %d.%m."), "t_min": round(float(temp.iloc[s_i:e_i].min()), 1), "t_max": round(float(temp.iloc[s_i:e_i].max()), 1), "regen_ki": r_ki, "konfidenz": konf, "boeen": round(float(w_gst.iloc[s_i:e_i].max()), 0), "wind_max": round(float(w_spd.iloc[s_i:e_i].max()), 0), "uv_max": round(float(uv.iloc[s_i:e_i].max()), 1), "verdunstung": round(float(et0.iloc[s_i:e_i].sum()), 1), "boden_prozent": min(100, max(0, round((float(b1.iloc[s_i:e_i].mean())/0.42)*100)))})

        vals = list(m_werte.values())
        r3h = max(vals) if "Vorsichtig" in settings["strategie"] else (sorted(vals)[1] if "Konservativ" in settings["strategie"] else round(0.5*m_werte["icon_d2"]+0.35*m_werte["ecmwf_ifs025"]+0.15*m_werte["gfs_seamless"], 1))
        sc = ki_modell.score([r3h/3.0, r3h, float(p.iloc[max(0, idx_now-48):idx_now].sum()), float(b1.iloc[idx_now]), float(b2.iloc[idx_now])])
        risiko = min(100.0, round((sc[1] if isinstance(sc, list) else float(sc)) * 100 * (settings["empfindlichkeit"]/50.0), 1))
        boeen, c_max = float(w_gst[idx_now:idx_now+3].max()), float(cape.iloc[idx_now:idx_now+3].max())
        orte_erg[name] = {"regen_risiko_prozent": risiko, "regen_3h_mm": r3h, "regen_1h_mm": round(float(p.iloc[idx_now:idx_now+3].max()), 1), "regen_dauer_std": dauer, "bodensaettigung_prozent": saett, "boeen_kmh": round(boeen, 1)}
    max_saett = max((v["bodensaettigung_prozent"] for v in orte_erg.values()), default=0)
    max_boeen = max((v["boeen_kmh"] for v in orte_erg.values()), default=0)
    max_r3h = max((v["regen_3h_mm"] for v in orte_erg.values()), default=0)
    max_dauer = max((v["regen_dauer_std"] for v in orte_erg.values()), default=0)
    max_risiko = max((v["regen_risiko_prozent"] for v in orte_erg.values()), default=0)
    dwd = []
    try:
        for a in requests.get(url_dwd, timeout=10).json().get("alerts", []):
            txt = a.get("headline_de") or a.get("event_de", "")
            if txt and not any(x in txt.upper() for x in ["NEBEL", "FROST", "GLÄTTE"]):
                dwd.append({"event": a.get("event_de", ""), "headline": txt})
    except Exception:
        pass
    west_r = orte_erg.get("Sektor West (Viehhausen)", {}).get("regen_3h_mm", 0)
    suenz_r = orte_erg.get(cfg_entry[CONF_ORT], {}).get("regen_3h_mm", 0)
    zulauf = west_r >= 5.0 and west_r > suenz_r + 2.0
    voll = max_saett >= settings["boden_schwelle"]
    max_1h = max((float(orte_erg[k].get("regen_1h_mm", 0)) for k in orte_erg), default=0)
    t_akt = float(agrar.get("temp", 10))
    dwd_stark = any(any(w in (x.get("event","")+x.get("headline","")).upper() for w in ["STARKREGEN","DAUERREGEN","GEWITTER","UNWETTER"]) for x in dwd)
    beton = (max_saett <= 22 or t_akt <= 0.0) and (max_r3h >= 12.0 or max_1h >= 8.0)
    dwd_sturm = any(any(w in (x.get("event","")+x.get("headline","")).upper() for w in ["STURM","ORKAN","WINDBÖEN"]) for x in dwd)
    dwd_hagel = any(any(w in (x.get("event","")+x.get("headline","")).upper() for w in ["HAGEL","SCHWERES GEWITTER","UNWETTER"]) for x in dwd)
    hang_flut = (voll and (max_r3h >= settings["regen_alarm"] or max_1h >= 10.0)) or beton or (dwd_stark and (voll or max_saett <= 22 or t_akt <= 0.0)) or max_1h >= 15.0
    sturm_alarm = max_boeen >= 85 or dwd_sturm
    hagel_alarm = (max_cape >= 1500 and (max_r3h >= 2.0 or max_1h >= 1.5)) or dwd_hagel
    alarm_typ = "FLUT" if hang_flut else ("HAGEL" if hagel_alarm else ("STURM" if sturm_alarm else "ALLGEMEIN"))
    rot = hang_flut or sturm_alarm or hagel_alarm or max_risiko >= 60
    gelb = (voll and (max_r3h >= settings["regen_hinweis"] or (max_trend > 0 and max_r3h >= 1.5))) or zulauf or max_risiko >= 25 or max_boeen >= 60 or len(dwd) > 0
    ampel = "ROT" if rot else ("GELB" if gelb else "GRUEN")
    titel = "AKUTE UNWETTERGEFAHR" if ampel == "ROT" else ("ERHÖHTE AUFMERKSAMKEIT" if ampel == "GELB" else "LAGE RUHIG")
    if rot and beton: begr = f"Sturzflut-Gefahr: Trockener Boden ({max_saett}%) nimmt Starkregen ({max_r3h}mm) kaum auf!"
    elif rot: begr = f"Akute Lage: Gesättigte Böden ({max_saett}%) treffen auf Starkregen ({max_r3h}mm/3h)."
    elif zulauf: begr = f"Trichter-Zulauf: Aus Westen (Viehhausen) zieht kräftiger Regen ({west_r}mm) heran."
    elif gelb and dwd: begr = f"Amtliche DWD-Wetterwarnung aktiv ({dwd[0]['event']})."
    elif gelb: begr = f"Beobachtung: Boden bei {max_saett}% mit einsetzendem Niederschlag ({max_r3h}mm/3h)."
    else: begr = f"Entwarnung: Bodenfeuchte bei {max_saett}%, kein kritischer Niederschlag im Anmarsch."
    status = {
        "aktualisiert": datetime.now().strftime("%d.%m.%Y %H:%M Uhr"), "timestamp_iso": datetime.now().isoformat(),
        "ampel": ampel, "titel": titel, "ki_begruendung": begr,
        "modell_check": f"{sum(1 for v in mod_detail.values() if v >= 2.0)}/3 Modelle Regen (ICON:{mod_detail['icon_d2']}mm, ECMWF:{mod_detail['ecmwf_ifs025']}mm, GFS:{mod_detail['gfs_seamless']}mm)",
        "spezial_warnung": begr if ampel != "GRUEN" else "", "agrar": agrar, "forecast_5d": forecast_5d, "chart_24h": chart_24h,
        "gefahren_index": {"regen_prozent": max_risiko, "sturm_prozent": min(100, round((max_boeen/95)*100)), "hagel_prozent": 65 if max_cape>=1500 else (35 if max_cape>=800 else 0), "blitz_gewitter_prozent": min(80, round((max_cape/1500)*100))},
        "spitzenwerte_trichter": {"regen_3h_mm": max_r3h, "regen_dauer_std": max_dauer, "bodensaettigung_prozent": max_saett, "max_boeen_kmh": round(max_boeen, 1)},
        "trichter_vergleich": orte_erg, "dwd_warnungen_freising": dwd
    }
    _github_upload(cfg_entry, status)
    _alarm_manager(cfg_entry, ampel, alarm_typ, begr, status["modell_check"], max_r3h, max_boeen)
    return status
def _sende_telegram(cfg, text):
    tok, cid = cfg.get(CONF_TG_TOKEN), cfg.get(CONF_TG_CHAT)
    if tok and cid:
        try:
            requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", json={"chat_id": cid, "text": text, "parse_mode": "HTML"}, timeout=10)
        except Exception: pass

def _github_upload(cfg_entry, status):
    repo, token = cfg_entry.get(CONF_GITHUB_REPO), cfg_entry.get(CONF_GITHUB_TOKEN)
    if repo and token:
        try:
            api = f"https://api.github.com/repos/{repo}/contents/status.json"
            hdr = {"Authorization": f"token {token}", "Accept": "application/vnd.github.v3+json"}
            sha = requests.get(api, headers=hdr, timeout=10).json().get("sha")
            payload = {"message": "KI Update", "content": base64.b64encode(json.dumps(status, ensure_ascii=False, indent=2).encode("utf-8")).decode("utf-8")}
            if sha: payload["sha"] = sha
            requests.put(api, headers=hdr, json=payload, timeout=10)
        except Exception: pass

def _alarm_manager(cfg, ampel, typ, begr, mod_txt, r3h, boeen):
    import time
    st_f = "/config/.storage/unwetter_ki_alarm.json"
    try: st = json.load(open(st_f))
    except Exception: st = {"last_ts": 0, "active": False, "r3h": 0, "typ": ""}
    now = time.time()
    if ampel == "ROT":
        eskalation = (typ == "FLUT" and st.get("typ") != "FLUT") or (r3h >= st.get("r3h", 0) + 5.0)
        if not st.get("active") or (now - st.get("last_ts", 0) > 3600) or eskalation:
            titel_map = {"FLUT": "🌊🚨 <b>STURZFLUT- & HANGABFLUSS-ALARM", "HAGEL": "🧊🚨 <b>HAGEL- & GEWITTER-ALARM", "STURM": "💨🚨 <b>STURM- & ORKAN-ALARM"}
            hdr = titel_map.get(typ, "🚨 <b>UNWETTER-ALARM")
            _sende_telegram(cfg, f"{hdr} ({cfg[CONF_ORT]})</b>\n{begr}\n{mod_txt}")
            time.sleep(6)
            if typ == "FLUT":
                _sende_telegram(cfg, f"⚠️ <b>ACHTUNG HANGABFLUSS:</b> Felder nehmen keinen Regen mehr auf ({r3h} mm/3h)! Einläufe & Keller prüfen!")
            elif typ == "HAGEL":
                _sende_telegram(cfg, "⚠️ <b>HAGELGEFAHR:</b> Fahrzeuge, Maschinen & empfindliche Kulturen sofort schützen!")
            elif typ == "STURM":
                _sende_telegram(cfg, f"⚠️ <b>STURMGEFAHR (Böen {boeen} km/h):</b> Lose Gegenstände, Tore & Dachfenster sichern!")
            time.sleep(6)
            _sende_telegram(cfg, "🆘 <b>KI-WÄCHTER AKTIV:</b> Lage wird alle 10 Min. überwacht!")
            json.dump({"last_ts": now, "active": True, "r3h": r3h, "typ": typ}, open(st_f, "w"))
    elif st.get("active"):
        _sende_telegram(cfg, f"✅ <b>ENTWARNUNG ({cfg[CONF_ORT]}):</b> Akute Unwettergefahr ist vorüber.")
        json.dump({"last_ts": 0, "active": False, "r3h": 0, "typ": ""}, open(st_f, "w"))
