import subprocess, importlib, functools
from homeassistant.components.button import ButtonEntity
from homeassistant.components import persistent_notification
from .const import DOMAIN, CONF_ORT, CONF_LAT, CONF_LON
from .helpers import sende_telegram, alarm_manager, test_cfg
from . import trainer, ki_modell, sparten, teilnehmer, ideenkasten

BUTTONS = [
    ("jetzt_pruefen", "Jetzt KI-Abfrage starten", "mdi:refresh"),
    ("telegram_test", "Telegram Test-Alarm senden", "mdi:send-check"),
    ("vorfall_melden", "Vorfall melden: Heute kritisch", "mdi:alert-plus"),
    ("ki_trainieren", "KI mit neuen Daten neu trainieren", "mdi:brain"),
    ("github_update", "Update von GitHub einspielen", "mdi:cloud-download"),
    ("alarm_test", "Manuellen Unwetter-Alarm auslösen (Test)", "mdi:alarm-light"),
    ("vorschlag_ja", "Pegel-Vorschlag: war ein Flut-Tag", "mdi:check-decagram"),
    ("vorschlag_nein", "Pegel-Vorschlag: kein Flut-Tag", "mdi:close-octagon"),
]

async def async_setup_entry(hass, entry, async_add_entities):
    coord = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    async_add_entities([UnwetterKiButton(hass, coord, entry, k, n, ic) for k, n, ic in BUTTONS])
    async_add_entities(teilnehmer.knoepfe(hass, entry) + ideenkasten.knoepfe(hass, entry))

class UnwetterKiButton(ButtonEntity):
    def __init__(self, hass, coord, entry, key, name, icon):
        self.hass, self._coord, self._entry, self._key = hass, coord, entry, key
        self._attr_has_entity_name = True
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_icon = icon
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": f"Unwetter-KI ({entry.data[CONF_ORT]})", "manufacturer": "Micabu KI"}

    async def async_press(self) -> None:
        d = self._entry.data
        if self._key == "jetzt_pruefen":
            await self._coord.async_request_refresh()
        elif self._key == "telegram_test":
            # v2.9.1 (E15): mit eingetragenem Test-Chat nur dorthin
            await self.hass.async_add_executor_job(sende_telegram, test_cfg(d, pflicht=False), f"✅ <b>Test-Alarm ({d[CONF_ORT]})</b>\nDein Unwetter-KI Wächter ist aktiv!")
        elif self._key == "vorfall_melden":
            await self.hass.async_add_executor_job(trainer.melde_kritischen_tag)
            settings = self.hass.data[DOMAIN][self._entry.entry_id]["settings"]
            await self.hass.async_add_executor_job(trainer.trainiere_modell_neu, d[CONF_LAT], d[CONF_LON], settings)
            importlib.reload(ki_modell)
            await self._coord.async_request_refresh()
        elif self._key == "ki_trainieren":
            await self.hass.async_add_executor_job(trainer.trainiere_modell_neu, d[CONF_LAT], d[CONF_LON])
            importlib.reload(ki_modell)
            await self._coord.async_request_refresh()
        elif self._key in ("vorschlag_ja", "vorschlag_nein"):
            txt = await self.hass.async_add_executor_job(sparten.entscheide_vorschlag, self._key == "vorschlag_ja")
            persistent_notification.async_create(self.hass, txt, title="Pegel-Vorschlag", notification_id="pegel_vorschlag")
            await self._coord.async_request_refresh()
        elif self._key == "alarm_test":
            # Wir rufen den Alarm-Manager auf, aber zwingen ihn zu einem ROT-Alarm
            # v2.9.1: Typ TEST statt FLUT -> echter Alarm-Zustand bleibt unberührt (vorher kam 10 min später eine
            # ENTWARNUNG an die Gruppe); mit eingetragenem Test-Chat geht der Test nur dorthin (E15)
            ziel = test_cfg(d, pflicht=False)
            await self.hass.async_add_executor_job(alarm_manager, ziel, "ROT", "TEST", "🧪 TEST-ALARM: Dies ist ein manueller Test des Unwetter-Wächters. Bitte keine Panik, alles funktioniert!", "Test-Modus", 15.0, 50.0)
            persistent_notification.async_create(self.hass, "Manueller Test-Alarm wurde an den Test-Chat gesendet." if ziel.get("_testmodus") else "Manueller Test-Alarm wurde an alle Telegram-Nutzer gesendet.", title="Test-Alarm ausgelöst", notification_id="test_alarm")
        elif self._key == "github_update":
            cmd = functools.partial(subprocess.run, ["/config/suenzhausen_ki/venv/bin/python", "/config/release_update.py"], capture_output=True, text=True)
            res = await self.hass.async_add_executor_job(cmd)
            
            if res.returncode == 0:
                persistent_notification.async_create(
                    self.hass,
                    message=f"Update erfolgreich! Version {res.stdout.strip()} auf GitHub veröffentlicht.", 
                    title="Unwetter-KI Update", 
                    notification_id="unwetter_update_ok"
                )
            else:
                persistent_notification.async_create(
                    self.hass,
                    message=f"Fehler beim Update:\n{res.stderr}", 
                    title="Update fehlgeschlagen", 
                    notification_id="unwetter_update_err"
                )
