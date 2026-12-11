from homeassistant.components.switch import SwitchEntity
from .const import DOMAIN, CONF_ORT
from .helpers import _atomic_json_write

SWITCHES = [
    ("auto_lernen", "KI-Auto-Lernmodus", "mdi:brain", False),
    ("test_alarm_aktiv", "Jährlicher Testalarm aktiv", "mdi:calendar-check", True)
]

async def async_setup_entry(hass, entry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([UnwetterKiSwitch(data["coordinator"], data["settings"], entry, k, n, ic, default) for k, n, ic, default in SWITCHES])

class UnwetterKiSwitch(SwitchEntity):
    def __init__(self, coord, settings, entry, key, name, icon, default):
        self._coord, self._settings, self._key = coord, settings, key
        self._default = default
        self._attr_name = f"{entry.data[CONF_ORT]} {name}"
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_icon = icon
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": f"Unwetter-KI ({entry.data[CONF_ORT]})", "manufacturer": "Micabu KI"}

    @property
    def is_on(self) -> bool:
        return self._settings.get(self._key, self._default)

    async def async_turn_on(self, **kwargs):
        self._settings[self._key] = True
        await self.hass.async_add_executor_job(_atomic_json_write, "/config/.storage/unwetter_ki_settings.json", self._settings)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        self._settings[self._key] = False
        await self.hass.async_add_executor_job(_atomic_json_write, "/config/.storage/unwetter_ki_settings.json", self._settings)
        self.async_write_ha_state()
