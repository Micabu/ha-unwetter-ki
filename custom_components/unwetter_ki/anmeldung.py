"""v3.0.0: Selbst-Anmeldung für den lauten Alarm (Bark = iPhone, ntfy = Android) über den Telegram-Bot.

Die Seite anmelden/ öffnet t.me/<bot>?start=i_<Bark-Schlüssel> bzw. a_<ntfy-Kanal>. Der Bot trägt das Handy ein und schickt
sofort einen Probealarm. Gespeichert werden nur Telegram-Kennung, Vorname, Handy-Art, Schlüssel und Datum, nur auf diesem Rechner.
Der Betreiber (Test-Chat der Integration) kann dem Bot zusätzlich „Liste“ und „Entfernen <Nummer>“ schreiben."""
import html, json, logging, os, re, threading, time
from datetime import datetime
import requests
from .const import CONF_TG_CHAT, CONF_TG_TEST_CHAT, CONF_TG_TOKEN, DATEN_DIR

_LOGGER = logging.getLogger(__name__)
DATEI = os.path.join(DATEN_DIR, "anmeldungen.json")
MUSTER = {"i": re.compile(r"[A-Za-z0-9]{22}"), "a": re.compile(r"uw[A-Za-z0-9]{22}")}
NAME = {"i": "iPhone", "a": "Android-Handy"}
MAX = {"i": 200, "a": 50}  # ntfy.sh nimmt höchstens 60 Nachrichten auf einmal an
MAX_JE_PERSON = 3
PROBE_PAUSE_SEK = 60
SEITE = "https://" + "micabu.github.io/suenzhausen-wetter/anmelden/"
_LOCK = threading.Lock()
_letzte_probe, _bot = {}, {}


def _lade():
    """Fehlende Datei = keine Anmeldungen. Eine beschädigte Datei löst einen Fehler aus, damit sie nie überschrieben wird."""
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


def _codes(d, art):
    return list(dict.fromkeys(g["code"] for geraete in d.values() for g in geraete if g["art"] == art))


def empfaenger(art):
    """Schlüssel aller angemeldeten Handys einer Art, ohne Doppelte."""
    try:
        return _codes(_lade(), art)
    except Exception as err:
        _LOGGER.error("Anmeldungen nicht lesbar: %s", err)
        return []


def bot_name(cfg):
    """Name des Bots für den Knopf auf der Anmeldeseite (einmal abgefragt)."""
    from .helpers import TG_BASE
    tok = cfg.get(CONF_TG_TOKEN)
    if tok and tok not in _bot:
        try:
            _bot[tok] = requests.get(f"{TG_BASE}{tok}/getMe", timeout=8).json()["result"]["username"]
        except Exception:
            return ""
    return _bot.get(tok, "")


def _eintragen(person, art, code, vorname):
    """Neues Handy speichern. Gibt (gespeichert, Text für einen Fehler) zurück."""
    with _LOCK:
        d = _lade()
        geraete = d.get(person, [])
        if any(g["code"] == code for g in geraete):
            return False, ""
        if len(geraete) >= MAX_JE_PERSON:
            return False, f"Sie haben schon {MAX_JE_PERSON} Handys angemeldet. Schreiben Sie zuerst <b>Stopp</b> und melden Sie die Handys dann neu an."
        if code not in _codes(d, art) and len(_codes(d, art)) >= MAX[art]:
            _LOGGER.warning("Anmeldung abgelehnt: %s Plätze für %s belegt", MAX[art], NAME[art])
            return False, "Zurzeit sind alle Plätze belegt. Bitte melden Sie sich beim Betreiber."
        nr = max((g.get("nr", 0) for gs in d.values() for g in gs), default=0) + 1
        d[person] = geraete + [{"nr": nr, "name": vorname[:30], "art": art, "code": code, "seit": datetime.now().strftime("%Y-%m-%d %H:%M")}]
        _speichere(d)
    return True, ""


