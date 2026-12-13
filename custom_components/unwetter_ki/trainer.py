import os
import json
import logging
import subprocess
from datetime import datetime, timedelta

_LOGGER = logging.getLogger(__name__)
ORDNER = os.path.dirname(os.path.abspath(__file__))
EVENTS_DATEI = os.path.join(ORDNER, "gelernte_ereignisse.json")
LOG_DATEI = "/config/.storage/unwetter_ki_lern_log.json"
BASE = "/config/suenzhausen_ki"
VENV = f"{BASE}/venv/bin/python"

def lade_ereignisse():
    if os.path.exists(EVENTS_DATEI):
        try:
            return json.load(open(EVENTS_DATEI, "r", encoding="utf-8"))
        except Exception:
            pass
    return []

def melde_kritischen_tag():
    events = lade_ereignisse()
    jetzt = datetime.now()
    start = (jetzt - timedelta(hours=6)).strftime("%Y-%m-%d %H:%M")
    ende = (jetzt + timedelta(hours=6)).strftime("%Y-%m-%d %H:%M")
    events.append([start, ende])
    with open(EVENTS_DATEI, "w", encoding="utf-8") as f:
        json.dump(events, f, indent=2)
    return len(events)

def run_pipeline_in_background():
    """Startet die Pipeline komplett losgelöst im Hintergrund (blockiert HA nicht)."""
    try:
        # Popen startet den Wrapper asynchron. HA blockiert nicht!
        subprocess.Popen([VENV, f"{BASE}/pipeline_wrapper.py"], start_new_session=True)
        _LOGGER.warning("KI-Trainings-Pipeline im Hintergrund gestartet.")
    except Exception as e:
        _LOGGER.error(f"Fehler beim Starten der Pipeline: {e}")

def trainiere_modell_neu(lat=None, lon=None, settings=None):
    """Wird vom Button aufgerufen."""
    run_pipeline_in_background()
    return 1
