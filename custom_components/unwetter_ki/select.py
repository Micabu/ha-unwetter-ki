import json
from homeassistant.components.select import SelectEntity
from .const import DOMAIN, CONF_ORT

AUSWAHL = [
    ("strategie", "Wettermodell-Entscheidung", ["KI-Gewichtet", "Vorsichtig (Max)", "Konservativ (Median)"], "mdi:weather-cloudy-clock"),
    ("auto_ki", "KI-Auto-Feinjustierung", ["Aktiv (Guardrails)", "Manuell (Feste Werte)"], "mdi:auto-fix"),
    ("design", "App-Farbschema", ["Dunkel", "Hell", "Kontrast"], "mdi:palette"),
    ("zeitraum", "Diagramm-Zeitraum", ["Stunde", "Tag", "Woche", "Monat", "Jahr"], "mdi:calendar-range"),
]

async def async_setup_entry(hass, entry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([UnwetterKiSelect(data["coordinator"], data["settings"], entry, k, n, opt, ic) for k, n, opt, ic in AUSWAHL])

class UnwetterKiSelect(SelectEntity):
    def __init__(self, coord, settings, entry, key, name, options, icon):
        self._coord, self._settings, self._key = coord, settings, key
        self._attr_has_entity_name = True
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_options, self._attr_icon = options, icon
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": f"Unwetter-KI ({entry.data[CONF_ORT]})", "manufacturer": "Micabu KI"}

    @property
    def current_option(self): return self._settings.get(self._key, self._attr_options[1] if self._key == "zeitraum" else self._attr_options[0])

    async def async_select_option(self, option: str):
        self._settings[self._key] = option
        try: json.dump(self._settings, open("/config/.storage/unwetter_ki_settings.json", "w"))
        except Exception: pass
        self.async_write_ha_state()
        if self._key != "zeitraum":
            await self._coord.async_request_refresh()
