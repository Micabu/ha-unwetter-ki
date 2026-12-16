import os
import json
import logging
import subprocess
from datetime import datetime, timedelta

_LOGGER = logging.getLogger(__name__)
from .const import DATEN_DIR
from .helpers import daten_pfad, _atomic_json_write, EVENTS_LOCK

# FIX K5: Ereignisse in DATEN_DIR (überlebt Updates); Lesen mit Fallback auf die Vorlage
EVENTS_DATEI = os.path.join(DATEN_DIR, "gelernte_ereignisse.json")
LOG_DATEI = "/config/.storage/unwetter_ki_lern_log.json"
BASE = "/config/suenzhausen_ki"
VENV = f"{BASE}/venv/bin/python"

def lade_ereignisse():
    try:
        return json.load(open(daten_pfad("gelernte_ereignisse.json"), "r", encoding="utf-8"))
    except Exception:
        return []

def melde_kritischen_tag():
    # Lock + atomar: kein Datenverlust parallel zum Telegram-Poll
    with EVENTS_LOCK:
        events = lade_ereignisse()
        jetzt = datetime.now()
        start = (jetzt - timedelta(hours=6)).strftime("%Y-%m-%d %H:%M")
        ende = (jetzt + timedelta(hours=6)).strftime("%Y-%m-%d %H:%M")
        events.append([start, ende])
        os.makedirs(DATEN_DIR, exist_ok=True)
        _atomic_json_write(EVENTS_DATEI, events)
    return len(events)

START_DATEI = "/config/.storage/unwetter_ki_pipeline_start.json"
SPERRE_SEK = 1800  # kein zweiter Start innerhalb von 30 min (03:00-Plan + Button/Telegram/alte Automation)

def run_pipeline_in_background():
    """Startet die Pipeline komplett losgelöst im Hintergrund (blockiert HA nicht)."""
    import time
    try:
        letzter = json.load(open(START_DATEI)).get("ts", 0)
    except Exception:
        letzter = 0
    if time.time() - letzter < SPERRE_SEK:
        _LOGGER.warning("KI-Training läuft bereits (Start vor < 30 min), zweiter Start übersprungen.")
        return
    _atomic_json_write(START_DATEI, {"ts": time.time()})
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
