from homeassistant.components.switch import SwitchEntity
from .const import DOMAIN, CONF_ORT
from .helpers import _atomic_json_write

async def async_setup_entry(hass, entry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([UnwetterKiSwitch(data["coordinator"], data["settings"], entry)])

class UnwetterKiSwitch(SwitchEntity):
    def __init__(self, coord, settings, entry):
        self._coord, self._settings = coord, settings
        self._attr_name = f"{entry.data[CONF_ORT]} KI-Auto-Lernmodus"
        self._attr_unique_id = f"{entry.entry_id}_auto_lernen"
        self._attr_icon = "mdi:brain"
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": f"Unwetter-KI ({entry.data[CONF_ORT]})", "manufacturer": "Micabu KI"}

    @property
    def is_on(self) -> bool:
        return self._settings.get("ki_auto_lernen", False)

    async def async_turn_on(self, **kwargs):
        self._settings["ki_auto_lernen"] = True
        await self.hass.async_add_executor_job(_atomic_json_write, "/config/.storage/unwetter_ki_settings.json", self._settings)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        self._settings["ki_auto_lernen"] = False
        await self.hass.async_add_executor_job(_atomic_json_write, "/config/.storage/unwetter_ki_settings.json", self._settings)
        self.async_write_ha_state()
