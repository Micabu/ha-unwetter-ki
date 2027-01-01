import voluptuous as vol
import requests
from homeassistant import config_entries
from homeassistant.core import callback
from .const import (
    DOMAIN, CONF_ORT, CONF_LAT, CONF_LON, CONF_RADIUS_KM,
    CONF_TG_TOKEN, CONF_TG_CHAT, CONF_GITHUB_REPO, CONF_GITHUB_TOKEN, DEFAULT_RADIUS, CONF_HEARTBEAT_URL, CONF_TG_MENTIONS, CONF_HA_NOTIFY, CONF_TG_TEST_CHAT, CONF_BARK_KEYS, CONF_NTFY_TOPIC
)

class UnwetterKiConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self):
        self._treffer = {}
        self._basis_daten = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return UnwetterKiOptionsFlow()

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            treffer = await self.hass.async_add_executor_job(self._suche_orte, user_input[CONF_ORT])
            if not treffer:
                errors["base"] = "ort_nicht_gefunden"
            else:
                self._treffer = treffer
                self._basis_daten = user_input
                return await self.async_step_feinjustierung()

        schema = vol.Schema({
            vol.Required(CONF_ORT, default="Sünzhausen"): str,
            vol.Required(CONF_RADIUS_KM, default=DEFAULT_RADIUS): vol.All(vol.Coerce(float), vol.Range(min=1.0, max=15.0)),
            vol.Optional(CONF_TG_TOKEN, default=""): str,
            vol.Optional(CONF_TG_CHAT, default=""): str,
            vol.Optional(CONF_TG_TEST_CHAT, default=""): str,
            vol.Optional(CONF_GITHUB_REPO, default=""): str,
            vol.Optional(CONF_GITHUB_TOKEN, default=""): str,
            vol.Optional(CONF_TG_MENTIONS, default=""): str,
            vol.Optional(CONF_HA_NOTIFY, default=""): str,
            vol.Optional(CONF_BARK_KEYS, default=""): str,
            vol.Optional(CONF_NTFY_TOPIC, default=""): str,
            vol.Optional(CONF_HEARTBEAT_URL, default=""): str,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_feinjustierung(self, user_input=None):
        erster_key = list(self._treffer.keys())[0]
        if user_input is not None:
            auswahl = self._treffer[user_input["auswahl"]]
            name = user_input.get("anzeigename") or auswahl["kurz"]
            daten = {**self._basis_daten, CONF_ORT: name, CONF_LAT: float(user_input[CONF_LAT]), CONF_LON: float(user_input[CONF_LON])}
            return self.async_create_entry(title=f"Unwetter-KI ({name})", data=daten)

        erster = self._treffer[erster_key]
        schema = vol.Schema({
            vol.Required("auswahl", default=erster_key): vol.In(list(self._treffer.keys())),
            vol.Required("anzeigename", default=erster["kurz"]): str,
            vol.Required(CONF_LAT, default=erster["lat"]): vol.Coerce(float),
            vol.Required(CONF_LON, default=erster["lon"]): vol.Coerce(float),
        })
        return self.async_show_form(step_id="feinjustierung", data_schema=schema)

    def _suche_orte(self, ort_name):
        ergebnisse = {}
        try:
            host = "geocoding-api." + "open-meteo.com"
            res = requests.get(f"https://{host}/v1/search", params={"name": ort_name, "count": 8, "language": "de"}, timeout=10).json()
            for r in res.get("results", []):
                admin = " · ".join(x for x in [r.get("admin3"), r.get("admin2"), r.get("admin1"), r.get("country")] if x)
                label = f"{r['name']} ({admin}) [{r['latitude']:.4f}, {r['longitude']:.4f}]"
                ergebnisse[label] = {"lat": float(r["latitude"]), "lon": float(r["longitude"]), "kurz": r["name"]}
        except Exception:
            pass
        return ergebnisse

class UnwetterKiOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        if user_input is not None:
            self.hass.config_entries.async_update_entry(self.config_entry, data={**self.config_entry.data, **user_input})
            self.hass.async_create_task(
                self.hass.config_entries.async_reload(self.config_entry.entry_id))
            return self.async_create_entry(title="", data={})

        d = self.config_entry.data
        schema = vol.Schema({
            vol.Required(CONF_RADIUS_KM, default=d.get(CONF_RADIUS_KM, DEFAULT_RADIUS)): vol.All(vol.Coerce(float), vol.Range(min=1.0, max=15.0)),
            vol.Optional(CONF_TG_TOKEN, default=d.get(CONF_TG_TOKEN, "")): str,
            vol.Optional(CONF_TG_CHAT, default=d.get(CONF_TG_CHAT, "")): str,
            vol.Optional(CONF_TG_TEST_CHAT, default=d.get(CONF_TG_TEST_CHAT, "")): str,
            vol.Optional(CONF_GITHUB_REPO, default=d.get(CONF_GITHUB_REPO, "")): str,
            vol.Optional(CONF_GITHUB_TOKEN, default=d.get(CONF_GITHUB_TOKEN, "")): str,
            vol.Optional(CONF_TG_MENTIONS, default=d.get(CONF_TG_MENTIONS, "")): str,
            vol.Optional(CONF_HA_NOTIFY, default=d.get(CONF_HA_NOTIFY, "")): str,
            vol.Optional(CONF_BARK_KEYS, default=d.get(CONF_BARK_KEYS, "")): str,
            vol.Optional(CONF_NTFY_TOPIC, default=d.get(CONF_NTFY_TOPIC, "")): str,
            vol.Optional(CONF_HEARTBEAT_URL, default=d.get(CONF_HEARTBEAT_URL, "")): str,
        })
        return self.async_show_form(step_id="init", data_schema=schema)
