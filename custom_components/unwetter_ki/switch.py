from homeassistant.components.switch import SwitchEntity
from . import teilnehmer
from .const import DOMAIN, CONF_ORT
from .helpers import _atomic_json_write

SWITCHES = [
    ("auto_lernen", "KI-Auto-Lernmodus", "mdi:brain", False),
    ("test_alarm_aktiv", "Jährlicher Testalarm aktiv", "mdi:calendar-check", True),
    ("lock_boden_schwelle", "KI-Sperre: Bodensättigung", "mdi:lock", False),
    ("lock_boden_trocken", "KI-Sperre: Bodenverkrustung", "mdi:lock", False),
    ("lock_regen_hinweis", "KI-Sperre: Regen Hinweis 3h", "mdi:lock", False),
    ("lock_regen_1h", "KI-Sperre: Starkregen 1h", "mdi:lock", False),
    ("lock_regen_3h", "KI-Sperre: Dauerregen 3h", "mdi:lock", False),
    ("lock_sturm_hinweis", "KI-Sperre: Sturm Hinweis", "mdi:lock", False),
    ("lock_sturm_alarm", "KI-Sperre: Sturm Alarm", "mdi:lock", False),
    # v2.8.0 Wächter-KI
    ("waechter_gewichte", "Wächter-KI: Wettermodelle nach Treffsicherheit gewichten", "mdi:scale-balance", True),
    ("waechter_hochstufen", "Wächter-KI: darf Ampel auf GELB hochstufen", "mdi:shield-alert", False),
    ("waechter_nachricht", "Wächter-KI: Tagesbericht als Nachricht an mich", "mdi:message-badge", True),
    # v2.9.1 (Testplan T14/E15): Nachrichten nur an den Test-Chat, Webseite zeigt TESTBETRIEB
    ("testmodus", "Testmodus (nur Test-Chat, Webseite zeigt TEST)", "mdi:test-tube", False),
]

async def async_setup_entry(hass, entry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([UnwetterKiSwitch(data["coordinator"], data["settings"], entry, k, n, ic, default) for k, n, ic, default in SWITCHES])
    async_add_entities(teilnehmer.schalter(hass, entry))

class UnwetterKiSwitch(SwitchEntity):
    def __init__(self, coord, settings, entry, key, name, icon, default):
        self._coord, self._settings, self._key = coord, settings, key
        self._default = default
        self._attr_has_entity_name = True
        self._attr_name = name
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
        if self._key == "testmodus":
            await self._coord.async_request_refresh()

    async def async_turn_off(self, **kwargs):
        self._settings[self._key] = False
        if self._key == "testmodus":
            self._settings["test_lage"] = "Keine"  # künstliche Lage beim Ausschalten immer zurücksetzen
        await self.hass.async_add_executor_job(_atomic_json_write, "/config/.storage/unwetter_ki_settings.json", self._settings)
        self.async_write_ha_state()
        if self._key == "testmodus":
            await self._coord.async_request_refresh()
