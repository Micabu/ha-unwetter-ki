DOMAIN = "unwetter_ki"
CONF_ORT = "ort"
CONF_LAT = "latitude"
CONF_LON = "longitude"
CONF_RADIUS_KM = "radius_km"
CONF_TG_TOKEN = "telegram_token"
CONF_TG_CHAT = "telegram_chat_id"
CONF_GITHUB_REPO = "github_repo"
CONF_GITHUB_TOKEN = "github_token"
DEFAULT_RADIUS = 2.5

CONF_HEARTBEAT_URL = "heartbeat_url"
CONF_TG_MENTIONS = "telegram_mentions"
CONF_HA_NOTIFY = "ha_notify_service"
# v3.0.0: lauter Alarm auch bei stummem Handy, ohne Home Assistant auf dem Handy
CONF_BARK_KEYS = "bark_keys"    # iPhone: Geräteschlüssel mit Komma getrennt, der erste ist das Testgerät
CONF_NTFY_TOPIC = "ntfy_topic"  # Android: Kanalname
# v2.9.1 (Testplan E15): eigener Test-Chat, Testmodus und Test-Knöpfe senden nur dorthin
CONF_TG_TEST_CHAT = "telegram_test_chat_id"

# FIX K5: Gelernte Ereignisse & Modelle liegen außerhalb des Komponentenordners,
# damit install.sh (rm -rf), HACS-Updates und "git reset --hard" in /config/suenzhausen_ki
# (Git-Klon von suenzhausen-wetter) sie nicht überschreiben.
DATEN_DIR = "/config/unwetter_ki_daten"
DATEN_DATEIEN = ("gelernte_ereignisse.json", "hagel_ereignisse.json", "sturm_ereignisse.json",
                 "model.json", "model_flut.json", "model_hagel.json", "model_sturm.json")
