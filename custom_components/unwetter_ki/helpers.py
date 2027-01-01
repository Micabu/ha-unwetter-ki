import asyncio
import logging, base64, json, os, re, time, tempfile, shutil, threading
from datetime import datetime, timedelta
import requests
from .const import DATEN_DIR, DATEN_DATEIEN, CONF_TG_TOKEN, CONF_TG_CHAT, CONF_GITHUB_REPO, CONF_GITHUB_TOKEN, CONF_ORT, CONF_TG_MENTIONS, CONF_HA_NOTIFY, CONF_TG_TEST_CHAT, CONF_BARK_KEYS, CONF_NTFY_TOPIC
from . import anmeldung, rueckmeldung

_LOGGER = logging.getLogger(__name__)
TG_BASE = "https://" + "api.tele" + "gram.org/bot"
KOMP_DIR = os.path.dirname(os.path.abspath(__file__))
EVENTS_LOCK = threading.Lock()

def daten_pfad(fn):
    """FIX K5: Datei aus DATEN_DIR; fehlt sie dort, die mitgelieferte Vorlage im Komponentenordner (nur lesen)."""
    p = os.path.join(DATEN_DIR, fn)
    return p if os.path.exists(p) else os.path.join(KOMP_DIR, fn)

def migriere_daten():
    """FIX K5: Einmalig vorhandene Dateien aus dem Komponentenordner nach DATEN_DIR kopieren. Überschreibt nie."""
    os.makedirs(DATEN_DIR, exist_ok=True)
    for fn in DATEN_DATEIEN:
        src, dst = os.path.join(KOMP_DIR, fn), os.path.join(DATEN_DIR, fn)
        if os.path.exists(src) and not os.path.exists(dst):
            try:
                shutil.copy2(src, dst)
                _LOGGER.warning("Unwetter-KI: %s nach %s übernommen", fn, DATEN_DIR)
            except Exception as err:
                _LOGGER.error("Migration %s fehlgeschlagen: %s", fn, err)

def _atomic_json_write(filepath, data):
    try:
        fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(filepath))
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, filepath)
    except Exception as err:
        _LOGGER.error(f"Fehler beim Schreiben von {filepath}: {err}")

TEST_PREFIX = "🧪 <b>TEST – keine echte Warnung</b>\n"


def test_cfg(cfg, pflicht=True):
    """v2.9.1: Kopie von cfg, die nur an den Test-Chat sendet.
    pflicht=True (Testmodus): ohne Test-Chat wird gar nicht gesendet.
    pflicht=False (Test-Knöpfe): ohne Test-Chat bleibt das bisherige Ziel."""
    tc = str(cfg.get(CONF_TG_TEST_CHAT) or "").strip()
    if not tc and not pflicht:
        return cfg
    return {**cfg, CONF_TG_CHAT: tc, "_testmodus": True}


def sende_telegram(cfg, text, reply_markup=None, leise=False):
    tok, cid = cfg.get(CONF_TG_TOKEN), cfg.get(CONF_TG_CHAT)
    if cfg.get("_testmodus"):
        if not cid:
            _LOGGER.warning("Testmodus: kein Test-Chat eingetragen, Nachricht nicht gesendet")
            return
        text = TEST_PREFIX + text
    if tok and cid:
        payload = {"chat_id": cid, "text": text, "parse_mode": "HTML", "disable_notification": bool(leise)}
        if reply_markup: payload["reply_markup"] = reply_markup
        # v2.9.7: zweiter Versuch nach 3 s; False = nicht zugestellt (der Alarm wird im nächsten Lauf nachgeholt)
        for versuch in range(2):
            try:
                requests.post(f"{TG_BASE}{tok}/sendMessage", json=payload, timeout=10).raise_for_status()
                return True
            except Exception as err:
                _LOGGER.error("Telegram Fehler: %s", str(err).replace(str(tok), "***"))
                if versuch == 0: time.sleep(3)
        return False

def github_upload(cfg_entry, status):
    """Gibt "" (hochgeladen), None (kein Zugang eingetragen) oder den Grund des Fehlers zurück."""
    repo, token = cfg_entry.get(CONF_GITHUB_REPO), cfg_entry.get(CONF_GITHUB_TOKEN)
    if not (repo and token): return None
    try:
        api = "https://api." + "github." + f"com/repos/{repo}/contents/status.json"
        hdr = {"Authorization": f"token {token}", "Accept": "application/vnd.github.v3+json"}
        sha = requests.get(api, headers=hdr, timeout=10).json().get("sha")
        payload = {"message": "KI Update", "content": base64.b64encode(json.dumps(status, ensure_ascii=False, indent=2).encode("utf-8")).decode("utf-8")}
        if sha: payload["sha"] = sha
        requests.put(api, headers=hdr, json=payload, timeout=10).raise_for_status()
        return ""
    except Exception as err:
        _LOGGER.error(f"GitHub Upload Fehler: {err}")
        code = getattr(getattr(err, "response", None), "status_code", None)
        if code in (401, 403, 404): return f"GitHub lehnt den Zugang ab (Fehler {code}), bitte das Zugangs-Token prüfen"
        return f"GitHub meldet Fehler {code}" if code else "GitHub ist nicht erreichbar"

