"""v3.0.0: Selbst-Anmeldung für den lauten Alarm (Bark = iPhone, ntfy = Android) über den Telegram-Bot.

Die Seite anmelden/ öffnet t.me/<bot>?start=i_<Bark-Schlüssel> bzw. a_<ntfy-Kanal>. Der Bot trägt das Handy ein und schickt
sofort einen Probealarm. Gespeichert werden nur Telegram-Kennung, Vorname, Handy-Art, Schlüssel, Datum, Zustellung und die
freiwilligen Antworten zum Probealarm, nur auf diesem Rechner.
Verwaltet wird alles in Home Assistant (Gerät „Alarm-Teilnehmer“, teilnehmer.py)."""
import json, logging, os, re, threading, time
from datetime import datetime, timedelta
import requests
from . import vorschlaege
from .const import CONF_TG_CHAT, CONF_TG_TOKEN, DATEN_DIR

_LOGGER = logging.getLogger(__name__)
DATEI = os.path.join(DATEN_DIR, "anmeldungen.json")
VERLAUF = os.path.join(DATEN_DIR, "anmeldungen_verlauf.json")  # nur Nummer und Handy-Art, nie Namen: übersteht das Abmelden
SPERRE = os.path.join(DATEN_DIR, "anmeldung_geschlossen")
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


def _speichere(d, datei=DATEI):
    os.makedirs(DATEN_DIR, exist_ok=True)
    tmp = datei + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, datei)


