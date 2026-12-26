import json, os, shutil

KOPIE = "/config/waechter_kopie"
TOKEN_DATEI = f"{KOPIE}/testbot.txt"
WEB = "/config/www/waechter_test"


def vorbereiten():
    """Eigene Ordner anlegen, Anmeldeseite ins Heimnetz legen, Token des Test-Bots lesen."""
    for d in ("storage", "lernen"):
        os.makedirs(f"{KOPIE}/daten_ha/{d}", exist_ok=True)
    os.makedirs(f"{WEB}/anmelden", exist_ok=True)
    shutil.copyfile(f"{KOPIE}/anmelden.html", f"{WEB}/anmelden/index.html")
    with open(TOKEN_DATEI, encoding="utf-8") as f:
        return f.read().strip()


def schreibe_status(bot):
    with open(f"{WEB}/status.json", "w", encoding="utf-8") as f:
        json.dump({"anmeldung": {"bot": bot}}, f)


def aufraeumen():
    """Beim Löschen der Integration: Seite, angemeldete Handys und Token entfernen."""
    shutil.rmtree(WEB, ignore_errors=True)
    shutil.rmtree(f"{KOPIE}/daten_ha", ignore_errors=True)
    if os.path.exists(TOKEN_DATEI):
        os.remove(TOKEN_DATEI)
