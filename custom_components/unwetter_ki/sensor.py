import json
from homeassistant.components.sensor import SensorEntity, SensorStateClass, SensorDeviceClass
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from . import teilnehmer, ideenkasten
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
    ("plausi", "Plausibilitäts-Check (Kontrolllicht)", None, "mdi:check-decagram", False),
    ("glatteis", "Glätte-Gefahr", None, "mdi:snowflake-alert", True),
    ("uv", "UV-Belastung", None, "mdi:white-balance-sunny", True),
    ("waldbrand", "Waldbrand-Gefahr", None, "mdi:pine-tree-fire", True),
    ("hitze", "Hitze", None, "mdi:thermometer-high", True),
    ("spaetfrost", "Spätfrost", None, "mdi:snowflake-thermometer", True),
    ("temperatur", "Temperatur (Messung)", "°C", "mdi:thermometer", True),
    ("uv_index", "UV-Index (heute max.)", "UV", "mdi:sun-wireless", True),
    ("besucher", "Webseiten-Aufrufe", "Aufrufe", "mdi:account-eye", True),
    ("lern_log", "KI-Lern-Protokoll", None, "mdi:brain", False),
    ("ki_justage_bodensattigung", "KI-Justage: Bodensättigung", "%", "mdi:water-percent", True),
    ("ki_justage_boden_verkrustung", "KI-Justage: Boden-Verkrustung", "%", "mdi:landslide", True),
    ("ki_justage_regen_hinweis_3h", "KI-Justage: Regen-Hinweis 3h", "mm", "mdi:weather-rainy", True),
    ("ki_justage_starkregen_1h", "KI-Justage: Starkregen 1h", "mm", "mdi:weather-pouring", True),
    ("ki_justage_dauerregen_3h", "KI-Justage: Dauerregen 3h", "mm", "mdi:waves-arrow-up", True),
    ("ki_justage_sturm_hinweis", "KI-Justage: Sturm-Hinweis", "km/h", "mdi:weather-windy", True),
    ("ki_justage_sturm_alarm", "KI-Justage: Sturm-Alarm", "km/h", "mdi:windsock", True),
    # v2.8.0 Wächter-KI (nur Home Assistant)
    ("waechter_note", "Wächter-KI: Prüfnote (gestern)", "Punkte", "mdi:shield-check", True),
    ("waechter_vertrauen", "Wächter-KI: Vertrauen in die Ampel", "%", "mdi:shield-half-full", True),
    ("waechter_archiv", "Wächter-Archiv: Bericht", "Punkte", "mdi:archive-eye", False),
    ("treffer_icon_d2", "Treffsicherheit ICON-D2 (30 Tage)", "%", "mdi:bullseye-arrow", True),
    ("treffer_ecmwf_ifs025", "Treffsicherheit ECMWF (30 Tage)", "%", "mdi:bullseye-arrow", True),
    ("treffer_gfs_seamless", "Treffsicherheit GFS (30 Tage)", "%", "mdi:bullseye-arrow", True),
    ("radar_vorschau", "Radar-Vorschau nächste Stunde", "mm", "mdi:radar", True),
    # v2.9.0 Lernen in allen Sparten
    ("waechter_sparten", "Wächter-KI: Gelerntes (alle Sparten)", None, "mdi:school", False),
    ("waechter_pegel_vorschlag", "Pegel-Vorschläge für Flut-Tage", "Vorschläge", "mdi:waves-arrow-up", False),
]

GEFAHREN = ("glatteis", "uv", "waldbrand", "hitze", "spaetfrost")
MIN_REGENSTUNDEN = 5
STUFE_ZAHL = {"GRUEN": 0, "GELB": 1, "ORANGE": 2, "ROT": 3}

async def async_setup_entry(hass, entry, async_add_entities):
    coord = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    data = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([UnwetterKiSensor(coord, entry, k, n, u, ic, st, data) for k, n, u, ic, st in SENSOREN])
    async_add_entities(teilnehmer.sensoren(hass, entry) + ideenkasten.sensoren(hass, entry))

