from homeassistant.components.select import SelectEntity
from .const import DOMAIN, CONF_ORT
from . import teilnehmer, waechter, ideenkasten
from .helpers import _atomic_json_write

AUSWAHL = [
    ("strategie", "Wettermodell-Entscheidung", ["KI-Gewichtet", "Vorsichtig (Max)", "Konservativ (Median)"], "mdi:weather-cloudy-clock"),
    ("auto_ki", "KI-Auto-Feinjustierung", ["Aktiv (Guardrails)", "Manuell (Feste Werte)"], "mdi:auto-fix"),
    ("design", "App-Farbschema", ["Dunkel", "Hell", "Kontrast"], "mdi:palette"),
    ("zeitraum", "Diagramm-Zeitraum", ["Stunde", "Tag", "Woche", "Monat", "Jahr"], "mdi:calendar-range"),
    # v2.9.1 (Testplan T14): künstliche Lage, wirkt NUR bei eingeschaltetem Testmodus
    ("test_lage", "Testmodus: künstliche Lage", ["Keine", "Starkregen (30 mm/h)", "Sturm (100 km/h)"], "mdi:test-tube"),
]
OHNE_LAUF = ("zeitraum",)

async def async_setup_entry(hass, entry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    tage = await hass.async_add_executor_job(waechter.bericht_tage)
    async_add_entities([UnwetterKiSelect(data["coordinator"], data["settings"], entry, k, n, opt, ic) for k, n, opt, ic in AUSWAHL] + [ArchivSelect(data, entry, tage)])
    async_add_entities(teilnehmer.auswahl(hass, entry) + ideenkasten.auswahl(hass, entry))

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
        # v2.9.1: atomar und außerhalb der Event-Loop speichern (vorher HA-Warnung "blocking call")
        await self.hass.async_add_executor_job(_atomic_json_write, "/config/.storage/unwetter_ki_settings.json", self._settings)
        self.async_write_ha_state()
        if self._key not in OHNE_LAUF:
            await self._coord.async_request_refresh()


class ArchivSelect(SelectEntity):
    """v2.8.0: Tag im Wächter-Archiv auswählen; der Sensor "Wächter-Archiv: Bericht" zeigt dann diesen Tag (nur in HA)."""
    def __init__(self, data, entry, tage):
        self._data, self._coord = data, data["coordinator"]
        self._attr_has_entity_name = True
        self._attr_name = "Wächter-Archiv: Tag"
        self._attr_unique_id = f"{entry.entry_id}_archiv_tag"
        self._attr_icon = "mdi:archive-search"
        self._tage = tage or ["Noch kein Bericht"]
        self._wahl = self._tage[0]
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": f"Unwetter-KI ({entry.data[CONF_ORT]})", "manufacturer": "Micabu KI"}

    @property
    def options(self): return self._tage

    @property
    def current_option(self): return self._wahl if self._wahl in self._tage else self._tage[0]

    async def async_update(self):
        neu = await self.hass.async_add_executor_job(waechter.bericht_tage)
        if neu: self._tage = neu

    async def async_select_option(self, option: str):
        self._wahl = option
        self._data["archiv_bericht"] = await self.hass.async_add_executor_job(waechter.lade_archiv_bericht, option)
        self.async_write_ha_state()
        self._coord.async_update_listeners()