def _jetzt():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _verlauf():
    try:
        with open(VERLAUF, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def _notiere(nr, art, was):
    try:
        _speichere((_verlauf() + [{"zeit": _jetzt(), "nr": nr, "handy": NAME[art], "was": was}])[-200:], VERLAUF)
    except Exception as err:
        _LOGGER.error("Anmelde-Verlauf nicht gespeichert: %s", err)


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


def ist_offen():
    return not os.path.exists(SPERRE)


def setze_offen(offen):
    os.makedirs(DATEN_DIR, exist_ok=True)
    if offen and not ist_offen():
        os.remove(SPERRE)
    elif not offen:
        open(SPERRE, "w").close()


def _eintragen(person, art, code, name):
    """Neues Handy speichern (person=None: von Hand). Gibt (Nummer oder None, Text für einen Fehler) zurück."""
    with _LOCK:
        d = _lade()
        geraete = d.get(person, [])
        if any(g["code"] == code for g in geraete):
            return None, ""
        if len(geraete) >= MAX_JE_PERSON:
            return None, f"Sie haben schon {MAX_JE_PERSON} Handys angemeldet. Schreiben Sie zuerst <b>Stopp</b> und melden Sie die Handys dann neu an."
        if code not in _codes(d, art) and len(_codes(d, art)) >= MAX[art]:
            _LOGGER.warning("Anmeldung abgelehnt: %s Plätze für %s belegt", MAX[art], NAME[art])
            return None, "Zurzeit sind alle Plätze belegt. Bitte melden Sie sich beim Betreiber."
        nr = max([g.get("nr", 0) for gs in d.values() for g in gs] + [e["nr"] for e in _verlauf()], default=0) + 1
        d[person or f"hand:{nr}"] = geraete + [{"nr": nr, "name": name.strip()[:30], "art": art, "code": code, "seit": _jetzt()}]
        _speichere(d)
        _notiere(nr, art, "angemeldet" if person else "von Hand eingetragen")
    return nr, ""


def _entfernen(person, code=None, was="abgemeldet"):
    with _LOCK:
        d = _lade()
        weg = [g for g in d.get(person, []) if not code or g["code"] == code]
        rest = [g for g in d.get(person, []) if g not in weg]
        if weg:
            d.pop(person)
            if rest:
                d[person] = rest
            _speichere(d)
            for g in weg:
                _notiere(g.get("nr", 0), g["art"], was)
    return len(weg)


def merke(ergebnisse, feld):
    """Ergebnis je Schlüssel ('ok', 'schluessel', 'stoerung') beim Handy vermerken, feld = 'probe' oder 'alarm'."""
    if not ergebnisse:
        return
    try:
        with _LOCK:
            d = _lade()
            treffer = [g for gs in d.values() for g in gs if g["code"] in ergebnisse]
            for g in treffer:
                g[feld] = {"zeit": _jetzt(), "erg": ergebnisse[g["code"]]}
                if feld == "probe":
                    for alt in ("gehoert", "oft", "stumm", "frage"):
                        g.pop(alt, None)
            if treffer:
                _speichere(d)
    except Exception as err:
        _LOGGER.error("Zustellung nicht vermerkt: %s", err)


def _probe(person, geraete):
    """Probealarm an die Handys dieser Person: 'ok', 'schluessel' (Bark kennt ihn nicht), 'stoerung' oder 'pause'."""
    from .helpers import probealarm
    if time.time() - _letzte_probe.get(person, 0) < PROBE_PAUSE_SEK:
        return "pause"
    erg = {g["code"]: probealarm(g["art"], g["code"]) for g in geraete}
    merke(erg, "probe")
    if "ok" in erg.values():
        _letzte_probe[person] = time.time()
    return next((e for e in erg.values() if e != "ok"), "ok")


def _finde(nr):
    return next(((p, g) for p, gs in _lade().items() for g in gs if g.get("nr", 0) == nr), (None, None))


# --- Verwaltung in Home Assistant: jede Funktion gibt den Text für die Anzeige zurück ---

PROBE_TEXT = {"ok": "Probealarm ist raus", "schluessel": "Bark kennt dieses Handy nicht mehr, bitte neu anmelden lassen", "stoerung": "Störung beim Alarmdienst, bitte später noch einmal"}


def uebersicht():
    """Alles für das Dashboard, ohne Schlüssel und Telegram-Kennung."""
    heute, d = datetime.now(), _lade()
    liste = []
    for person, geraete in d.items():
        for g in geraete:
            seit = datetime.strptime(g["seit"], "%Y-%m-%d %H:%M")
            erg = [(g.get(f) or {}).get("erg") for f in ("alarm", "probe") if g.get(f)]
            liste.append({"nr": g.get("nr", 0), "name": g.get("name") or "ohne Namen", "handy": NAME[g["art"]], "seit": seit.strftime("%d.%m.%Y %H:%M"),
                          "tage": (heute.date() - seit.date()).days, "neu": (heute - seit).days < 7, "weg": "von Hand" if person.startswith("hand:") else "Telegram",
                          "probe": g.get("probe"), "gehoert": g.get("gehoert"), "oft": OFT.get(g.get("oft"), ""), "stumm": g.get("stumm"), "modell": g.get("modell", ""), "alarm": g.get("alarm"),
                          "problem": "schluessel" if "schluessel" in erg else "nicht gehört" if g.get("gehoert") == "nein" else "nur kurz" if g.get("oft") == "1" else "stoerung" if "stoerung" in erg else ""})
    liste.sort(key=lambda g: -g["nr"])
    namen = {g["nr"]: g["name"] for g in liste}
    return {"liste": liste, "verlauf": [{**e, "name": namen.get(e["nr"], "")} for e in reversed(_verlauf()[-30:])], "offen": ist_offen(),
            "iphone": len(_codes(d, "i")), "android": len(_codes(d, "a")), "neu": sum(g["neu"] for g in liste), "probleme": sum(bool(g["problem"]) for g in liste),
            "max_iphone": MAX["i"], "max_android": MAX["a"]}


def probe_nr(nr, cfg=None):
    from .helpers import probealarm
    _, g = _finde(nr)
    if not g:
        return "Dieses Handy ist nicht mehr angemeldet."
    erg = probealarm(g["art"], g["code"])
    merke({g["code"]: erg}, "probe")
    if cfg:
        frage_nach(cfg, [nr])
    return f"Nummer {nr} ({g.get('name') or 'ohne Namen'}): {PROBE_TEXT[erg]}."


def probe_alle(cfg=None):
    from .helpers import PROBE_TEXTE, weckrufe
    erg = weckrufe(empfaenger("i"), empfaenger("a"), *PROBE_TEXTE)
    merke(erg, "probe")
    if cfg:  # bei vielen Leuten dauert das: im Hintergrund, damit der Knopf gleich fertig ist
        threading.Thread(target=frage_nach, args=(cfg, [g["nr"] for gs in _lade().values() for g in gs]), daemon=True).start()
    gut = sum(e == "ok" for e in erg.values())
    return f"Probealarm an {gut} von {len(erg)} Handys verschickt." if erg else "Es ist noch kein Handy angemeldet."


def entferne_nr(cfg, nr):
    from .helpers import sende_telegram
    person, g = _finde(nr)
    if not g:
        return "Dieses Handy ist nicht mehr angemeldet."
    _entfernen(person, g["code"], "vom Betreiber entfernt")
    if not person.startswith("hand:"):
        sende_telegram({CONF_TG_TOKEN: cfg.get(CONF_TG_TOKEN), CONF_TG_CHAT: person}, f"Ihr {NAME[g['art']]} wurde vom Betreiber vom lauten Alarm abgemeldet, die Daten sind gelöscht. Neu anmelden:\n{SEITE}", leise=True)
    return f"Nummer {nr} ({g.get('name') or 'ohne Namen'}) ist entfernt."


def benenne_um(nr, name):
    if not name.strip():
        return "Bitte zuerst einen Namen eintragen."
    with _LOCK:
        d = _lade()
        for g in (g for gs in d.values() for g in gs if g.get("nr", 0) == nr):
            g["name"] = name.strip()[:30]
            _speichere(d)
            return f"Nummer {nr} heißt jetzt {g['name']}."
    return "Dieses Handy ist nicht mehr angemeldet."


def von_hand(name, schluessel):
    """Handy ohne Telegram eintragen: Bark-Schlüssel (auch als ganze Adresse) oder ntfy-Kanal der Anmeldeseite, danach Probealarm."""
    t = schluessel.strip()
    m = re.search(r"api\.day\.app/([A-Za-z0-9]{22})(?![A-Za-z0-9])", t)
    code = m.group(1) if m else t
    art = next((a for a, muster in MUSTER.items() if muster.fullmatch(code)), None)
    if not art or not name.strip():
        return "Bitte einen Namen und einen vollständigen Schlüssel eintragen (Bark: 22 Zeichen, ntfy: Kanal von der Anmeldeseite)."
    if code in empfaenger(art):
        return "Dieses Handy ist schon angemeldet."
    nr, fehler = _eintragen(None, art, code, name)
    if fehler:
        return re.sub("<[^>]+>", "", fehler)
    text = probe_nr(nr)
    if (_finde(nr)[1] or {}).get("probe", {}).get("erg") == "schluessel":
        _entfernen(f"hand:{nr}", code, "abgelehnt: Bark kennt den Schlüssel nicht")
        return "Nicht eingetragen: Bark kennt diesen Schlüssel nicht."
    return "Eingetragen. " + text


def _anmelden(cfg, person, art, code, vorname):
    from .helpers import get_tg_invite, sende_ha_wecker
    if not ist_offen():
        return "Zurzeit werden keine neuen Handys angenommen. Bitte versuchen Sie es später noch einmal."
    neu, fehler = _eintragen(person, art, code, vorname)
    if fehler:
        return fehler
    erg = _probe(person, [{"art": art, "code": code}])
    if erg == "schluessel":
        _entfernen(person, code, "abgelehnt: Bark kennt den Schlüssel nicht")
        return ("❌ <b>Das hat nicht geklappt.</b>\nBark kennt diesen Schlüssel nicht. Bitte in Bark den Schlüssel noch einmal kopieren "
                f"und neu anmelden:\n{SEITE}")
    if neu:
        sende_ha_wecker({**cfg, "_testmodus": False}, "Neuer Alarm-Teilnehmer", f"{vorname[:30] or 'Ohne Namen'} ({NAME[art]}), Nummer {neu}. Jetzt {len(empfaenger('i'))} iPhone, {len(empfaenger('a'))} Android.", leise=True)
    probe = {"ok": "Ihr Handy sollte jetzt laut klingeln, auch wenn es stumm ist.",
             "pause": "Der letzte Probealarm ist weniger als eine Minute her. Schreiben Sie gleich <b>Test</b> für einen neuen.",
             "stoerung": "Der Probealarm ging wegen einer Störung nicht raus. Schreiben Sie später <b>Test</b>."}[erg]
    gruppe = get_tg_invite(cfg)
    return (f"✅ <b>{'Angemeldet' if neu else 'Sie sind schon angemeldet'} ({NAME[art]})</b>\n{probe}\n\n"
            f"Kein Ton? Bitte die Schritte auf der Seite prüfen und hier <b>Test</b> schreiben:\n{SEITE}\n\n"
            + (f"Alle Infos und die Entwarnung kommen in unserem Kanal: {gruppe}\n\n" if gruppe else "")
            + "Abmelden: <b>Stopp</b>.\n<i>Fehlwarnungen sind möglich. Beachten Sie immer auch die amtlichen Warnungen (DWD, NINA).</i>")


def _antwort(cfg, person, text, vorname="", auf=""):
    wort, _, rest = text.strip().partition(" ")
    wort = wort.lower().lstrip("/").split("@")[0].rstrip(".!")
    if (wort, rest.strip()) == ("start", "idee") or (wort.rstrip(":"), rest.strip()) == ("idee", ""):
        return vorschlaege.frage(person)
    # Vor den Befehlen prüfen: „Stopp mit den Meldungen nachts“ ist ein Vorschlag und meldet niemanden ab
    if not text.startswith("/") and rest.strip() and (wort.rstrip(":") == "idee" or vorschlaege.ist_antwort(person, auf)):
        return vorschlaege.annehmen(cfg, person, rest if wort.rstrip(":") == "idee" else text)
    if wort == "start" and rest:
        art, _, code = rest.strip().partition("_")
        if art in MUSTER and MUSTER[art].fullmatch(code):
            return _anmelden(cfg, person, art, code, vorname)
        return f"❌ Der Schlüssel ist unvollständig. Bitte melden Sie sich noch einmal hier an:\n{SEITE}"
    if wort in ("stop", "stopp", "abmelden"):
        return "✅ Sie sind abgemeldet, Ihre Daten sind gelöscht." if _entfernen(person) else "Sie waren nicht angemeldet."
    if wort == "test":
        geraete = _lade().get(person)
        if not geraete:
            return f"Sie sind noch nicht angemeldet:\n{SEITE}"
        return {"ok": "🔔 Probealarm ist unterwegs.", "pause": "Bitte warten Sie eine Minute bis zum nächsten Probealarm.",
                "schluessel": f"❌ Bark kennt Ihren Schlüssel nicht mehr. Schreiben Sie <b>Stopp</b> und melden Sie sich neu an:\n{SEITE}",
                "stoerung": "Der Alarmdienst ist gerade gestört. Bitte versuchen Sie es später."}[_probe(person, geraete)]
    if not text.startswith("/") and vorschlaege.ist_antwort(person, auf):
        return vorschlaege.annehmen(cfg, person, text)
    if not text.startswith("/") and (danke := _modell(person, text)):
        return danke
    return f"👋 Hier melden Sie sich für den lauten Unwetter-Alarm an:\n{SEITE}\n\n<b>Test</b> = Probealarm, <b>Stopp</b> = abmelden, <b>Idee</b> = Vorschlag oder Kritik schicken."


def verarbeite_nachricht(cfg, msg):
    """Private Nachricht an den Bot beantworten. Nachrichten aus Gruppen werden ignoriert."""
    from .helpers import sende_telegram
    chat = msg.get("chat") or {}
    if chat.get("type") != "private" or not msg.get("text"):
        return
    vorher = _letzte_probe.get(str(chat["id"]))
    try:
        text = _antwort(cfg, str(chat["id"]), msg["text"], str(chat.get("first_name") or ""), str((msg.get("reply_to_message") or {}).get("text") or ""))
    except Exception as err:
        _LOGGER.error("Anmeldung fehlgeschlagen: %s", type(err).__name__)
        text = "Das hat gerade nicht geklappt. Bitte versuchen Sie es später noch einmal."
    ziel = {CONF_TG_TOKEN: cfg.get(CONF_TG_TOKEN), CONF_TG_CHAT: chat["id"]}
    sende_telegram(ziel, text, vorschlaege.ANTWORT_FELD if text == vorschlaege.FRAGE else None, leise=True)  # mit Ton würde die Antwort den Probealarm am iPhone abbrechen
    # Nach einem Probealarm nachfragen, die Antworten stehen dann im Dashboard
    try:
        if vorher != _letzte_probe.get(str(chat["id"])):
            frage_nach(cfg, [g["nr"] for g in _lade().get(str(chat["id"]), []) if "gehoert" not in g])
    except Exception as err:
        _LOGGER.error("Nachfrage zum Probealarm: %s", type(err).__name__)


# --- Fragen nach dem Probealarm: gehört -> wie oft -> stumm -> Handy-Modell, alles in einer Nachricht, jede Antwort freiwillig ---

ANTWORT = re.compile(r"(?:hoer_(?:ja|nein)|oft_(?:1|5|mehr)|stumm_(?:ja|nein|ruhe)|handy_nein)_[0-9]{1,6}")
OFT = {"1": "nur 1x", "5": "bis 5x", "mehr": "öfter"}
FELD = {"hoer": "gehoert", "oft": "oft", "stumm": "stumm"}


def _knoepfe(nr, *paare):
    return {"inline_keyboard": [[{"text": t, "callback_data": f"{d}_{nr}"} for t, d in paare]]}


def frage_nach(cfg, nummern):
    """Erste Frage an alle, deren Probealarm rausging. Von Hand eingetragene Handys haben kein Telegram und werden nicht gefragt."""
    from .helpers import sende_telegram
    fehler = 0
    for nr in nummern:
        person, g = _finde(nr)
        if not g or person.startswith("hand:") or (g.get("probe") or {}).get("erg") != "ok":
            continue
        ok = sende_telegram({CONF_TG_TOKEN: cfg.get(CONF_TG_TOKEN), CONF_TG_CHAT: person},
            f"<b>Kurze Fragen zum Probealarm ({NAME[g['art']]})</b>\nWofür? Handys verhalten sich verschieden. Mit Ihren Antworten sehen wir, ob der Alarm Sie "
            "wirklich weckt, und können bei Problemen helfen. Die Antworten sind freiwillig, nur der Betreiber sieht sie, und mit <b>Stopp</b> werden sie gelöscht.\n\n"
            "Hat Ihr Handy laut geklingelt?", _knoepfe(nr, ("✅ Ja", "hoer_ja"), ("❌ Nein", "hoer_nein")), leise=True)
        fehler = 0 if ok else fehler + 1
        if fehler >= 3:
            _LOGGER.error("Fragen zum Probealarm abgebrochen: Telegram nicht erreichbar")
            return


def _abschluss(g):
    tipp = {"i": "Bitte prüfen Sie am iPhone Einstellungen, Mitteilungen, Bark: „Kritische Hinweise“ muss an sein.",
            "a": "Bitte prüfen Sie zwei Dinge: 1. In ntfy unter Einstellungen muss „Bei höchster Priorität dauerhaft alarmieren“ an sein. 2. Die Wecker-Lautstärke am Handy muss laut sein."}[g["art"]]
    if g.get("gehoert") == "nein":
        return f"❌ Danke, so würde der Alarm Sie nicht wecken. {tipp}\nDanach hier Test schreiben. Genaue Anleitung:\n{SEITE}"
    if g.get("oft") == "1":
        return f"⚠️ Danke. Einmal Klingeln weckt nachts kaum jemanden. {tipp}\nDanach hier Test schreiben. Genaue Anleitung:\n{SEITE}"
    return "✅ Danke, der Alarm funktioniert auf Ihrem Handy."


def verarbeite_antwort(person, data):
    """Knopf unter den Fragen, nur für das eigene Handy. Gibt (nächster Text, nächste Knöpfe oder None) zurück."""
    frage, wort, nr = data.split("_")
    nr = int(nr)
    with _LOCK:
        d = _lade()
        g = next((g for g in d.get(str(person), []) if g.get("nr") == nr), None)
        if not g:
            return "Dieses Handy ist nicht mehr angemeldet.", None
        if frage in FELD:
            g[FELD[frage]] = wort
        if (frage, wort) == ("hoer", "nein"):
            g.pop("oft", None)
        g.pop("frage", None)
        if frage == "stumm" and not g.get("modell"):
            g["frage"] = _jetzt()
        _speichere(d)
    if (frage, wort) == ("hoer", "ja"):
        return "Wie oft hat es geklingelt?", _knoepfe(nr, ("1x", "oft_1"), ("bis 5x", "oft_5"), ("öfter", "oft_mehr"))
    if frage in ("hoer", "oft"):
        return "Wie war das Handy beim Probealarm eingestellt?", _knoepfe(nr, ("🔕 Stumm", "stumm_ja"), ("🌙 Nicht stören", "stumm_ruhe"), ("🔔 Normal", "stumm_nein"))
    if "frage" in g:
        beispiel = "iPhone 15" if g["art"] == "i" else "Samsung Galaxy A54"
        return f"Letzte Frage, freiwillig: Welches Modell haben Sie genau? Schreiben Sie es einfach hier in den Chat, zum Beispiel: {beispiel}", _knoepfe(nr, ("Überspringen", "handy_nein"))
    return _abschluss(g), None


def _modell(person, text):
    """Freie Nachricht nach der letzten Frage = Handy-Modell. Gibt den Abschluss zurück oder None, wenn nichts gefragt war."""
    with _LOCK:
        d = _lade()
        g = max((g for g in d.get(person, []) if g.get("frage")), key=lambda g: g["frage"], default=None)
        if not g or datetime.now() - datetime.strptime(g.pop("frage"), "%Y-%m-%d %H:%M") > timedelta(days=1):
            return None
        g["modell"] = " ".join(text.split())[:40]
        _speichere(d)
    return _abschluss(g)
