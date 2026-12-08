import json
from homeassistant.components.number import NumberEntity
from .const import DOMAIN, CONF_ORT

REGLER = [
    ("boden_schwelle", "Kritische Bodensättigung (zu nass)", 50, 98, 1, "%", "mdi:water-percent"),
    ("boden_trocken", "Boden-Verkrustung (zu trocken)", 10, 35, 1, "%", "mdi:landslide"),
    ("regen_hinweis", "Regen-Hinweis 3h (Gelb)", 2, 25, 0.5, "mm", "mdi:weather-rainy"),
    ("regen_1h_alarm", "Starkregen-Spitze 1h (Rot)", 8, 45, 1, "mm", "mdi:weather-pouring"),
    ("regen_alarm", "Dauerregen-Summe 3h (Rot)", 10, 60, 1, "mm", "mdi:waves-arrow-up"),
    ("sturm_hinweis", "Sturm-Hinweis Böen (Gelb)", 40, 80, 5, "km/h", "mdi:weather-windy"),
    ("sturm_alarm", "Sturm-Alarm Böen (Rot)", 65, 130, 5, "km/h", "mdi:windsock"),
    ("spritz_wind", "Spritz-Ampel Wind-Limit (Acker)", 8, 25, 1, "km/h", "mdi:spray"),
    ("empfindlichkeit", "KI-Empfindlichkeit", 10, 100, 5, "%", "mdi:brain"),
]

async def async_setup_entry(hass, entry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([UnwetterKiNumber(data["coordinator"], data["settings"], entry, k, n, mn, mx, st, u, ic) for k, n, mn, mx, st, u, ic in REGLER])

class UnwetterKiNumber(NumberEntity):
    def __init__(self, coord, settings, entry, key, name, mn, mx, step, unit, icon):
        self._coord, self._settings, self._key = coord, settings, key
        self._attr_name = f"{entry.data[CONF_ORT]} {name}"
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_native_min_value, self._attr_native_max_value, self._attr_native_step = mn, mx, step
        self._attr_native_unit_of_measurement, self._attr_icon = unit, icon
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": f"Unwetter-KI ({entry.data[CONF_ORT]})", "manufacturer": "Micabu KI"}

    @property
    def native_value(self): return self._settings[self._key]

    async def async_set_native_value(self, value: float):
        self._settings[self._key] = value
        try: json.dump(self._settings, open("/config/.storage/unwetter_ki_settings.json", "w"))
        except Exception: pass
        self.async_write_ha_state()
        await self._coord.async_request_refresh()