# v2.9.3 (Testplan T13/M11): Der Weg über http://supervisor/core/api wurde von HA abgelehnt (ohne Fehlermeldung),
# der HA-App-Alarm kam nie an. Jetzt direkt über den HA-Dienst-Aufruf; Fehler landen im Log.
_HASS = None

def setze_hass(hass):
    global _HASS
    _HASS = hass

def _ha_nachricht(cfg, titel, text, data):
    srv = (cfg.get(CONF_HA_NOTIFY) or "").strip()
    if not srv:
        return
    if _HASS is None:
        _LOGGER.error("HA-App Wecker: Home Assistant nicht bereit, Nachricht nicht gesendet")
        return
    if cfg.get("_testmodus"): titel = "🧪 TEST: " + titel
    dom, svc = srv.split(".", 1) if "." in srv else ("notify", srv)
    try:
        asyncio.run_coroutine_threadsafe(_HASS.services.async_call(dom, svc, {"title": titel, "message": text, "data": data}, blocking=True), _HASS.loop).result(timeout=15)
    except Exception as err:
        _LOGGER.error(f"HA-App Wecker Fehler ({srv}): {err}")

def sende_ha_wecker(cfg, titel, text, leise=False):
    _ha_nachricht(cfg, titel, text, {"channel": "unwetter_leise", "importance": "low", "push": {"sound": "none", "interruption-level": "passive"}} if leise else
                  {"ttl": 0, "priority": "high", "channel": "alarm_stream", "push": {"sound": {"name": "default", "critical": 1, "volume": 1.0}}})

SELBSTKONTROLLE_WIEDERHOLUNG_SEK = 6 * 3600

def melde_selbstkontrolle(cfg, ampel, funde):
    """Auffällige Entscheidungen NUR an Michael (HA-App), nie an die Gruppe. Ändert am Alarm nichts. Jeder Befund einmal, nach 6 h erneut.
    Ton nur, wenn ein Alarm fehlt: Beim Alarm selbst würde er den Weckton am iPhone abbrechen."""
    sf = "/config/.storage/unwetter_ki_selbstkontrolle.json"
    try: st = json.load(open(sf))
    except Exception: st = {}
    now = time.time()
    neu = [f for f in funde if now - st.get(f"{ampel}|{f['check']}", 0) >= SELBSTKONTROLLE_WIEDERHOLUNG_SEK]
    if not neu: return
    ton = ampel != "ROT" and any(f["stufe"] == "ROT" for f in neu)
    _ha_nachricht(cfg, f"🔎 Bitte prüfen: Ampel {ampel.replace('GRUEN', 'GRÜN')}", "\n".join(f["text"] for f in neu),
                  {"channel": "unwetter_pruefung", "push": {"sound": "default" if ton else "none", "interruption-level": "active"}})
    _atomic_json_write(sf, {**{k: v for k, v in st.items() if now - v < SELBSTKONTROLLE_WIEDERHOLUNG_SEK}, **{f"{ampel}|{f['check']}": now for f in neu}})

WEB_ALT_MIN, WEB_WARTEN_SEK, WEB_PAUSE_SEK = 45, 20 * 60, 6 * 3600

def _webseite_adresse(repo):
    konto, name = repo.strip().split("/", 1)
    basis = f"https://{konto.lower()}." + "github.io/"
    return basis if name.lower() == f"{konto.lower()}.github.io" else f"{basis}{name}/"

