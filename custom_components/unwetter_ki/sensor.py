import json
from homeassistant.helpers.entity import Entity
from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import DOMAIN, CONF_ORT

SENSOREN = [
    ("ampel", "Gesamt-Ampel", None, "mdi:traffic-light", False),
    ("ki_entscheidung", "KI-Entscheidung & Begründung", None, "mdi:brain", False),
    ("spritz_ampel", "Spritz-Ampel (Acker)", None, "mdi:tractor", False),
    ("erosions_risiko", "Erosions- & Abspülrisiko", None, "mdi:landslide", False),
    ("regen_risiko", "KI Regen-Risiko", "%", "mdi:weather-pouring", True),
    ("sturm_risiko", "KI Wind/Sturm-Risiko", "%", "mdi:weather-windy", True),
    ("hagel_risiko", "KI Hagel-Risiko", "%", "mdi:weather-hail", True),
    ("blitz_risiko", "KI Blitz-Risiko", "%", "mdi:weather-lightning", True),
    ("boeen", "Max. Windböen", "km/h", "mdi:windsock", True),
    ("bodensaettigung", "Bodensättigung", "%", "mdi:water-percent", True),
    ("regen_dauer", "Regendauer am Stück", "Std.", "mdi:timer-sand", True),
    ("regen_3h", "Regen-Vorschau (3h)", "mm", "mdi:weather-rainy", True),
    ("modell_check", "Wettermodell-Abgleich", None, "mdi:weather-cloudy-clock", False),
    ("aktualisiert", "Letztes KI-Update (Watchdog)", None, "mdi:clock-check", False),
]

async def async_setup_entry(hass, entry, async_add_entities):
    coord = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    async_add_entities([UnwetterKiSensor(coord, entry, k, n, u, ic, st) for k, n, u, ic, st in SENSOREN])

class UnwetterKiSensor(CoordinatorEntity, SensorEntity):
    def __init__(self, coordinator, entry, key, name, unit, icon, is_stat):
        super().__init__(coordinator)
        self._key = key
        self._attr_name = f"{entry.data[CONF_ORT]} {name}"
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_native_unit_of_measurement = unit
        self._attr_icon = icon
        if is_stat: self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": f"Unwetter-KI ({entry.data[CONF_ORT]})", "manufacturer": "Micabu KI"}

    @property
    def native_value(self):
        d = self.coordinator.data
        if not d: return None
        g, sp, ag = d["gefahren_index"], d["spitzenwerte_trichter"], d.get("agrar", {})
        m = {"ampel": d["ampel"], "ki_entscheidung": (d.get("ki_begruendung") or "")[:250], "spritz_ampel": ag.get("spritzwetter"), "erosions_risiko": ag.get("erosions_risiko"), "regen_risiko": g["regen_prozent"], "sturm_risiko": g["sturm_prozent"], "hagel_risiko": g["hagel_prozent"], "blitz_risiko": g["blitz_gewitter_prozent"], "boeen": sp["max_boeen_kmh"], "bodensaettigung": sp["bodensaettigung_prozent"], "regen_dauer": sp["regen_dauer_std"], "regen_3h": sp["regen_3h_mm"], "modell_check": d["modell_check"], "aktualisiert": d["aktualisiert"]}
        return m.get(self._key)


class UnwetterKiLernLogSensor(Entity):
    def __init__(self, entry):
        self._attr_name = f"{entry.data[CONF_ORT]} KI-Lern-Protokoll"
        self._attr_unique_id = f"{entry.entry_id}_lern_log"
        self._attr_icon = "mdi:brain"
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": f"Unwetter-KI ({entry.data[CONF_ORT]})", "manufacturer": "Micabu KI"}

    @property
    def state(self):
        try:
            with open("/config/.storage/unwetter_ki_lern_log.json") as f:
                return json.load(f).get("info", "Noch kein Training absolviert")
        except Exception:
            return "Noch kein Training absolviert"
