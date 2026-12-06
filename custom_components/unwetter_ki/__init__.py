import logging
import base64
import json
from datetime import datetime, timedelta
import requests
import pandas as pd

from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .const import DOMAIN, CONF_ORT, CONF_LAT, CONF_LON, CONF_RADIUS_KM, CONF_TG_TOKEN, CONF_TG_CHAT, CONF_GITHUB_REPO, CONF_GITHUB_TOKEN
from . import ki_modell

_LOGGER = logging.getLogger(__name__)
PLATFORMS = ["sensor", "number", "select", "button"]

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.setdefault(DOMAIN, {})
    settings = {
        "boden_schwelle": 80.0, "regen_hinweis": 4.0, "regen_alarm": 12.0,
        "empfindlichkeit": 50.0, "strategie": "KI-Gewichtet", "design": "Dunkel"
    }

    async def async_update_data():
        try:
            return await hass.async_add_executor_job(_berechne_ki_daten, entry.data, settings)
        except Exception as err:
            _LOGGER.error("Unwetter-KI Fehler: %s", err)
            raise UpdateFailed(f"Fehler: {err}") from err

    coordinator = DataUpdateCoordinator(
        hass, _LOGGER, name=f"Unwetter-KI {entry.data[CONF_ORT]}",
        update_method=async_update_data, update_interval=timedelta(minutes=10)
    )
    await coordinator.async_config_entry_first_refresh()
    hass.data[DOMAIN][entry.entry_id] = {"coordinator": coordinator, "settings": settings}
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True