def pruefe_webseite(cfg, upload):
    """Zeigt die öffentliche Webseite frische Daten? Meldet NUR an Michael (HA-App), wenn sie 45 Minuten veraltet ist, dann alle 6 h.
    Den Ausfall von Pi oder Internet meldet healthchecks.io, dann käme diese Nachricht ohnehin nicht hinaus."""
    if upload is None: return
    sf, now = "/config/.storage/unwetter_ki_webseite.json", time.time()
    try: st = json.load(open(sf))
    except Exception: st = {}
    erreicht, stand = False, None
    try:
        r = requests.get(f"{_webseite_adresse(cfg[CONF_GITHUB_REPO])}status.json?t={int(now)}", timeout=10)
        erreicht = True
        r.raise_for_status()
        stand = datetime.fromisoformat(r.json()["timestamp_iso"]).timestamp()
    except Exception as err:
        _LOGGER.warning("Webseiten-Prüfung: %s", err)
    if not erreicht and upload == "GitHub ist nicht erreichbar": return
    if stand is not None and now - stand < WEB_ALT_MIN * 60:
        if st.get("gemeldet"):
            _ha_nachricht(cfg, "✅ Webseite wieder aktuell", "Die Webseite zeigt wieder frische Daten.",
                          {"channel": "unwetter_pruefung", "push": {"sound": "none", "interruption-level": "active"}})
        if st: _atomic_json_write(sf, {})
        return
    # Nach einem Stromausfall ist die Seite beim ersten Lauf noch alt: erst zählen, wenn der Wächter selbst durchgehend läuft
    if now - st.get("zuletzt", 0) > 1800: st = {"seit": now, "gemeldet": st.get("gemeldet", 0)}
    st["zuletzt"] = now
    if now - st["seit"] >= WEB_WARTEN_SEK and now - st.get("gemeldet", 0) >= WEB_PAUSE_SEK:
        grund = upload or ("Das Hochladen klappt, aber GitHub veröffentlicht die Seite nicht" if stand is not None else "Das Hochladen klappt, aber die Webseite lädt nicht")
        alter = f"Sie zeigt den Stand von {datetime.fromtimestamp(stand):%d.%m. %H:%M} Uhr. " if stand is not None else ""
        _ha_nachricht(cfg, "🌐 Webseite veraltet", f"{alter}Grund: {grund}. Der Wächter und die Alarme laufen weiter.",
                      {"channel": "unwetter_pruefung", "push": {"sound": "default", "interruption-level": "active"}})
        st["gemeldet"] = now
    _atomic_json_write(sf, st)

BARK_MAX = 10  # der öffentliche Bark-Server nimmt höchstens 10 Geräte je Anfrage
BARK_URL, NTFY_URL = "https://api." + "day.app/push", "https://" + "ntfy.sh/"

TON_LAUT = {"level": "critical", "volume": "10", "call": "1", "sound": "alarm"}

PROBE_TEXTE = ("🔔 PROBEALARM Unwetter-Wächter", "Keine echte Warnung. So klingt der Alarm, wenn es ernst wird.")

def _bark_ergebnis(r, keys):
    """Antwort von Bark je Handy: 'ok', 'schluessel' (App gelöscht oder Schlüssel unbekannt) oder 'stoerung'."""
    try:
        je = {x["device_key"]: x for x in r.json()["data"]}
    except Exception:
        return dict.fromkeys(keys, "ok")
    return {k: "ok" if (x := je.get(k, {})).get("code", 200) == 200 else "schluessel" if "device token" in x.get("message", "") else "stoerung" for k in keys}

def _sende_auftraege(name, url, auftraege):
    """Zwei Versuche je Nachricht. Nach drei Fehlschlägen hintereinander gilt der Dienst als ausgefallen, damit der Wächter nicht hängt.
    Gibt je Schlüssel/Kanal das Ergebnis zurück."""
    fehler, erg = 0, {}
    for payload in auftraege:
        ziele = payload.get("device_keys") or [payload["topic"]]
        erg.update(dict.fromkeys(ziele, "stoerung"))
        if fehler >= 3: continue
        for versuch in range(2):
            try:
                r = requests.post(url, json=payload, timeout=10)
                r.raise_for_status()
                erg.update(_bark_ergebnis(r, ziele) if "device_keys" in payload else {payload["topic"]: "ok"})
                fehler = 0
                break
            except Exception as err:
                _LOGGER.error("Weckruf %s Fehler: %s", name, err)
                if versuch == 0: time.sleep(3)
        else:
            fehler += 1
    return erg

def weckrufe(keys, topics, titel, text, leise=False, kennung=None):
    ton = {"level": "passive"} if leise else TON_LAUT
    if kennung: ton = {**ton, "id": kennung}  # gleiche Kennung = die zweite Nachricht ersetzt die erste, statt doppelt dazustehen
    return {**_sende_auftraege("Bark", BARK_URL, [{"title": titel, "body": text, "group": "Unwetter", "device_keys": keys[i:i + BARK_MAX], **ton} for i in range(0, len(keys), BARK_MAX)]),
            **_sende_auftraege("ntfy", NTFY_URL, [{"topic": t, "title": titel, "message": text, "priority": 2 if leise else 5} for t in topics])}

WECKRUF_WIEDERHOLUNG_SEK = 45

def _klingle_nochmal(keys, titel, text, kennung):
    """iOS bricht den 30-s-Ton ab, sobald eine andere Nachricht mit Ton kommt (Michaels Test 27.12. ohne WLAN: Telegram nach Bark). Darum klingelt es zweimal."""
    t = threading.Timer(WECKRUF_WIEDERHOLUNG_SEK, weckrufe, (keys, [], titel, text), {"kennung": kennung})
    t.daemon = True
    t.start()

