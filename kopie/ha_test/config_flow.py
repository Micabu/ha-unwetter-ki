import os
from homeassistant import config_entries
from .const import DOMAIN
from .helfer import TOKEN_DATEI


class TestFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if not await self.hass.async_add_executor_job(os.path.exists, TOKEN_DATEI):
            return self.async_abort(reason="token_fehlt")
        return self.async_create_entry(title="Wächter-Test", data={})
