"""Test-Modul: Anmeldung, Teilnehmer-Verwaltung und Alarmversand von v3.0.0 in Home Assistant, neben dem laufenden Wächter.

Eigener Test-Bot, eigene Daten (waechter_kopie/daten_ha), eigene Seite im Heimnetz. Vom laufenden Wächter werden nur
Ort, HA-App-Dienst und Test-Chat gelesen. Wetter, Webseite, GitHub und die Telegram-Gruppe sind nicht beteiligt."""
import logging
from datetime import timedelta
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from . import anmeldung, helfer, helpers
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
PLATFORMS = ["sensor", "select", "button", "switch", "text"]


async def async_setup_entry(hass, entry):
    lauf = hass.async_add_executor_job
    token = await lauf(helfer.vorbereiten)
    live = next((e.data for e in hass.config_entries.async_entries("unwetter_ki")), {})
    if not token or token == live.get("telegram_token"):
        raise ConfigEntryError("Bitte einen eigenen Test-Bot verwenden, nicht den Bot des laufenden Wächters")
    # Statt der Dorfgruppe bekommt nur Michaels Test-Chat die Telegram-Texte
    cfg = {"ort": f"{live.get('ort', 'Sünzhausen')} TEST", "telegram_token": token, "telegram_chat_id": live.get("telegram_test_chat_id") or "",
           "ha_notify_service": live.get("ha_notify_service") or ""}
    helpers.setze_hass(hass)
    try:
        anmeldung.SEITE = get_url(hass, prefer_external=False, allow_cloud=False) + "/local/waechter_test/anmelden/index.html"
    except NoURLAvailableError:
        pass

    def lesen():
        helfer.schreibe_status(anmeldung.bot_name(cfg) if anmeldung.ist_offen() else "")
        return anmeldung.uebersicht()

    async def _teilnehmer_lesen():
        try: return await lauf(lesen)
        except Exception as err: raise UpdateFailed(f"Anmeldungen nicht lesbar: {err}") from err

    teiln = DataUpdateCoordinator(hass, _LOGGER, config_entry=entry, name="Alarm-Teilnehmer", update_method=_teilnehmer_lesen, update_interval=timedelta(seconds=30))
    await teiln.async_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {"teilnehmer": teiln, "teilnehmer_wahl": {}, "cfg": cfg}
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def _poll(_now):
        await lauf(helpers.poll_telegram_feedback, cfg)
    entry.async_on_unload(async_track_time_interval(hass, _poll, timedelta(seconds=10)))
    return True


async def async_unload_entry(hass, entry):
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        hass.data[DOMAIN].pop(entry.entry_id)
    return ok


async def async_remove_entry(hass, entry):
    await hass.async_add_executor_job(helfer.aufraeumen)