def sende_weckruf(cfg, titel, text, leise=False):
    """v3.0.0: lauter Alarm für Handys ohne Home Assistant, auch bei Stummschaltung (Bark = iPhone 30 s Dauerton, ntfy = Android).
    Empfänger: Felder der Integration + Selbst-Anmeldungen. Im Testmodus klingelt nur das erste iPhone der Liste, nie das Dorf.
    Angemeldete Android-Handys bekommen nur den lauten Alarm (Tagesgrenze von ntfy.sh), alles Leise steht in Telegram."""
    keys = [k.strip() for k in (cfg.get(CONF_BARK_KEYS) or "").split(",") if k.strip()]
    topics = [t for t in [(cfg.get(CONF_NTFY_TOPIC) or "").strip()] if t]
    if cfg.get("_testmodus"):
        keys, topics, titel = keys[:1], [], "TEST: " + titel
    else:
        keys = list(dict.fromkeys(keys + anmeldung.empfaenger("i")))
        if not leise: topics = list(dict.fromkeys(topics + anmeldung.empfaenger("a")))
    kennung = f"uw{int(time.time())}"
    erg = weckrufe(keys, topics, titel, text, leise, None if leise else kennung)
    nochmal = [k for k in keys if erg.get(k) == "ok"]
    if nochmal and not leise: _klingle_nochmal(nochmal, titel, text, kennung)
    if not leise and not cfg.get("_testmodus"): anmeldung.merke(erg, "alarm")

def probealarm(art, code):
    """Lauter Probealarm an genau ein Handy: 'ok', 'schluessel' (Bark kennt den Schlüssel nicht) oder 'stoerung'."""
    titel, text = PROBE_TEXTE
    try:
        if art == "i":
            r = requests.post(BARK_URL, json={"title": titel, "body": text, "group": "Unwetter", "device_key": code, **TON_LAUT}, timeout=10)
            if r.status_code == 400: return "schluessel"
        else:
            r = requests.post(NTFY_URL, json={"topic": code, "title": titel, "message": text, "priority": 5}, timeout=10)
        r.raise_for_status()
        return "ok"
    except Exception as err:
        _LOGGER.error("Probealarm Fehler: %s", type(err).__name__)
        return "stoerung"

ENTWARNUNG_NACH_SEK = 1140  # 3 ruhige Läufe in Folge (0, 10, 20 min), vorher keine Entwarnung
REGEN_ESKALATION_SEK = 1500  # deutlich mehr Regen: frühestens nach 25 min erneut alarmieren

HINWEIS = "Automatische private Vorhersage, Fehlwarnungen sind möglich. Bitte auch die amtlichen Warnungen beachten (DWD, NINA)."

RADAR_AUSFALL_SEK = 2 * 3600
VORWARNUNG_PAUSE_SEK = 3 * 3600  # dieselbe amtliche Warnung nur einmal, auch wenn der DWD sie zwischendurch erneuert

def _frisch(ende, stunden=2):
    """Schlussmeldung höchstens zwei Stunden nach dem Ende, danach interessiert sie niemanden mehr."""
    try: return time.time() - datetime.fromisoformat(ende["zeit"]).timestamp() < stunden * 3600
    except (KeyError, ValueError): return False

