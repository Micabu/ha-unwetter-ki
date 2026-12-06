from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import DOMAIN, CONF_ORT

SENSOREN = [
    ("ampel", "Gesamt-Ampel", None, "mdi:traffic-light"),
    ("regen_risiko", "KI Regen-Risiko", "%", "mdi:weather-pouring"),
    ("bodensaettigung", "Bodensättigung", "%", "mdi:water-percent"),
    ("regen_dauer", "Regendauer am Stück", "Std.", "mdi:timer-sand"),
    ("regen_3h", "Regen-Vorschau (3h)", "mm", "mdi:weather-rainy"),
    ("modell_check", "Wettermodell-Abgleich", None, "mdi:weather-cloudy-clock"),
    ("aktualisiert", "Letztes KI-Update (Watchdog)", None, "mdi:clock-check"),
]

async def async_setup_entry(hass, entry, async_add_entities):
    coord = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    async_add_entities([UnwetterKiSensor(coord, entry, key, name, unit, icon) for key, name, unit, icon in SENSOREN])

class UnwetterKiSensor(CoordinatorEntity, SensorEntity):
    def __init__(self, coordinator, entry, key, name, unit, icon):
        super().__init__(coordinator)
        self._key = key
        self._attr_name = f"{entry.data[CONF_ORT]} {name}"
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_native_unit_of_measurement = unit
        self._attr_icon = icon
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": f"Unwetter-KI ({entry.data[CONF_ORT]})", "manufacturer": "Micabu KI"}

    @property
    def native_value(self):
        d = self.coordinator.data
        if not d:
            return None
        if self._key == "ampel": return d["ampel"]
        if self._key == "regen_risiko": return d["gefahren_index"]["regen_prozent"]
        if self._key == "bodensaettigung": return d["spitzenwerte_trichter"]["bodensaettigung_prozent"]
        if self._key == "regen_dauer": return d["spitzenwerte_trichter"]["regen_dauer_std"]
        if self._key == "regen_3h": return d["spitzenwerte_trichter"]["regen_3h_mm"]
        if self._key == "modell_check": return d["modell_check"]
        if self._key == "aktualisiert": return d["aktualisiert"]
        return None