def _entfernen(person, code=None):
    with _LOCK:
        d = _lade()
        rest = [g for g in d.get(person, []) if code and g["code"] != code]
        weg = len(d.get(person, [])) - len(rest)
        if weg:
            d.pop(person)
            if rest:
                d[person] = rest
            _speichere(d)
    return weg


def _probe(person, geraete):
    """Probealarm an die Handys dieser Person: 'ok', 'schluessel' (Bark kennt ihn nicht), 'stoerung' oder 'pause'."""
    from .helpers import probealarm
    if time.time() - _letzte_probe.get(person, 0) < PROBE_PAUSE_SEK:
        return "pause"
    erg = [probealarm(g["art"], g["code"]) for g in geraete]
    if "ok" in erg:
        _letzte_probe[person] = time.time()
    return next((e for e in erg if e != "ok"), "ok")


def _betreiber(cfg):
    return str(cfg.get(CONF_TG_TEST_CHAT) or "").strip()


def _liste(kopf=""):
    """Alle angemeldeten Handys für den Betreiber, höchstens 60 je Nachricht (Längengrenze von Telegram)."""
    alle = sorted((g for gs in _lade().values() for g in gs), key=lambda g: g.get("nr", 0))
    zeilen = [f"{g.get('nr', 0)}. {html.escape(g.get('name') or 'ohne Namen')} · {'iPhone' if g['art'] == 'i' else 'Android'} · seit {datetime.strptime(g['seit'], '%Y-%m-%d %H:%M'):%d.%m.%Y %H:%M}" for g in alle]
    kopf += f"📋 <b>{len(empfaenger('i'))} iPhone, {len(empfaenger('a'))} Android angemeldet</b>"
    teile = ["\n".join(zeilen[i:i + 60]) for i in range(0, len(zeilen), 60)] or [""]
    return [f"{kopf}\n{teile[0]}"] + teile[1:] + (["Handy entfernen: <b>Entfernen</b> und die Nummer schreiben, zum Beispiel <code>Entfernen 3</code>."] if zeilen else [])


def _entfernen_nr(cfg, nummer):
    from .helpers import sende_telegram
    if not re.fullmatch(r"[0-9]{1,6}", nummer):
        return "Bitte die Nummer aus der <b>Liste</b> dazuschreiben, zum Beispiel <code>Entfernen 3</code>."
    treffer = next(((p, g) for p, gs in _lade().items() for g in gs if g.get("nr", 0) == int(nummer)), None)
    if not treffer:
        return f"Nummer {nummer} gibt es nicht. Schreiben Sie <b>Liste</b> für alle Handys."
    person, g = treffer
    _entfernen(person, g["code"])
    if person != _betreiber(cfg):
        sende_telegram({CONF_TG_TOKEN: cfg.get(CONF_TG_TOKEN), CONF_TG_CHAT: person}, f"Ihr {NAME[g['art']]} wurde vom Betreiber vom lauten Alarm abgemeldet, die Daten sind gelöscht. Neu anmelden:\n{SEITE}", leise=True)
    return _liste(f"✅ Nummer {nummer} ({html.escape(g.get('name') or 'ohne Namen')}) ist entfernt.\n\n")


