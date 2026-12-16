import json
from homeassistant.components.number import NumberEntity
from .const import DOMAIN, CONF_ORT
from .helpers import _atomic_json_write

REGLER = [
    ("boden_schwelle", "Kritische Bodensättigung (zu nass)", 50, 98, 1, "%", "mdi:water-percent"),
    ("boden_trocken", "Boden-Verkrustung (zu trocken)", 10, 35, 1, "%", "mdi:landslide"),
    ("regen_hinweis", "Regen-Hinweis 3h (Gelb)", 2, 25, 0.5, "mm", "mdi:weather-rainy"),
    ("regen_1h_alarm", "Starkregen-Spitze 1h (Rot)", 8, 45, 1, "mm", "mdi:weather-pouring"),
    ("regen_alarm", "Dauerregen-Summe 3h (Rot)", 10, 60, 1, "mm", "mdi:waves-arrow-up"),
    ("sturm_hinweis", "Sturm-Hinweis Böen (Gelb)", 40, 80, 5, "km/h", "mdi:weather-windy"),
    ("sturm_alarm", "Sturm-Alarm Böen (Rot)", 65, 130, 5, "km/h", "mdi:windsock"),
    ("dauerregen_hinweis", "Dauerregen 24h bei vollem Boden (Gelb)", 15, 80, 5, "mm", "mdi:weather-rainy"),
    ("dauerregen_alarm", "Dauerregen 24h bei vollem Boden (Rot)", 25, 120, 5, "mm", "mdi:home-flood"),
    ("spritz_wind", "Spritz-Ampel Wind-Limit (Acker)", 8, 25, 1, "km/h", "mdi:spray"),
    ("empfindlichkeit", "KI-Empfindlichkeit", 10, 100, 5, "%", "mdi:brain"),
    # NEU: Die Modell-Gewichte
    ("gewicht_icon", "Gewichtung ICON-D2 (%)", 0, 100, 5, "%", "mdi:weather-partly-rainy"),
    ("gewicht_ecmwf", "Gewichtung ECMWF (%)", 0, 100, 5, "%", "mdi:weather-cloudy"),
    ("gewicht_gfs", "Gewichtung GFS (%)", 0, 100, 5, "%", "mdi:earth"),
    # NEU: Jährlicher Testalarm (Datum)
    ("test_tag", "Testalarm: Tag (1-31)", 1, 31, 1, "", "mdi:calendar-today"),
    ("test_monat", "Testalarm: Monat (1-12)", 1, 12, 1, "", "mdi:calendar-month"),
]

async def async_setup_entry(hass, entry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([UnwetterKiNumber(data["coordinator"], data["settings"], entry, k, n, mn, mx, st, u, ic) for k, n, mn, mx, st, u, ic in REGLER])

class UnwetterKiNumber(NumberEntity):
    def __init__(self, coord, settings, entry, key, name, mn, mx, step, unit, icon):
        self._coord, self._settings, self._key = coord, settings, key
        self._attr_has_entity_name = True
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_native_min_value, self._attr_native_max_value, self._attr_native_step = mn, mx, step
        self._attr_native_unit_of_measurement, self._attr_icon = unit, icon
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": f"Unwetter-KI ({entry.data[CONF_ORT]})", "manufacturer": "Micabu KI"}

    @property
    def native_value(self): 
        # Standardwert 1 für Datum, 50 für die anderen Regler
        defaults = {"test_tag": 1.0, "test_monat": 1.0, "gewicht_icon": 70.0, "gewicht_ecmwf": 20.0, "gewicht_gfs": 10.0}
        default = defaults.get(self._key, 50.0)
        return self._settings.get(self._key, default)

    async def async_set_native_value(self, value: float):
        self._settings[self._key] = value
        # Blockierungsfreies Speichern über den Helper
        await self.hass.async_add_executor_job(_atomic_json_write, "/config/.storage/unwetter_ki_settings.json", self._settings)
        self.async_write_ha_state()
        await self._coord.async_request_refresh()