def _berechne_ki_daten(cfg_entry, settings):
    lat, lon = cfg_entry[CONF_LAT], cfg_entry[CONF_LON]
    d = cfg_entry[CONF_RADIUS_KM] / 111.0
    punkte = {
        cfg_entry[CONF_ORT]: (lat, lon),
        "Sektor West": (lat - d * 0.3, lon - d * 1.2),
        "Sektor Süd": (lat - d * 0.8, lon - d * 0.1)
    }
    host_met = "api." + "open-meteo.com"
    url_met = f"https://{host_met}/v1/forecast"
    host_dwd = "api." + "brightsky.dev"
    url_dwd = f"https://{host_dwd}/alerts?lat={lat}&lon={lon}"

    orte_erg, max_risiko, max_r3h, max_saett, max_trend, max_dauer, max_boeen, max_cape = {}, 0.0, 0.0, 0, 0, 0, 0.0, 0.0
    mod_detail = {"icon_d2": 0.0, "ecmwf_ifs025": 0.0, "gfs_seamless": 0.0}

    for name, (plat, plon) in punkte.items():
        res = requests.get(url_met, params={
            "latitude": plat, "longitude": plon, "past_days": 7, "forecast_days": 1,
            "models": "best_match,icon_d2,ecmwf_ifs025,gfs_seamless",
            "hourly": "precipitation,soil_moisture_0_to_7cm,soil_moisture_7_to_28cm,wind_gusts_10m,cape",
            "timezone": "Europe/Berlin"
        }, timeout=20).json()

        h = res["hourly"]
        df = pd.DataFrame({
            "t": pd.to_datetime(h["time"]),
            "p": h.get("precipitation_best_match", h.get("precipitation", [0]*len(h["time"]))),
            "p_icon": h.get("precipitation_icon_d2", [0]*len(h["time"])),
            "p_ecmwf": h.get("precipitation_ecmwf_ifs025", [0]*len(h["time"])),
            "p_gfs": h.get("precipitation_gfs_seamless", [0]*len(h["time"])),
            "b1": h.get("soil_moisture_0_to_7cm_best_match", h.get("soil_moisture_0_to_7cm", [0]*len(h["time"]))),
            "b2": h.get("soil_moisture_7_to_28cm_best_match", h.get("soil_moisture_7_to_28cm", [0]*len(h["time"]))),
            "w": h.get("wind_gusts_10m_best_match", h.get("wind_gusts_10m", [0]*len(h["time"]))),
            "c": h.get("cape_best_match", h.get("cape", [0]*len(h["time"])))
        }).fillna(0)

        jetzt = pd.Timestamp.now().floor("h")
        verg = df[df["t"] <= jetzt].iloc[::-1]
        dauer = 0
        for rw in verg["p"]:
            if rw >= 0.2: dauer += 1
            else: break

        b_jetzt, b_alt = float(verg["b1"].iloc[0]), float(verg["b1"].iloc[min(3, len(verg) - 1)])
        saett = min(100, max(0, round((b_jetzt / 0.42) * 100)))
        trend = saett - min(100, max(0, round((b_alt / 0.42) * 100)))

        win = df[(df["t"] >= jetzt) & (df["t"] <= jetzt + pd.Timedelta(hours=3))]
        m_werte = {
            "icon_d2": round(float(win["p_icon"].sum()), 1),
            "ecmwf_ifs025": round(float(win["p_ecmwf"].sum()), 1),
            "gfs_seamless": round(float(win["p_gfs"].sum()), 1)
        }
        if name == cfg_entry[CONF_ORT]:
            mod_detail = m_werte

        vals = list(m_werte.values())
        r3h = max(vals) if "Vorsichtig" in settings["strategie"] else (sorted(vals)[1] if "Konservativ" in settings["strategie"] else round(0.5*m_werte["icon_d2"]+0.35*m_werte["ecmwf_ifs025"]+0.15*m_werte["gfs_seamless"], 1))
        r7d = float(df[df["t"] <= jetzt]["p"].tail(168).sum())
        sc = ki_modell.score([r3h / 3.0, r3h, r7d, b_jetzt, float(verg["b2"].iloc[0])])
        prob = sc[1] if isinstance(sc, list) else float(sc)
        risiko = min(100.0, round(prob * 100 * (settings["empfindlichkeit"] / 50.0), 1))

        boeen, cape = float(win["w"].max()), float(win["c"].max())
        orte_erg[name] = {"regen_risiko_prozent": risiko, "regen_3h_mm": r3h, "regen_dauer_std": dauer, "bodensaettigung_prozent": saett, "boeen_kmh": round(boeen, 1)}
        max_risiko, max_r3h, max_saett, max_trend, max_dauer, max_boeen, max_cape = max(max_risiko, risiko), max(max_r3h, r3h), max(max_saett, saett), max(max_trend, trend), max(max_dauer, dauer), max(max_boeen, boeen), max(max_cape, cape)

    dwd = []
    try:
        for a in requests.get(url_dwd, timeout=10).json().get("alerts", []):
            txt = a.get("headline_de") or a.get("event_de", "")
            if txt and not any(x in txt.upper() for x in ["FROST", "NEBEL", "GLÄTTE"]):
                dwd.append({"event": a.get("event_de", ""), "headline": txt})
    except Exception:
        pass

    voll = max_saett >= settings["boden_schwelle"]
    rot = (voll and max_r3h >= settings["regen_alarm"]) or max_risiko >= 60
    gelb = (voll and (max_r3h >= settings["regen_hinweis"] or (max_trend > 0 and max_r3h >= 1.5))) or max_risiko >= 25
    ampel = "ROT" if (rot or max_boeen >= 85) else ("GELB" if (gelb or max_boeen >= 60 or dwd) else "GRUEN")
    titel = "AKUTE GEFAHR" if ampel == "ROT" else ("ERHÖHTE AUFMERKSAMKEIT" if ampel == "GELB" else "LAGE RUHIG")
    einig = f"{sum(1 for v in mod_detail.values() if v >= 2.0)}/3 Modelle Regen (ICON:{mod_detail['icon_d2']}mm, ECMWF:{mod_detail['ecmwf_ifs025']}mm, GFS:{mod_detail['gfs_seamless']}mm)"

    status = {
        "aktualisiert": datetime.now().strftime("%d.%m.%Y %H:%M Uhr"), "timestamp_iso": datetime.now().isoformat(),
        "ampel": ampel, "titel": titel, "modell_check": einig, "spezial_warnung": f"Boden {max_saett}% + Regen {max_r3h}mm/3h" if (rot or gelb) else "",
        "ui_config": {"design": settings["design"], "zeige_ortsteile": True, "nachbarn_info": ""},
        "gefahren_index": {"regen_prozent": max_risiko, "sturm_prozent": min(100, round((max_boeen/95)*100)), "hagel_prozent": 65 if max_cape>=1500 else (35 if max_cape>=800 else 0), "blitz_gewitter_prozent": min(80, round((max_cape/1500)*100))},
        "spitzenwerte_trichter": {"regen_3h_mm": max_r3h, "regen_dauer_std": max_dauer, "bodensaettigung_prozent": max_saett, "max_boeen_kmh": round(max_boeen, 1)},
        "trichter_vergleich": orte_erg, "dwd_warnungen_freising": dwd
    }
    _github_upload(cfg_entry, status)
    if ampel == "ROT":
        _sende_telegram(cfg_entry, f"🚨 <b>UNWETTER-ALARM ({cfg_entry[CONF_ORT]})</b>\nBoden: {max_saett}% | Regen (3h): {max_r3h}mm\n{einig}")
    return status

def _sende_telegram(cfg, text):
    tok, cid = cfg.get(CONF_TG_TOKEN), cfg.get(CONF_TG_CHAT)
    if tok and cid:
        try:
            host = "api." + "telegram.org"
            requests.post(f"https://{host}/bot{tok}/sendMessage", json={"chat_id": cid, "text": text, "parse_mode": "HTML"}, timeout=10)
        except Exception as e:
            _LOGGER.warning("Telegram Fehler: %s", e)

def _github_upload(cfg_entry, status):
    repo, token = cfg_entry.get(CONF_GITHUB_REPO), cfg_entry.get(CONF_GITHUB_TOKEN)
    if repo and token:
        try:
            host = "api." + "github.com"
            api = f"https://{host}/repos/{repo}/contents/status.json"
            hdr = {"Authorization": f"token {token}", "Accept": "application/vnd.github.v3+json"}
            sha = requests.get(api, headers=hdr, timeout=10).json().get("sha")
            content = base64.b64encode(json.dumps(status, ensure_ascii=False, indent=2).encode("utf-8")).decode("utf-8")
            payload = {"message": "KI Update", "content": content}
            if sha: payload["sha"] = sha
            requests.put(api, headers=hdr, json=payload, timeout=10)
        except Exception as e:
            _LOGGER.warning("GitHub Upload Fehler: %s", e)
