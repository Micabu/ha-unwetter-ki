import voluptuous as vol
import requests
from homeassistant import config_entries
from .const import (
    DOMAIN, CONF_ORT, CONF_LAT, CONF_LON, CONF_RADIUS_KM,
    CONF_GITHUB_REPO, CONF_GITHUB_TOKEN, CONF_NTFY_TOPIC, DEFAULT_RADIUS
)

class UnwetterKiConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            ort = user_input[CONF_ORT]
            lat, lon, voller_name = await self.hass.async_add_executor_job(self._suche_ort, ort)
            if lat is None:
                errors["base"] = "ort_nicht_gefunden"
            else:
                user_input[CONF_LAT] = lat
                user_input[CONF_LON] = lon
                return self.async_create_entry(title=f"Unwetter-KI ({voller_name})", data=user_input)

        schema = vol.Schema({
            vol.Required(CONF_ORT, default="Sünzhausen"): str,
            vol.Required(CONF_RADIUS_KM, default=DEFAULT_RADIUS): vol.All(vol.Coerce(float), vol.Range(min=1.0, max=15.0)),
            vol.Optional(CONF_GITHUB_REPO, default=""): str,
            vol.Optional(CONF_GITHUB_TOKEN, default=""): str,
            vol.Optional(CONF_NTFY_TOPIC, default=""): str,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    def _suche_ort(self, ort_name):
        try:
            url = "https://geocoding-api." + "https://open-meteo.com"
            res = requests.get(url, params={"name": ort_name, "count": 1, "language": "de"}, timeout=10).json()
            if "results" in res and len(res["results"]) > 0:
                r = res["results"][0]
                name = f"{r['name']} ({r.get('admin3', r.get('admin1', ''))})"
                return float(r["latitude"]), float(r["longitude"]), name
        except Exception:
            pass
        return None, None
