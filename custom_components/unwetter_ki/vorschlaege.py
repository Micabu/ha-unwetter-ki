"""v3.0.0: Vorschläge, Lob und Kritik von Besuchern der Webseite, anzusehen im Gerät „Ideenkasten“ (ideenkasten.py).

Die Kachel auf der Webseite öffnet t.me/<bot>?start=idee. Der Bot fragt nach dem Text und speichert nur Text und Uhrzeit,
nie Telegram-Kennung oder Name. Was per E-Mail kommt, kann in Home Assistant von Hand eingetragen werden."""
import json, logging, os, threading, time, unicodedata
from datetime import datetime
from .const import DATEN_DIR

_LOGGER = logging.getLogger(__name__)
DATEI = os.path.join(DATEN_DIR, "vorschlaege.json")
STATUS = {"neu": "🆕 neu", "geplant": "📌 vorgemerkt", "erledigt": "✅ erledigt"}
MAX_ZEICHEN, MAX_JE_TAG, MAX_GESAMT, WARTEN_SEK = 1000, 5, 300, 3600
TITEL = "💡 Ihr Vorschlag für den Unwetter-Wächter"
FRAGE = (f"<b>{TITEL}</b>\nSchreiben Sie jetzt in einer Nachricht, was wir besser machen können oder was Ihnen gefällt.\n\n"
         "<i>Gespeichert werden nur Ihr Text und die Uhrzeit, nicht Ihr Name. Wenn Sie eine Antwort möchten, schreiben Sie bitte dazu, wie wir Sie erreichen.</i>")
ANTWORT_FELD = {"force_reply": True, "input_field_placeholder": "Ihr Vorschlag"}
_LOCK = threading.Lock()
_wartet, _gesendet = {}, {}  # nur im Arbeitsspeicher: wer gerade gefragt wurde und wer heute schon geschrieben hat


def _lade():
    """Fehlende Datei = noch nichts da. Eine beschädigte Datei löst einen Fehler aus, damit sie nie überschrieben wird."""
    if not os.path.exists(DATEI):
        return []
    with open(DATEI, encoding="utf-8") as f:
        return json.load(f)


def _speichere(d):
    os.makedirs(DATEN_DIR, exist_ok=True)
    tmp = DATEI + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DATEI)


def _sauber(text):
    """Unsichtbare Steuerzeichen und Zeilenumbrüche entfernen, Länge begrenzen."""
    return " ".join("".join(c if unicodedata.category(c)[0] != "C" else " " for c in text).split())[:MAX_ZEICHEN]


def eintragen(text, weg):
    """Gibt die neue Nummer zurück oder None, wenn der Kasten voll ist. Bei Platzmangel fällt zuerst Erledigtes weg."""
    with _LOCK:
        d = _lade()
        if len(d) >= MAX_GESAMT:
            alt = next((v for v in d if v["status"] == "erledigt"), None)
            if not alt:
                _LOGGER.warning("Ideenkasten voll (%s Einträge)", MAX_GESAMT)
                return None
            d.remove(alt)
        nr = max((v["nr"] for v in d), default=0) + 1
        d.append({"nr": nr, "zeit": datetime.now().strftime("%Y-%m-%d %H:%M"), "text": _sauber(text), "weg": weg, "status": "neu"})
        _speichere(d)
    return nr


# --- Telegram ---

def frage(person):
    _wartet[person] = time.time()
    return FRAGE


def ist_antwort(person, auf=""):
    """Gehört diese Nachricht zum Ideenkasten? Direkt nach der Frage (1 Stunde) oder als Antwort auf sie."""
    return time.time() - _wartet.get(person, 0) < WARTEN_SEK or auf.startswith(TITEL)


def annehmen(cfg, person, text):
    from .helpers import sende_ha_wecker
    _wartet.pop(person, None)
    if not _sauber(text):
        return "Die Nachricht war leer. Schreiben Sie <b>Idee</b>, um es noch einmal zu versuchen."
    jetzt = time.time()
    for p in [p for p, z in _gesendet.items() if jetzt - max(z) >= 86400]:
        _gesendet.pop(p)
    zeiten = [z for z in _gesendet.get(person, []) if jetzt - z < 86400]
    if len(zeiten) >= MAX_JE_TAG:
        return "Danke, heute sind schon genug Vorschläge von Ihnen angekommen. Bitte schreiben Sie morgen wieder."
    nr = eintragen(text, "Telegram")
    if not nr:
        return "Der Ideenkasten ist gerade voll. Bitte versuchen Sie es in ein paar Tagen noch einmal."
    _gesendet[person] = zeiten + [jetzt]
    sende_ha_wecker({**cfg, "_testmodus": False}, f"💡 Neuer Vorschlag (Nr. {nr})", _sauber(text)[:200], leise=True)
    return "✅ <b>Danke, Ihr Vorschlag ist angekommen.</b>\nNoch einer? Schreiben Sie <b>Idee</b>."


# --- Verwaltung in Home Assistant: jede Funktion gibt den Text für die Anzeige zurück ---

def uebersicht():
    rang = list(STATUS)
    d = sorted(_lade(), key=lambda v: (rang.index(v["status"]), -v["nr"]))
    return {"liste": d, "gesamt": len(d), **{s: sum(v["status"] == s for v in d) for s in STATUS}}


def setze_status(nr, status):
    with _LOCK:
        d = _lade()
        v = next((v for v in d if v["nr"] == nr), None)
        if not v:
            return "Diesen Vorschlag gibt es nicht mehr."
        v["status"] = status
        _speichere(d)
    return f"Nummer {nr}: {STATUS[status]}."


def loesche(nr):
    with _LOCK:
        d = _lade()
        rest = [v for v in d if v["nr"] != nr]
        if len(rest) == len(d):
            return "Diesen Vorschlag gibt es nicht mehr."
        _speichere(rest)
    return f"Nummer {nr} ist gelöscht."


def von_hand(text):
    if not _sauber(text):
        return "Bitte zuerst einen Text eintragen."
    nr = eintragen(text, "von Hand")
    return f"Eingetragen als Nummer {nr}." if nr else "Der Ideenkasten ist voll. Bitte zuerst Einträge löschen."
