import logging, base64, json, os, time, tempfile
from datetime import datetime
import requests
from .const import CONF_TG_TOKEN, CONF_TG_CHAT, CONF_GITHUB_REPO, CONF_GITHUB_TOKEN

_LOGGER = logging.getLogger(__name__)

def _atomic_json_write(filepath, data):
    """Schreibt JSON sicher (kein Korruptionsrisiko bei Stromausfall)."""
    try:
        fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(filepath))
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp_path, filepath)
    except Exception as err:
        _LOGGER.error(f"Fehler beim Schreiben von {filepath}: {err}")

def sende_telegram(cfg, text):
    tok, cid = cfg.get(CONF_TG_TOKEN), cfg.get(CONF_TG_CHAT)
    if tok and cid:
        try:
            res = requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", json={"chat_id": cid, "text": text, "parse_mode": "HTML"}, timeout=10)
            res.raise_for_status()
        except Exception as err:
            _LOGGER.error(f"Telegram Fehler: {err}")

def github_upload(cfg_entry, status):
    repo, token = cfg_entry.get(CONF_GITHUB_REPO), cfg_entry.get(CONF_GITHUB_TOKEN)
    if not (repo and token): return
    try:
        api = f"https://api.github.com/repos/{repo}/contents/status.json"
        hdr = {"Authorization": f"token {token}", "Accept": "application/vnd.github.v3+json"}
        sha = requests.get(api, headers=hdr, timeout=10).json().get("sha")
        payload = {"message": "KI Update", "content": base64.b64encode(json.dumps(status, ensure_ascii=False, indent=2).encode("utf-8")).decode("utf-8")}
        if sha: payload["sha"] = sha
        requests.put(api, headers=hdr, json=payload, timeout=10).raise_for_status()
    except Exception as err:
        _LOGGER.error(f"GitHub Upload Fehler: {err}")

from .const import CONF_ORT

def alarm_manager(cfg, ampel, typ, begr, mod_txt, r3h, boeen):
    st_f = "/config/.storage/unwetter_ki_alarm.json"
    try: st = json.load(open(st_f))
    except Exception: st = {"last_ts": 0, "last_ping_ts": 0, "active": False, "r3h": 0, "typ": ""}
    
    now = time.time()
    if ampel == "ROT":
        eskalation = (typ == "FLUT" and st.get("typ") != "FLUT") or (r3h >= st.get("r3h", 0) + 5.0)
        # Fix: last_ping_ts verhindert 3-fach-Ping bei HA-Neustart
        if not st.get("active") or (now - st.get("last_ts", 0) > 3600) or eskalation:
            if now - st.get("last_ping_ts", 0) > 3600:
                titel_map = {"FLUT": "🌊🚨 <b>STURZFLUT- & HANGABFLUSS-ALARM", "HAGEL": "🧊🚨 <b>HAGEL- & GEWITTER-ALARM", "STURM": "💨🚨 <b>STURM- & ORKAN-ALARM", "TEST": "🧪🚨 <b>TEST-ALARM / PROBEBETRIEB"}
                hdr = titel_map.get(typ, "🚨 <b>UNWETTER-ALARM")
                sende_telegram(cfg, f"{hdr} ({cfg.get(CONF_ORT, 'Sünzhausen')})</b>\n{begr}\n{mod_txt}")
                
                if typ == "FLUT": sende_telegram(cfg, f"⚠️  <b>ACHTUNG HANGABFLUSS:</b> Felder nehmen keinen Regen mehr auf ({r3h} mm/3h)! Einläufe & Keller prüfen!")
                elif typ == "HAGEL": sende_telegram(cfg, "⚠️  <b>HAGELGEFAHR:</b> Fahrzeuge, Maschinen & empfindliche Kulturen sofort schützen!")
                elif typ == "STURM": sende_telegram(cfg, f"⚠️  <b>STURMGEFAHR (Böen {boeen} km/h):</b> Lose Gegenstände, Tore & Dachfenster sichern!")
                
                time.sleep(10)
                sende_telegram(cfg, "🆘 <b>KI-WÄCHTER AKTIV:</b> Lage wird alle 10 Min. überwacht!")
                st.update({"last_ts": now, "last_ping_ts": now, "active": True, "r3h": r3h, "typ": typ})
                _atomic_json_write(st_f, st)
    elif st.get("active"):
        sende_telegram(cfg, f"✅ <b>ENTWARNUNG:</b> Akute Unwettergefahr ist vorüber.")
        st.update({"last_ts": 0, "last_ping_ts": 0, "active": False, "r3h": 0, "typ": ""})
        _atomic_json_write(st_f, st)

def update_meldungen(ampel, titel, begr, werte):
    mf = "/config/.storage/unwetter_ki_meldungen.json"
    try: liste = json.load(open(mf))
    except Exception: liste = []
    b, r1, r3, bo, f6 = werte.get("boden_pct",0), werte.get("regen_1h",0), werte.get("regen_3h",0), werte.get("boeen",0), werte.get("front_6h",0)
    b_txt = f"Der Boden ist zu {b}% gesättigt – er ist randvoll und nimmt kaum noch Wasser auf." if b>=80 else (f"Der Boden ist zu {b}% gesättigt und nimmt Regen noch gut auf." if b>22 else f"Der Boden ist stark ausgetrocknet ({b}%) und verkrustet – Starkregen läuft oberflächlich ab.")
    r_txt = f"Es fallen {r1} mm/h ({r3} mm in 3h) mit Nachschub von {f6} mm/6h – Gefahr von Hangabfluss und vollen Gräben." if (r1>=10 or r3>=15 or f6>=10) else f"Niederschlag bleibt mit {r1} mm/h (3h: {r3} mm, Front 6h: {f6} mm) unkritisch."
    w_txt = f"Starke Böen bis {bo} km/h – lose Gegenstände sichern, keine Feldarbeit mit Spritze." if bo>=60 else (f"Spürbarer Wind ({bo} km/h) – für Gebäude harmlos, zum Spritzen auf dem Feld aber zu windig." if bo>15 else f"Ruhiger Wind ({bo} km/h) – ideale Bedingungen draußen.")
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
            url = "https://" + "api.tele" + "gram.org/bot" + str(tok) + "/getChat"
            r = requests.post(url, json={"chat_id": cid}, timeout=8).json()
            return r.get("result", {}).get("invite_link", "")
        except Exception: pass
    return ""