def alarm_manager(cfg, ampel, typ, begr, mod_txt, r3h, boeen, daten_ok=True, radar_ok=True, vorwarnung="", kommt=(), sturm_info="", flut_info="", zug_ende=None):
    """daten_ok=False (Wetterdienste ausgefallen/Ersatzbetrieb): ein laufender Alarm wird NICHT entwarnt (v2.9.7)."""
    # v2.9.1: Testmodus hat einen eigenen Alarm-Zustand -> nach dem Test keine Entwarnung an die Gruppe
    st_f = "/config/.storage/unwetter_ki_alarm" + ("_test" if cfg.get("_testmodus") else "") + ".json"
    try: st = json.load(open(st_f))
    except Exception: st = {"last_ts": 0, "last_ping_ts": 0, "active": False, "r3h": 0, "typ": ""}
    now = time.time()
    if typ == "TEST":
        # FIX K2: Test-Alarm ändert den Alarm-Zustand nicht -> keine Entwarnung 10 min später,
        # die den Zustand zurücksetzt und den nächsten Test-Alarm freigibt
        st = {"active": False}
    # ORANGE = Vorwarnung (Waldbrand/Hitze, seit v3.0.0 auch amtliche Warnung mit späterem Beginn): EINE leise Nachricht, keine Serie, kein Wecker
    if ampel == "ORANGE" and kommt:
        alt = st.get("kommt") or {}
        neu = [g for g in kommt if now - alt.get(g, 0) > VORWARNUNG_PAUSE_SEK]
        if not neu or sende_telegram(cfg, f"🟠 <b>VORWARNUNG ({cfg.get(CONF_ORT, 'Sünzhausen')})</b>\n{begr}\n<i>Der laute Alarm kommt erst, wenn es ernst wird. Bitte rechtzeitig vorbereiten.</i>", leise=True):
            st["kommt"], st["orange"] = {**alt, **{g: now for g in kommt}}, True  # solange sie ansteht, wird nichts wiederholt
            if typ != "TEST": _atomic_json_write(st_f, st)
    elif ampel == "ORANGE" and not st.get("orange"):
        sende_telegram(cfg, f"🟠 <b>VORWARNUNG ({cfg.get(CONF_ORT, 'Sünzhausen')})</b>\n{begr}\n<i>Kein Unwetteralarm, nur zur Information.</i>", leise=True)
        st["orange"] = True
        _atomic_json_write(st_f, st)
    elif ampel != "ORANGE" and st.get("orange"):
        st["orange"] = False
        _atomic_json_write(st_f, st)
    if vorwarnung:
        gemeldet = ampel == "ROT" or st.get("active") or now - st.get("vorwarnung", 0) < VORWARNUNG_PAUSE_SEK
        if gemeldet or sende_telegram(cfg, f"🟡 <b>VORWARNUNG ({cfg.get(CONF_ORT, 'Sünzhausen')})</b>\nDWD: {vorwarnung}. Im Ort ist noch keine akute Gefahr erkennbar, der Wächter prüft alle 10 Minuten. Bitte Gräben, Einläufe und Keller im Blick behalten.\n<i>Kein Unwetteralarm. Kommt die Gefahr näher, folgt ein lauter Alarm.</i>", leise=True) is not False:
            st["vorwarnung"] = now
            if typ != "TEST": _atomic_json_write(st_f, st)
    # v3.0.0: Flut und Hagel sieht oft nur das Radar. Fehlt es, ist "kein Regen" keine Entwarnung (höchstens 2 h, dann zählen die Modelle)
    if radar_ok or ampel == "ROT": st.pop("radar_weg", None)
    elif st.get("active") and st.get("typ") in ("FLUT", "HAGEL") and now - st.setdefault("radar_weg", now) < RADAR_AUSFALL_SEK: daten_ok = False
    if ampel == "ROT":
        if "ruhig_seit" in st or "ohne_daten" in st:
            for k in ("ruhig_seit", "ohne_daten"): st.pop(k, None)
            _atomic_json_write(st_f, st)
        # v2.9.7: Eskalation war durch die 60-Minuten-Sperre wirkungslos (Sturm -> Flut kam bis zu 1 h zu spät)
        seit = now - st.get("last_ping_ts", 0)
        neue_flut = bool(st.get("active")) and typ == "FLUT" and st.get("typ") != "FLUT"
        mehr_regen = bool(st.get("active")) and r3h >= st.get("r3h", 0) + 5.0 and seit > REGEN_ESKALATION_SEK
        if not st.get("active") or seit > 3600 or neue_flut or mehr_regen or st.get("offen"):
            # v3.0.0 (Michael 26.12.): dauert dieselbe Gefahr nur an, kommt die stündliche Wiederholung ohne Ton
            leise = bool(st.get("active")) and not (neue_flut or mehr_regen or st.get("offen")) and typ == st.get("typ")
            titel_map = {"FLUT": "🌊🚨 <b>STURZFLUT- & HANGABFLUSS-ALARM", "HAGEL": "🧊🚨 <b>HAGEL- & GEWITTER-ALARM", "STURM": "💨🚨 <b>STURM- & ORKAN-ALARM", "TEST": "🧪🚨 <b>TEST-ALARM / PROBEBETRIEB"}
            hdr = titel_map.get(typ, "🚨 <b>UNWETTER-ALARM")
            ts_tag = datetime.now().strftime("%Y-%m-%d %H:%M")
            pfx = "ki_test" if ("TEST-ALARM" in begr or cfg.get("_testmodus")) else "ki"
            kb = {"inline_keyboard": [[{"text": "✅ Treffer (Echtes Unwetter)", "callback_data": f"{pfx}_treffer_{ts_tag}"}, {"text": "❌ Fehlalarm", "callback_data": f"{pfx}_fehlalarm_{ts_tag}"}]]}
            mentions = (cfg.get(CONF_TG_MENTIONS) or "").strip()
            ok = sende_telegram(cfg, f"{hdr} ({cfg.get(CONF_ORT, 'Sünzhausen')}){' – DAUERT AN' if leise else ''}</b>\n{begr}\n{mod_txt}\n<i>ℹ️ {HINWEIS}</i>{'\n👤 ' + mentions if mentions else ''}", reply_markup=kb, leise=leise)
            if pfx == "ki": rueckmeldung.merke_alarm(ts_tag, typ, r3h, boeen)
            # v3.0.0: Nur die erste Telegram-Nachricht hat einen Ton, und der Weckruf kommt ganz zuletzt: jede spätere Nachricht mit Ton bricht ihn am iPhone ab
            if ok is False: pass  # Telegram gestört: den Weckruf nicht aufhalten, die Hinweise kommen beim Nachholen
            elif typ == "FLUT" and flut_info: sende_telegram(cfg, "⚠️   <b>STARKREGEN KOMMT:</b> Gräben, Einläufe und Keller jetzt prüfen!", leise=True)
            elif typ == "FLUT": sende_telegram(cfg, f"⚠️   <b>ACHTUNG HANGABFLUSS:</b> Felder nehmen keinen Regen mehr auf ({r3h} mm/3h)! Einläufe & Keller prüfen!", leise=True)
            elif typ == "HAGEL": sende_telegram(cfg, "⚠️   <b>HAGELGEFAHR:</b> Fahrzeuge, Maschinen & empfindliche Kulturen sofort schützen!", leise=True)
            elif typ == "STURM": sende_telegram(cfg, f"⚠️   <b>STURMGEFAHR ({sturm_info or f'Böen {boeen} km/h'}):</b> Lose Gegenstände, Tore & Dachfenster sichern!", leise=True)
            if not st.get("offen") or seit > 3600:
                for sende in (sende_ha_wecker, sende_weckruf):
                    sende(cfg, f"🚨 {'TEST-ALARM' if typ == 'TEST' else 'UNWETTER-ALARM'} ({cfg.get(CONF_ORT, 'Sünzhausen')}){' – dauert an' if leise else ''}", f"{begr}\n{HINWEIS}", leise=leise)
            time.sleep(10)
            sende_telegram(cfg, "🆘 <b>KI-WÄCHTER AKTIV:</b> Lage wird alle 10 Min. überwacht!", leise=True)
            if typ != "TEST":
                st.update({"last_ts": now, "last_ping_ts": now, "active": True, "r3h": r3h, "typ": typ, "offen": ok is False})
                _atomic_json_write(st_f, st)
    elif st.get("active") and not daten_ok:
        if not st.get("ohne_daten"):
            sende_telegram(cfg, "⚠️ <b>WETTERDATEN FEHLEN:</b> Der Alarm bleibt bestehen, die Lage kann gerade nicht neu bewertet werden. Bitte amtliche Warnungen (DWD WarnWetter, NINA) beachten.")
            st["ohne_daten"] = True
        st.pop("ruhig_seit", None)
        _atomic_json_write(st_f, st)
    elif st.get("active") and not cfg.get("_testmodus") and now - st.setdefault("ruhig_seit", now) < ENTWARNUNG_NACH_SEK:
        _atomic_json_write(st_f, st)  # erst nach 3 ruhigen Läufen entwarnen, sonst Alarm/Entwarnung im Wechsel
    elif st.get("active"):
        for k in ("ruhig_seit", "ohne_daten", "offen", "radar_weg"): st.pop(k, None)
        if (zug_ende or {}).get("id") and zug_ende["id"] != st.get("zug_id") and _frisch(zug_ende):
            rest, st["zug_id"] = f" {zug_ende['text'].replace('Die Vorwarnung ist aufgehoben.', '').strip()}", zug_ende["id"]
        else: rest = ""
        rest += f" Es gilt aber weiter eine Vorwarnung: {begr}" if ampel == "ORANGE" and kommt else ""
        sende_telegram(cfg, f"✅ <b>ENTWARNUNG:</b> Akute Unwettergefahr ist vorüber.{rest}")
        sende_weckruf(cfg, "✅ Entwarnung", f"Akute Unwettergefahr ist vorüber.{rest}", leise=True)
        st.update({"last_ts": 0, "last_ping_ts": 0, "active": False, "r3h": 0, "typ": ""})
        _atomic_json_write(st_f, st)
    # Michael 22.12.: nach einer Vorwarnung sagen, wie es ausging (vorbeigezogen, gestreift, durchgezogen). Leise, einmal, nie während eines Alarms
    if (zug_ende or {}).get("id") and not st.get("active") and typ != "TEST" and zug_ende["id"] != st.get("zug_id") and _frisch(zug_ende):
        angekuendigt = "REGENZELLE" in (st.get("kommt") or {})
        if not angekuendigt or sende_telegram(cfg, f"🟢 <b>REGENZELLE VORBEI ({cfg.get(CONF_ORT, 'Sünzhausen')})</b>\n{zug_ende['text']}", leise=True) is not False:
            st["zug_id"] = zug_ende["id"]
            (st.get("kommt") or {}).pop("REGENZELLE", None)  # die nächste Zelle darf wieder angekündigt werden
            _atomic_json_write(st_f, st)

