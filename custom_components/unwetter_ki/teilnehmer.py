"""v3.0.0: Gerät „Alarm-Teilnehmer“ für das Dashboard: sehen, wer für den lauten Alarm angemeldet ist, und alles per Knopf verwalten.

Daten und Aktionen kommen aus anmeldung.py. Schlüssel und Telegram-Kennungen erscheinen hier nie."""
from homeassistant.components.button import ButtonEntity
from homeassistant.components.select import SelectEntity
from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.components.switch import SwitchEntity
from homeassistant.components.text import TextEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from . import anmeldung
from .const import DOMAIN

NIEMAND = "Bitte auswählen"
SENSOREN = [
    ("gesamt", "Gesamt", "mdi:account-group"),
    ("iphone", "iPhones", "mdi:apple"),
    ("android", "Android-Handys", "mdi:android"),
    ("neu", "Neu in 7 Tagen", "mdi:account-plus"),
    ("probleme", "Probleme", "mdi:account-alert"),
    ("meldung", "Letzte Aktion", "mdi:message-text"),
]
KNOEPFE = [
    ("probe_einer", "Probealarm senden", "mdi:bell-ring"),
    ("entfernen", "Handy entfernen", "mdi:account-remove"),
    ("umbenennen", "Namen speichern", "mdi:rename"),
    ("probe_alle", "Probealarm an alle", "mdi:bullhorn"),
    ("hinzufuegen", "Handy eintragen", "mdi:account-plus"),
]
FELDER = [("name", "Name", "mdi:account-edit"), ("schluessel", "Bark-Schlüssel oder ntfy-Kanal", "mdi:key")]


class _Basis(CoordinatorEntity):
    _attr_has_entity_name = True

    def __init__(self, hass, entry, key, name, icon):
        self._data = hass.data[DOMAIN][entry.entry_id]
        super().__init__(self._data["teilnehmer"])
        self._entry, self._key, self._wahl = entry, key, self._data["teilnehmer_wahl"]
        self._attr_name, self._attr_icon = name, icon
        self._attr_unique_id = f"{entry.entry_id}_teilnehmer_{key}"
        self._attr_device_info = {"identifiers": {(DOMAIN, f"{entry.entry_id}_teilnehmer")}, "name": "Alarm-Teilnehmer", "manufacturer": "Micabu KI"}

    @property
    def liste(self):
        return (self.coordinator.data or {}).get("liste") or []

    def gewaehlt(self):
        """Ausgewähltes Handy. Ist es inzwischen abgemeldet, gibt es keine Auswahl mehr, damit nie das falsche getroffen wird."""
        return next((g for g in self.liste if g["nr"] == self._wahl.get("nr")), None)


class TeilnehmerSensor(_Basis, SensorEntity):
    _unrecorded_attributes = frozenset({"liste", "verlauf"})

    def __init__(self, hass, entry, key, name, icon):
        super().__init__(hass, entry, key, name, icon)
        if key != "meldung":
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        d = self.coordinator.data or {}
        if self._key == "meldung":
            return self._wahl.get("meldung", "Noch keine Aktion")[:255]
        return len(self.liste) if self._key == "gesamt" else d.get(self._key)

    @property
    def extra_state_attributes(self):
        d = self.coordinator.data or {}
        if self._key == "gesamt":
            return {"liste": self.liste, "verlauf": d.get("verlauf")}
        if self._key in ("iphone", "android"):
            return {"plaetze": d.get(f"max_{self._key}")}
        return None


class TeilnehmerAuswahl(_Basis, SelectEntity):
    @staticmethod
    def _text(g):
        return f"{g['nr']} · {g['name']} ({g['handy']})"

    @property
    def options(self):
        return [NIEMAND] + [self._text(g) for g in self.liste]

    @property
    def current_option(self):
        g = self.gewaehlt()
        return self._text(g) if g else NIEMAND

    @property
    def extra_state_attributes(self):
        return {"handy": self.gewaehlt()}

    async def async_select_option(self, option):
        self._wahl["nr"] = next((g["nr"] for g in self.liste if self._text(g) == option), None)
        self.coordinator.async_update_listeners()


class TeilnehmerKnopf(_Basis, ButtonEntity):
    async def async_press(self):
        g, w, lauf = self.gewaehlt(), self._wahl, self.hass.async_add_executor_job
        if self._key in ("probe_einer", "entfernen", "umbenennen") and not g:
            text = "Bitte zuerst ein Handy auswählen."
        elif self._key == "probe_einer":
            text = await lauf(anmeldung.probe_nr, g["nr"], self._data.get("cfg", self._entry.data))
        elif self._key == "entfernen":
            text = await lauf(anmeldung.entferne_nr, self._data.get("cfg", self._entry.data), g["nr"])
        elif self._key == "umbenennen":
            text = await lauf(anmeldung.benenne_um, g["nr"], w.pop("name", ""))
        elif self._key == "probe_alle":
            text = await lauf(anmeldung.probe_alle, self._data.get("cfg", self._entry.data))
        else:
            text = await lauf(anmeldung.von_hand, w.get("name", ""), w.get("schluessel", ""))
            if text.startswith("Eingetragen"):
                w.pop("name", None); w.pop("schluessel", None)
        w["meldung"] = text
        await self.coordinator.async_refresh()
        self.coordinator.async_update_listeners()


class TeilnehmerFeld(_Basis, TextEntity):
    _attr_native_max = 200

    @property
    def native_value(self):
        """Vom Schlüssel nur die letzten vier Zeichen zeigen: Zustände landen im Verlauf von Home Assistant."""
        t = self._wahl.get(self._key, "")
        return f"… {t[-4:]}" if t and self._key == "schluessel" else t

    async def async_set_value(self, value):
        if self._key != "schluessel" or not value.startswith("… "):
            self._wahl[self._key] = value.strip()
        self.async_write_ha_state()


class AnmeldungOffen(_Basis, SwitchEntity):
    @property
    def is_on(self):
        return (self.coordinator.data or {}).get("offen", True)

    async def _setze(self, offen):
        await self.hass.async_add_executor_job(anmeldung.setze_offen, offen)
        await self.coordinator.async_refresh()

    async def async_turn_on(self, **kwargs):
        await self._setze(True)

    async def async_turn_off(self, **kwargs):
        await self._setze(False)


def sensoren(hass, entry):
    return [TeilnehmerSensor(hass, entry, *x) for x in SENSOREN]


def auswahl(hass, entry):
    return [TeilnehmerAuswahl(hass, entry, "auswahl", "Ausgewähltes Handy", "mdi:cellphone-check")]


def knoepfe(hass, entry):
    return [TeilnehmerKnopf(hass, entry, *x) for x in KNOEPFE]


def felder(hass, entry):
    return [TeilnehmerFeld(hass, entry, *x) for x in FELDER]


def schalter(hass, entry):
    return [AnmeldungOffen(hass, entry, "offen", "Neue Anmeldungen annehmen", "mdi:door-open")]
