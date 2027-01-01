from . import helpers, teilnehmer


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(teilnehmer.knoepfe(hass, entry) + [ErnstfallKnopf(hass, entry, "ernstfall", "Test-Alarm wie im Ernstfall", "mdi:alarm-light")])


class ErnstfallKnopf(teilnehmer.TeilnehmerKnopf):
    """Ruft denselben Alarm-Ablauf auf wie eine echte rote Ampel: Telegram (nur Test-Chat), HA-App, Bark und ntfy."""
    async def async_press(self):
        await self.hass.async_add_executor_job(helpers.alarm_manager, self._data["cfg"], "ROT", "TEST", "🧪 TEST-ALARM: Das ist nur eine Übung, es gibt kein Unwetter.", "Test-Modul", 15.0, 50.0)
        self._wahl["meldung"] = "Test-Alarm ist raus, siehe Liste."
        await self.coordinator.async_refresh()
        self.coordinator.async_update_listeners()