def update_meldungen(ampel, titel, begr, werte, sturmwarnung=False):
    mf = "/config/.storage/unwetter_ki_meldungen.json"
    try: liste = json.load(open(mf))
    except Exception: liste = []
    b, r1, r3, bo, f6 = werte.get("boden_pct",0), werte.get("regen_1h",0), werte.get("regen_3h",0), werte.get("boeen",0), werte.get("front_6h",0)
    b_txt = f"Der Boden ist zu {b}% gesättigt – er ist randvoll und nimmt kaum noch Wasser auf." if b>=80 else (f"Der Boden ist zu {b}% gesättigt und nimmt Regen noch gut auf." if b>22 else f"Der Boden ist stark ausgetrocknet ({b}%) und verkrustet – Starkregen läuft oberflächlich ab.")
    r_txt = f"Es fallen {r1} mm/h ({r3} mm in 3h) mit Nachschub von {f6} mm/6h – Gefahr von Hangabfluss und vollen Gräben." if (r1>=10 or r3>=15 or f6>=10) else f"Niederschlag liegt aktuell bei {r1} mm/h (3h-Prognose: {r3} mm, Front 6h: {f6} mm) und bleibt unkritisch."
    w_txt = f"Starke Böen bis {bo} km/h – lose Gegenstände sichern, keine Feldarbeit mit Spritze." if bo>=60 else (f"Spürbarer Wind ({bo} km/h) – für Gebäude harmlos, zum Spritzen auf dem Feld aber zu windig." if bo>15 else f"Ruhiger Wind ({bo} km/h) – ideale Bedingungen draußen.")
    if sturmwarnung and bo < 60:  # v3.0.1: "für Gebäude harmlos" widersprach der amtlichen Sturmwarnung
        w_txt = f"In den nächsten 3 Stunden Böen bis {bo} km/h. Wegen der Sturmwarnung lose Gegenstände und Tore sichern, keine Feldarbeit mit Spritze."
    klartext = f"{begr} {b_txt} {r_txt} {w_txt}"
    b_alt = (liste[0].get("werte") or {}).get("boden_pct", 0) if liste else 0
    stufe = lambda x: 2 if x >= 80 else (0 if x <= 22 else 1)
    if not liste or liste[0].get("begr") != begr or liste[0].get("ampel") != ampel or stufe(b) != stufe(b_alt):
        liste.insert(0, {"ts": time.time(), "zeit": datetime.now().strftime("%d.%m.%Y %H:%M Uhr"), "ampel": ampel, "titel": titel, "begr": begr, "klartext": klartext, "werte": werte})
        liste = liste[:60]
        _atomic_json_write(mf, liste)
    return {"aktuell": liste[:1], "archiv": liste[1:]}

