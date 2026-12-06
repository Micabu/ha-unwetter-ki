import logging
import base64
import json
from datetime import datetime, timedelta
import requests
import pandas as pd

from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from .const import DOMAIN, CONF_ORT, CONF_LAT, CONF_LON, CONF_RADIUS_KM, CONF_GITHUB_REPO, CONF_GITHUB_TOKEN, CONF_NTFY_TOPIC
from . import ki_modell

_LOGGER = logging.getLogger(__name__)
PLATFORMS = ["sensor", "number", "select"]

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.setdefault(DOMAIN, {})
    settings = {
        "boden_schwelle": 80.0, "regen_hinweis": 4.0, "regen_alarm": 12.0,
        "empfindlichkeit": 50.0, "strategie": "KI-Gewichtet", "design": "Dunkel"
    }

    async def async_update_data():
        return await hass.async_add_executor_job(_berechne_ki_daten, entry.data, settings)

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
    url_met = "https://api." + "https://open-meteo.com"
    url_dwd = f"https://brightsky.dev{lat}&lon={lon}"
    modelle = ["icon_d2", "ecmwf_ifs025", "gfs_seamless"]

    orte_erg, max_risiko, max_r3h, max_saett, max_trend, max_dauer, max_boeen, max_cape = {}, 0.0, 0.0, 0, 0, 0, 0.0, 0.0
    mod_detail = {}

    for name, (plat, plon) in punkte.items():
        res = requests.get(url_met, params={
            "latitude": plat, "longitude": plon, "past_days": 7, "forecast_days": 1,
            "hourly": "precipitation,soil_moisture_0_to_7cm,soil_moisture_7_to_28cm,wind_gusts_10m,cape,weather_code",
            "timezone": "Europe/Berlin"
        }, timeout=15).json()
        df = pd.DataFrame({
            "t": pd.to_datetime(res["hourly"]["time"]), "p": res["hourly"]["precipitation"],
            "b1": res["hourly"]["soil_moisture_0_to_7cm"], "b2": res["hourly"]["soil_moisture_7_to_28cm"],
            "w": res["hourly"]["wind_gusts_10m"], "c": res["hourly"]["cape"], "code": res["hourly"]["weather_code"]
        }).fillna(0)

        jetzt = pd.Timestamp.now().floor("h")
        verg = df[df["t"] <= jetzt].iloc[::-1]
        dauer = sum(1 for _ in iter(lambda it=iter(verg["p"]): next(it) >= 0.2, False))
        b_jetzt = float(verg["b1"].iloc[0])
        b_alt = float(verg["b1"].iloc[min(3, len(verg) - 1)])
        saett = min(100, max(0, round((b_jetzt / 0.42) * 100)))
        trend = saett - min(100, max(0, round((b_alt / 0.42) * 100)))

        m_werte = {}
        for m in modelle:
            try:
                mr = requests.get(url_met, params={"latitude": plat, "longitude": plon, "forecast_days": 1, "models": m, "hourly": "precipitation", "timezone": "Europe/Berlin"}, timeout=10).json()
                mdf = pd.DataFrame({"t": pd.to_datetime(mr["hourly"]["time"]), "p": mr["hourly"]["precipitation"]}).fillna(0)
                m_werte[m] = round(float(mdf[(mdf["t"] >= jetzt) & (mdf["t"] <= jetzt + pd.Timedelta(hours=3))]["p"].sum()), 1)
            except Exception:
                m_werte[m] = 0.0
        if name == cfg_entry[CONF_ORT]:
            mod_detail = m_werte

        vals = list(m_werte.values())
        r3h = max(vals) if "Vorsichtig" in settings["strategie"] else (sorted(vals)[1] if "Konservativ" in settings["strategie"] else round(0.5*m_werte.get("icon_d2",0)+0.35*m_werte.get("ecmwf_ifs025",0)+0.15*m_werte.get("gfs_seamless",0), 1))
        r7d = float(df[df["t"] <= jetzt]["p"].tail(168).sum())
        sc = ki_modell.score([r3h / 3.0, r3h, r7d, b_jetzt, float(verg["b2"].iloc[0])])
        prob = sc[1] if isinstance(sc, list) else float(sc)
        risiko = min(100.0, round(prob * 100 * (settings["empfindlichkeit"] / 50.0), 1))

        win = df[(df["t"] >= jetzt) & (df["t"] <= jetzt + pd.Timedelta(hours=3))]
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
    einig = f"{sum(1 for v in mod_detail.values() if v >= 2.0)}/3 Modelle Regen (ICON:{mod_detail.get('icon_d2',0)}mm, ECMWF:{mod_detail.get('ecmwf_ifs025',0)}mm, GFS:{mod_detail.get('gfs_seamless',0)}mm)"

    status = {
        "aktualisiert": datetime.now().strftime("%d.%m.%Y %H:%M Uhr"), "timestamp_iso": datetime.now().isoformat(),
        "ampel": ampel, "titel": titel, "modell_check": einig, "spezial_warnung": f"Boden {max_saett}% + Regen {max_r3h}mm/3h" if (rot or gelb) else "",
        "ui_config": {"design": settings["design"], "zeige_ortsteile": True, "nachbarn_info": ""},
        "gefahren_index": {"regen_prozent": max_risiko, "sturm_prozent": min(100, round((max_boeen/95)*100)), "hagel_prozent": 65 if max_cape>=1500 else (35 if max_cape>=800 else 0), "blitz_gewitter_prozent": min(80, round((max_cape/1500)*100))},
        "spitzenwerte_trichter": {"regen_3h_mm": max_r3h, "regen_dauer_std": max_dauer, "bodensaettigung_prozent": max_saett, "max_boeen_kmh": round(max_boeen, 1)},
        "trichter_vergleich": orte_erg, "dwd_warnungen_freising": dwd
    }
    _github_upload(cfg_entry, status)
    return status

def _github_upload(cfg_entry, status):
    repo, token = cfg_entry.get(CONF_GITHUB_REPO), cfg_entry.get(CONF_GITHUB_TOKEN)
    if not repo or not token:
        return
    try:
        api = f"https://github.com{repo}/contents/status.json"
        hdr = {"Authorization": f"token {token}", "Accept": "application/vnd.github.v3+json"}
        sha = requests.get(api, headers=hdr, timeout=10).json().get("sha")
        content = base64.b64encode(json.dumps(status, ensure_ascii=False, indent=2).encode("utf-8")).decode("utf-8")
        payload = {"message": "KI Update", "content": content}
        if sha:
            payload["sha"] = sha
        requests.put(api, headers=hdr, json=payload, timeout=10)
    except Exception as e:
        _LOGGER.warning("GitHub Upload Fehler: %s", e)
