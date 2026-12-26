#!/usr/bin/env python3
"""Anmeldung für den lauten Alarm mit einem eigenen Test-Bot ausprobieren, 30 Minuten lang.

Der laufende Wächter und sein Bot sind nicht beteiligt. Nötig im selben Ordner: testbot.txt (Token des Test-Bots) und anmelden.html.
Die Seite liegt so lange im Heimnetz unter http://<Home Assistant>:8123/local/waechter_test/anmelden/index.html"""
import json, os, shutil, sys, time
import kopie_lauf as k

DATEN, WEB = os.path.join(k.ORDNER, "daten_anmeldung"), os.path.join(k.CONFIG, "www", "waechter_test")
MINUTEN = 30


def main():
    with open(os.path.join(k.ORDNER, "testbot.txt"), encoding="utf-8") as f:
        cfg = {"telegram_token": f.read().strip(), "telegram_chat_id": "", "ort": "Test"}
    live = next((e["data"] for e in k.lies(os.path.join(k.LIVE_STORE, "core.config_entries"))["data"]["entries"] if e.get("domain") == "unwetter_ki"), {})
    if cfg["telegram_token"] == live.get("telegram_token"):
        sys.exit("Abbruch: Das ist der Bot des laufenden Wächters. Bitte einen eigenen Test-Bot anlegen.")
    cfg["telegram_test_chat_id"] = live.get("telegram_test_chat_id", "")  # Betreiber: darf Liste und Entfernen
    k.vorbereiten(DATEN)
    uk = k.lade_waechter(DATEN)
    bot = uk.anmeldung.bot_name(cfg)
    if not bot:
        sys.exit("Abbruch: Telegram kennt diesen Token nicht.")
    os.makedirs(os.path.join(WEB, "anmelden"), exist_ok=True)
    try:
        shutil.copyfile(os.path.join(k.ORDNER, "anmelden.html"), os.path.join(WEB, "anmelden", "index.html"))
        with open(os.path.join(WEB, "status.json"), "w", encoding="utf-8") as f:
            json.dump({"anmeldung": {"bot": bot}}, f)
        print(f"Test-Bot @{bot} läuft {MINUTEN} Minuten", flush=True)
        ende = time.time() + MINUTEN * 60
        while time.time() < ende:
            uk.helpers.poll_telegram_feedback(cfg)
            time.sleep(3)
        print(f"Ende. Angemeldet: {len(uk.anmeldung.empfaenger('i'))} iPhone, {len(uk.anmeldung.empfaenger('a'))} Android")
    finally:
        shutil.rmtree(WEB, ignore_errors=True)


if __name__ == "__main__":
    main()