def get_tg_invite(cfg):
    tok, cid = cfg.get(CONF_TG_TOKEN), cfg.get(CONF_TG_CHAT)
    if tok and cid and str(cid).startswith("-"):
        try:
            r = requests.post(f"{TG_BASE}{tok}/getChat", json={"chat_id": cid}, timeout=8).json()
            return r.get("result", {}).get("invite_link", "")
        except Exception: pass
    return ""

_POLL_LOCK = threading.Lock()
DIALOG_SEK, DIALOG_MAX_SEK = 60, 300  # nach einer Nachricht oder Antwort so lange sofort reagieren, damit die Fragen flott kommen

def poll_telegram_feedback(cfg):
    """Knöpfe unter den Alarmen und Anmeldungen abholen. Läuft die vorige Abfrage noch, wird diese ausgelassen."""
    if not _POLL_LOCK.acquire(blocking=False): return
    try:
        aktiv, ende, warten = _poll_telegram(cfg), time.time() + DIALOG_MAX_SEK, 10
        bis = time.time() + DIALOG_SEK
        while aktiv is not None and time.time() < min(bis, ende):
            aktiv = _poll_telegram(cfg, warten)
            if aktiv: bis = time.time() + DIALOG_SEK
    finally: _POLL_LOCK.release()

def _poll_telegram(cfg, warten=1):
    """Gibt zurück: True = jemand schreibt gerade mit dem Bot, False = ruhig, None = beim ersten Mal ruhig oder Störung."""
    tok, aktiv = cfg.get(CONF_TG_TOKEN), False
    if not tok: return None
    off_f = "/config/.storage/unwetter_ki_tg_offset.json"
    try: offset = json.load(open(off_f)).get("offset", 0)
    except Exception: offset = 0
    try:
        res = requests.get(f"{TG_BASE}{tok}/getUpdates", params={"offset": offset, "timeout": warten, "allowed_updates": '["callback_query","message"]'}, timeout=warten + 7).json()
        for upd in res.get("result", []):
            offset = max(offset, upd["update_id"] + 1)
            if upd.get("message"):
                anmeldung.verarbeite_nachricht(cfg, upd["message"])
                aktiv = aktiv or (upd["message"].get("chat") or {}).get("type") == "private"
                continue
            cb = upd.get("callback_query") or {}
            data, cb_id, msg = cb.get("data", ""), cb.get("id"), cb.get("message") or {}
            if anmeldung.ANTWORT.fullmatch(data):
                aktiv = True
                text, knoepfe = anmeldung.verarbeite_antwort((cb.get("from") or {}).get("id"), data)
                requests.post(f"{TG_BASE}{tok}/answerCallbackQuery", json={"callback_query_id": cb_id}, timeout=5)
                if msg.get("chat", {}).get("id") and msg.get("message_id"):
                    requests.post(f"{TG_BASE}{tok}/editMessageText", json={"chat_id": msg["chat"]["id"], "message_id": msg["message_id"], "text": text, **({"reply_markup": knoepfe} if knoepfe else {})}, timeout=5)
                continue
            if not data.startswith(("ki_treffer_", "ki_fehlalarm_", "ki_test_")): continue
            if data.startswith("ki_test_"):
                text = "🧪 Test: " + ("Treffer" if "treffer_" in data else "Fehlalarm") + " quittiert"
                knoepfe = {"inline_keyboard": [[{"text": text, "callback_data": "done"}]]}
            else:
                text, knoepfe = rueckmeldung.stimme((cb.get("from") or {}).get("id"), (msg.get("chat") or {}).get("id"), cfg.get(CONF_TG_CHAT), data)
            requests.post(f"{TG_BASE}{tok}/answerCallbackQuery", json={"callback_query_id": cb_id, "text": text}, timeout=5)
            if knoepfe and msg.get("chat", {}).get("id") and msg.get("message_id"):
                requests.post(f"{TG_BASE}{tok}/editMessageReplyMarkup", json={"chat_id": msg["chat"]["id"], "message_id": msg["message_id"], "reply_markup": knoepfe}, timeout=5)
        _atomic_json_write(off_f, {"offset": offset})
        return True if aktiv else False if warten > 1 else None
    except Exception as err:
        _LOGGER.debug("Telegram Poll Hinweis: %s", str(err).replace(str(tok), "***"))
        # Eine fehlerhafte Nachricht nicht endlos wiederholen, sonst kommen keine Anmeldungen mehr an
        _atomic_json_write(off_f, {"offset": offset})
        return None