class UnwetterKiSensor(CoordinatorEntity, SensorEntity):
    def __init__(self, coordinator, entry, key, name, unit, icon, is_stat, data=None):
        super().__init__(coordinator)
        self._key, self._data = key, data if data is not None else {}
        self._attr_has_entity_name = True
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_native_unit_of_measurement = unit
        self._attr_icon = icon
        if key == "temperatur": self._attr_device_class = SensorDeviceClass.TEMPERATURE
        if is_stat: self._attr_state_class = SensorStateClass.TOTAL_INCREASING if key == "besucher" else SensorStateClass.MEASUREMENT
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": f"Unwetter-KI ({entry.data[CONF_ORT]})", "manufacturer": "Micabu KI"}

    @property
    def native_value(self):
        d = self.coordinator.data
        if not d: return None
        if self._key == "lern_log":
            try:
                return (d.get("lern_log") or {}).get("info", "Noch kein Training")
            except Exception:
                return "Noch kein Training (Datei fehlt)"
        if self._key.startswith("ki_justage_"):
            ki_data = d.get("ki_justage") or {}
            key_map = {"ki_justage_bodensattigung":"boden_schwelle_ki","ki_justage_boden_verkrustung":"boden_trocken_ki","ki_justage_regen_hinweis_3h":"regen_hinweis_ki","ki_justage_starkregen_1h":"regen_1h_alarm_ki","ki_justage_dauerregen_3h":"regen_alarm_ki","ki_justage_sturm_hinweis":"sturm_hinweis_ki","ki_justage_sturm_alarm":"sturm_alarm_ki"}
            return ki_data.get(key_map.get(self._key, ""), 0.0)
            if False:
                return 0.0
        if self._key.startswith(("waechter_", "treffer_", "radar_vorschau")):
            return self._waechter_wert(d)
        g, sp, ag = d["gefahren_index"], d["spitzenwerte_trichter"], d.get("agrar", {})
        m = {
            "ampel": d["ampel"], "ki_entscheidung": (d.get("ki_begruendung") or "")[:250],
            "spritz_ampel": ag.get("spritzwetter"), "erosions_risiko": ag.get("erosions_risiko"),
            "regen_risiko": g["regen_prozent"], "sturm_risiko": g["sturm_prozent"],
            "hagel_risiko": g["hagel_prozent"], "blitz_risiko": g["blitz_gewitter_prozent"],
            "boeen": sp["max_boeen_kmh"], "bodensaettigung": sp["bodensaettigung_prozent"],
            "regen_dauer": sp["regen_dauer_std"], "regen_3h": sp["regen_3h_mm"],
            "modell_check": d["modell_check"], "aktualisiert": d["aktualisiert"],
            "plausi": (d.get("plausi") or {}).get("stufe"),
            "besucher": d.get("besucher"),
            "temperatur": (d.get("station") or {}).get("temp") if (d.get("station") or {}).get("temp") is not None else (d.get("agrar") or {}).get("temp"),
            "uv_index": (d.get("agrar") or {}).get("uv"),
            **{k: STUFE_ZAHL.get(((d.get("gefahren_check") or {}).get(k) or {}).get("stufe")) for k in GEFAHREN}
        }
        return m.get(self._key)

    @property
    def extra_state_attributes(self):
        if self._key == "plausi" and self.coordinator.data:
            pl = self.coordinator.data.get("plausi") or {}
            return {"text": pl.get("text", ""), **{x["check"]: f"{x['stufe']}: {x['text']}" for x in pl.get("pruefungen", [])}}
        if self._key == "temperatur" and self.coordinator.data:
            st = self.coordinator.data.get("station") or {}
            return {"quelle": f"DWD-Station {st.get('name', 'Weihenstephan')}" if st.get("temp") is not None else "Wettermodell (Station nicht erreichbar)"}
        if self._key == "uv_index":
            return {"quelle": "Open-Meteo Vorhersage, Tageshöchstwert (keine UV-Messstation in der Nähe)"}
        if self._key in GEFAHREN and self.coordinator.data:
            g = ((self.coordinator.data.get("gefahren_check") or {}).get(self._key)) or {}
            return {"stufe": g.get("stufe", ""), "text": g.get("text", ""), "skala": "0 = Grün, 1 = Gelb, 2 = Orange, 3 = Rot"}
        if self._key == "lern_log" and self.coordinator.data:
            return {"details": (self.coordinator.data.get("lern_log") or {}).get("raw_output", "")}
        if self._key.startswith(("waechter_", "treffer_", "radar_vorschau")) and self.coordinator.data:
            return self._waechter_attr(self.coordinator.data)
        return None

    # --- v2.8.0 Wächter-KI ---
    def _waechter_wert(self, d):
        w = d.get("_ha") or {}
        b = w.get("bericht") or {}
        if self._key == "waechter_note": return b.get("note")
        if self._key == "waechter_vertrauen": return w.get("vertrauen_pct")
        if self._key == "waechter_archiv": return (self._data.get("archiv_bericht") or {}).get("note")
        if self._key == "radar_vorschau": return w.get("radar_vorschau_max_mm")
        if self._key == "waechter_sparten": return (w.get("sparten_lernen") or {}).get("stand") or "Noch nichts gelernt"
        if self._key == "waechter_pegel_vorschlag": return len(w.get("pegel_vorschlaege") or [])
        if self._key.startswith("treffer_"):
            guete = (((b.get("modellgewichte") or {}).get("guete")) or {}).get(self._key[8:]) or {}
            if self._regenstunden(b) < MIN_REGENSTUNDEN:
                return None  # v3.0.0: aus 1-4 Regenstunden entstanden Werte wie 100/0/0 %
            return round(guete["csi"] * 100) if guete.get("csi") is not None else None
        return None

    @staticmethod
    def _regenstunden(b):
        return (b.get("modellgewichte") or {}).get("regenstunden") or 0

    def _waechter_attr(self, d):
        w = d.get("_ha") or {}
        b = w.get("bericht") or {}
        if self._key.startswith("treffer_"):
            n = self._regenstunden(b)
            return {"regenstunden": n, "hinweis": "" if n >= MIN_REGENSTUNDEN else f"Noch zu wenig Daten ({n} von {MIN_REGENSTUNDEN} Regenstunden)"}
        if self._key == "waechter_note":
            return {"datum": b.get("datum"), "stufe": b.get("stufe"), "punkte": b.get("punkte"), "verfuegbarkeit_pct": b.get("verfuegbarkeit_pct")}
        if self._key == "waechter_vertrauen":
            gi = w.get("gewichte_info") or {}
            return {"gruende": w.get("vertrauen_gruende"), "aehnliche_lagen": (w.get("analog") or {}).get("text"),
                    "zeugnis": w.get("zeugnis"), "hochgestuft": w.get("hochgestuft"), "radar_quelle": w.get("radar_quelle"),
                    "ausreisser": w.get("ausreisser"), "modellgewichte": w.get("gewichte"),
                    "anteil_messung_pct": gi.get("anteil_messung_pct", 0), "regenstunden_30_tage": gi.get("regenstunden", 0)}
        if self._key == "waechter_archiv":
            a = self._data.get("archiv_bericht") or {}
            return {k: v for k, v in a.items() if k != "note"} or {"bericht": "Noch kein Bericht. Der erste kommt morgen um 06:05 Uhr."}
        if self._key == "waechter_sparten":
            sp = w.get("sparten_lernen") or {}
            k = sp.get("korrektur") or {}
            return {"gelernt": sp.get("text") or "Der erste Lernlauf kommt morgen um 06:05 Uhr.",
                    "temperatur_korrektur_nacht": k.get("temp_nacht"), "temperatur_korrektur_tag": k.get("temp_tag"),
                    "boeen_faktor": k.get("boeen_faktor"), "pegel": sp.get("pegel"), "glaette_abgleich_dwd": sp.get("glaette"),
                    "waldbrand_abgleich_dwd": sp.get("waldbrand")}
        if self._key == "waechter_pegel_vorschlag":
            v = w.get("pegel_vorschlag")
            return {"aeltester_vorschlag": (f"{v['datum'][8:10]}.{v['datum'][5:7]}.{v['datum'][:4]}: {v['station']} +{v['anstieg_cm']} cm in 24 h, "
                                           f"Regen {v['regen_mm']} mm. War das ein Flut-Tag?") if v else "Kein offener Vorschlag",
                    "alle": w.get("pegel_vorschlaege") or []}
        if self._key == "radar_vorschau":
            return {"quelle": w.get("radar_quelle"), **{n: f"{v.get('naechste_60min_mm')} mm (jetzt {v.get('jetzt_mm_h')} mm/h, Stand {v.get('stand')})"
                                                        for n, v in (d.get("radar_vorschau") or {}).items()}}
        return None
