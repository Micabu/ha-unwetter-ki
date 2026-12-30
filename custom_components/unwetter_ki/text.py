from . import teilnehmer, ideenkasten

async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(teilnehmer.felder(hass, entry) + ideenkasten.felder(hass, entry))