# --- v2.7.4: Lern-Archiv (ein Eintrag pro Tag, für die Webseite) ---
LERN_ARCHIV_MAX = 400
_RE_AUC = re.compile(r"(Flut|Sturm|Hagel)\D{0,6}AUC (\d\.\d+)")
_RE_TAGE = re.compile(r"(\d+) Tage, (\d+) kritisch, AUC (\d\.\d+)")

def lern_eintrag(lern_log, justage, mos, datum):
    """Kompakter Tages-Schnappschuss: Modellgüte, Flut-Tage, Schwellen, MOS-Trefferquote, Gewichte."""
    raw, info = (lern_log or {}).get("raw_output", ""), (lern_log or {}).get("info", "")
    auc = {k.lower(): float(v) for k, v in _RE_AUC.findall(raw)}
    m = _RE_TAGE.search(raw)
    if m:
        auc.setdefault("flut", float(m.group(3)))
    mos = mos or {}
    return {
        "d": datum, "info": info, "auc": auc,
        "tage": int(m.group(1)) if m else None, "krit": int(m.group(2)) if m else None,
        "j": {k: v for k, v in (justage or {}).items() if isinstance(v, (int, float))},
        "mos": mos.get("treffer_quote") or {}, "bias": mos.get("bias") or {}, "w": mos.get("modell_gewichte") or {}, "wq": mos.get("gewichte_quelle"),
    }

def lern_archiv_fortschreiben(lern_log, justage, mos):
    """Hängt pro Kalendertag einen Eintrag an (gleicher Tag = überschreiben). Gibt die Liste zurück."""
    pfad = os.path.join(DATEN_DIR, "lern_archiv.json")
    try:
        archiv = json.load(open(pfad, encoding="utf-8"))
        if not isinstance(archiv, list): archiv = []
    except Exception:
        archiv = []
    neu = lern_eintrag(lern_log, justage, mos, datetime.now().strftime("%Y-%m-%d"))
    if archiv and archiv[-1].get("d") == neu["d"]:
        if archiv[-1] == neu: return archiv
        archiv[-1] = neu
    else:
        archiv.append(neu)
    archiv = archiv[-LERN_ARCHIV_MAX:]
    try:
        os.makedirs(DATEN_DIR, exist_ok=True)
        _atomic_json_write(pfad, archiv)
    except Exception as err:
        _LOGGER.error("Lern-Archiv nicht gespeichert: %s", err)
    return archiv
