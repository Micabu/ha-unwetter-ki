"""v3.0.0: Rückmeldungen (Treffer/Fehlalarm) aus der Gruppe als Stimmen sammeln.

Ein Druck ändert das Lernen nicht mehr sofort: Je Alarm zählt eine Stimme pro Person, die letzte gilt.
Die Telegram-Kennung wird nicht gespeichert, nur eine je Alarm andere Prüfsumme.
Gespeichert wird zusätzlich, was gemeldet wurde, damit die Stimmen mit Messwerten verglichen werden können."""
import hashlib, json, logging, os, re, threading
from datetime import datetime
from .const import DATEN_DIR

_LOGGER = logging.getLogger(__name__)
DATEI = os.path.join(DATEN_DIR, "rueckmeldungen.json")
KNOPF = re.compile(r"ki_(treffer|fehlalarm)_(\d{4}-\d{2}-\d{2} \d{2}:\d{2})")
MIN_STIMMEN, MEHRHEIT = 3, 2 / 3
_LOCK = threading.Lock()


def _lade():
    if not os.path.exists(DATEI):
        return {}
    with open(DATEI, encoding="utf-8") as f:
        return json.load(f)


def _speichere(d):
    os.makedirs(DATEN_DIR, exist_ok=True)
    tmp = DATEI + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DATEI)


def merke_alarm(zeit, typ, r3h, boeen):
    """Beim Versand eines echten Alarms aufrufen. Ein Fehler hier darf den Alarm nie aufhalten."""
    try:
        with _LOCK:
            d = _lade()
            d.setdefault(zeit, {"typ": typ, "r3h": r3h, "boeen": boeen, "stimmen": {}})
            _speichere(d)
    except Exception as err:
        _LOGGER.error("Rückmeldung: Alarm nicht vermerkt: %s", err)


def zaehle(alarm):
    s = list(alarm["stimmen"].values())
    return s.count("treffer"), s.count("fehlalarm")


def mehrheit(alarm):
    """'treffer', 'fehlalarm' oder 'offen' (unter 3 Stimmen oder keine Zweidrittelmehrheit)."""
    t, f = zaehle(alarm)
    if t + f < MIN_STIMMEN:
        return "offen"
    return "treffer" if t / (t + f) >= MEHRHEIT else "fehlalarm" if f / (t + f) >= MEHRHEIT else "offen"


def knoepfe(zeit, treffer=0, fehlalarm=0):
    n = lambda x: f" ({x})" if x else ""
    return {"inline_keyboard": [[{"text": f"✅ Treffer{n(treffer)}", "callback_data": f"ki_treffer_{zeit}"},
                                 {"text": f"❌ Fehlalarm{n(fehlalarm)}", "callback_data": f"ki_fehlalarm_{zeit}"}]]}


def stimme(person, chat, gruppe, data):
    """Knopfdruck auswerten. Gibt (Antwort, neue Knöpfe oder None) zurück; Ungültiges ändert nichts."""
    try:
        return _stimme(person, chat, gruppe, data)
    except Exception as err:
        _LOGGER.error("Rückmeldung nicht gespeichert: %s", err)
        return "Das hat gerade nicht geklappt.", None


def _stimme(person, chat, gruppe, data):
    m = KNOPF.fullmatch(data)
    if not m or not person or str(chat) != str(gruppe):
        return "Diese Rückmeldung ist ungültig.", None
    wer = hashlib.sha256(f"{m[2]}|{person}".encode()).hexdigest()[:16]
    with _LOCK:
        d = _lade()
        alarm = d.get(m[2])
        if not alarm:
            return "Dieser Alarm ist nicht mehr gespeichert.", None
        neu = alarm["stimmen"].get(wer) != m[1]
        if neu:
            alarm["stimmen"][wer] = m[1]
            alarm["letzte"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            _speichere(d)
    return "Danke, Ihre Stimme zählt.", knoepfe(m[2], *zaehle(alarm)) if neu else None