def _anmelden(cfg, person, art, code, vorname):
    from .helpers import get_tg_invite, sende_telegram
    neu, fehler = _eintragen(person, art, code, vorname)
    if fehler:
        return fehler
    erg = _probe(person, [{"art": art, "code": code}])
    if erg == "schluessel":
        _entfernen(person, code)
        return ("❌ <b>Das hat nicht geklappt.</b>\nBark kennt diesen Schlüssel nicht. Bitte in Bark den Schlüssel noch einmal kopieren "
                f"und neu anmelden:\n{SEITE}")
    if neu:
        ziel = _betreiber(cfg)
        if ziel:
            sende_telegram({**cfg, CONF_TG_CHAT: ziel}, f"👤 Neue Anmeldung: {html.escape(vorname[:30]) or 'ohne Namen'} ({NAME[art]}), jetzt {len(empfaenger('i'))} iPhone, {len(empfaenger('a'))} Android.", leise=True)
    probe = {"ok": "Ihr Handy sollte jetzt laut klingeln, auch wenn es stumm ist.",
             "pause": "Der letzte Probealarm ist weniger als eine Minute her. Schreiben Sie gleich <b>Test</b> für einen neuen.",
             "stoerung": "Der Probealarm ging wegen einer Störung nicht raus. Schreiben Sie später <b>Test</b>."}[erg]
    gruppe = get_tg_invite(cfg)
    return (f"✅ <b>{'Angemeldet' if neu else 'Sie sind schon angemeldet'} ({NAME[art]})</b>\n{probe}\n\n"
            f"Kein Ton? Bitte die Schritte auf der Seite prüfen und hier schreiben: <b>Test</b>:\n{SEITE}\n\n"
            + (f"Alle Infos und die Entwarnung kommen in unserer Gruppe: {gruppe}\n\n" if gruppe else "")
            + "Abmelden: <b>Stopp</b>.\n<i>Fehlwarnungen sind möglich. Beachten Sie immer auch die amtlichen Warnungen (DWD, NINA).</i>")


def _antwort(cfg, person, text, vorname=""):
    wort, _, rest = text.strip().partition(" ")
    wort = wort.lower().lstrip("/").split("@")[0].rstrip(".!")
    if wort == "start" and rest:
        art, _, code = rest.strip().partition("_")
        if art in MUSTER and MUSTER[art].fullmatch(code):
            return _anmelden(cfg, person, art, code, vorname)
        return f"❌ Der Schlüssel ist unvollständig. Bitte melden Sie sich noch einmal hier an:\n{SEITE}"
    if person == _betreiber(cfg) and wort == "liste":
        return _liste()
    if person == _betreiber(cfg) and wort == "entfernen":
        return _entfernen_nr(cfg, rest.strip())
    if wort in ("stop", "stopp", "abmelden"):
        return "✅ Sie sind abgemeldet, Ihre Daten sind gelöscht." if _entfernen(person) else "Sie waren nicht angemeldet."
    if wort == "test":
        geraete = _lade().get(person)
        if not geraete:
            return f"Sie sind noch nicht angemeldet:\n{SEITE}"
        return {"ok": "🔔 Probealarm ist unterwegs.", "pause": "Bitte warten Sie eine Minute bis zum nächsten Probealarm.",
                "schluessel": f"❌ Bark kennt Ihren Schlüssel nicht mehr. Schreiben Sie <b>Stopp</b> und melden Sie sich neu an:\n{SEITE}",
                "stoerung": "Der Alarmdienst ist gerade gestört. Bitte versuchen Sie es später."}[_probe(person, geraete)]
    return f"👋 Hier melden Sie sich für den lauten Unwetter-Alarm an:\n{SEITE}\n\n<b>Test</b> = Probealarm, <b>Stopp</b> = abmelden."


def verarbeite_nachricht(cfg, msg):
    """Private Nachricht an den Bot beantworten. Nachrichten aus Gruppen werden ignoriert."""
    from .helpers import sende_telegram
    chat = msg.get("chat") or {}
    if chat.get("type") != "private" or not msg.get("text"):
        return
    try:
        text = _antwort(cfg, str(chat["id"]), msg["text"], str(chat.get("first_name") or ""))
    except Exception as err:
        _LOGGER.error("Anmeldung fehlgeschlagen: %s", type(err).__name__)
        text = "Das hat gerade nicht geklappt. Bitte versuchen Sie es später noch einmal."
    for teil in [text] if isinstance(text, str) else text:
        sende_telegram({CONF_TG_TOKEN: cfg.get(CONF_TG_TOKEN), CONF_TG_CHAT: chat["id"]}, teil)
