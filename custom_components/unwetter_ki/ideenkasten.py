"""v3.0.0: Gerät „Ideenkasten“ für das Dashboard: Vorschläge der Besucher lesen, vormerken, abhaken, löschen. Daten: vorschlaege.py."""
import logging
from datetime import timedelta
from homeassistant.components.button import ButtonEntity
from homeassistant.components.select import SelectEntity
from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.components.text import TextEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator, UpdateFailed
from . import vorschlaege
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
NICHTS, LISTE_MAX = "Bitte auswählen", 50
SENSOREN = [
    ("neu", "Neu", "mdi:lightbulb-on"),
    ("geplant", "Vorgemerkt", "mdi:pin"),
    ("erledigt", "Erledigt", "mdi:check-circle"),
    ("meldung", "Letzte Aktion", "mdi:message-text"),
]
KNOEPFE = [
    ("geplant", "Vormerken", "mdi:pin"),
    ("erledigt", "Abhaken", "mdi:check-circle"),
    ("loeschen", "Löschen", "mdi:delete"),
    ("hinzufuegen", "Eintragen", "mdi:plus"),
]


async def koordinator(hass):
    async def lesen():
        try: return await hass.async_add_executor_job(vorschlaege.uebersicht)
        except Exception as err: raise UpdateFailed(f"Vorschläge nicht lesbar: {err}") from err
    k = DataUpdateCoordinator(hass, _LOGGER, name="Ideenkasten", update_method=lesen, update_interval=timedelta(seconds=30))
    await k.async_refresh()
    return k


class _Basis(CoordinatorEntity):
    _attr_has_entity_name = True

    def __init__(self, hass, entry, key, name, icon):
        data = hass.data[DOMAIN][entry.entry_id]
        super().__init__(data["ideen"])
        self._key, self._wahl = key, data["ideen_wahl"]
        self._attr_name, self._attr_icon = name, icon
        self._attr_unique_id = f"{entry.entry_id}_ideen_{self.platform_art}_{key}"
        self._attr_device_info = {"identifiers": {(DOMAIN, f"{entry.entry_id}_ideen")}, "name": "Ideenkasten", "manufacturer": "Micabu KI"}

    @property
    def liste(self):
        return (self.coordinator.data or {}).get("liste") or []

    def gewaehlt(self):
        return next((v for v in self.liste if v["nr"] == self._wahl.get("nr")), None)


class IdeenSensor(_Basis, SensorEntity):
    platform_art = "sensor"
    _unrecorded_attributes = frozenset({"liste"})

    def __init__(self, hass, entry, key, name, icon):
        super().__init__(hass, entry, key, name, icon)
        if key != "meldung":
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        if self._key == "meldung":
            return self._wahl.get("meldung", "Noch keine Aktion")[:255]
        return (self.coordinator.data or {}).get(self._key)

    @property
    def extra_state_attributes(self):
        return {"liste": self.liste[:LISTE_MAX], "gesamt": len(self.liste)} if self._key == "neu" else None


class IdeenAuswahl(_Basis, SelectEntity):
    platform_art = "select"
    _unrecorded_attributes = frozenset({"vorschlag", "options"})

    @staticmethod
    def _text(v):
        return f"{v['nr']} · {v['text'][:45]}{'…' if len(v['text']) > 45 else ''}"

    @property
    def options(self):
        return [NICHTS] + [self._text(v) for v in self.liste]

    @property
    def current_option(self):
        v = self.gewaehlt()
        return self._text(v) if v else NICHTS

    @property
    def extra_state_attributes(self):
        return {"vorschlag": self.gewaehlt()}

    async def async_select_option(self, option):
        self._wahl["nr"] = next((v["nr"] for v in self.liste if self._text(v) == option), None)
        self.coordinator.async_update_listeners()


class IdeenKnopf(_Basis, ButtonEntity):
    platform_art = "button"

    async def async_press(self):
        v, lauf = self.gewaehlt(), self.hass.async_add_executor_job
        if self._key == "hinzufuegen":
            text = await lauf(vorschlaege.von_hand, self._wahl.get("text", ""))
            if text.startswith("Eingetragen"):
                self._wahl.pop("text", None)
        elif not v:
            text = "Bitte zuerst einen Vorschlag auswählen."
        elif self._key == "loeschen":
            text = await lauf(vorschlaege.loesche, v["nr"])
        else:
            text = await lauf(vorschlaege.setze_status, v["nr"], self._key)
        self._wahl["meldung"] = text
        await self.coordinator.async_refresh()
        self.coordinator.async_update_listeners()


class IdeenFeld(_Basis, TextEntity):
    platform_art = "text"
    _attr_native_max = 255

    @property
    def native_value(self):
        return self._wahl.get("text", "")

    async def async_set_value(self, value):
        self._wahl["text"] = value.strip()
        self.async_write_ha_state()


def sensoren(hass, entry):
    return [IdeenSensor(hass, entry, *x) for x in SENSOREN]


def auswahl(hass, entry):
    return [IdeenAuswahl(hass, entry, "auswahl", "Ausgewählter Vorschlag", "mdi:lightbulb-question")]


def knoepfe(hass, entry):
    return [IdeenKnopf(hass, entry, *x) for x in KNOEPFE]


def felder(hass, entry):
    return [IdeenFeld(hass, entry, "text", "Neuer Eintrag", "mdi:pencil")]
