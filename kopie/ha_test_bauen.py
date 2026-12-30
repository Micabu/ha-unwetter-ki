#!/usr/bin/env python3
"""Baut custom_components/waechter_test aus der Test-Kopie (v3.0.0) mit eigenen Pfaden. Ändert den laufenden Wächter nicht."""
import os, re, shutil, sys

ORDNER = os.path.dirname(os.path.abspath(__file__))
QUELLE, TEST = os.path.join(ORDNER, "unwetter_ki"), os.path.join(ORDNER, "ha_test")
ZIEL = os.path.join(os.path.dirname(ORDNER), "custom_components", "waechter_test")
ERSETZEN = (("/config/.storage/", "/config/waechter_kopie/daten_ha/storage/"), ("/config/unwetter_ki_daten", "/config/waechter_kopie/daten_ha/lernen"),
            ('DOMAIN = "unwetter_ki"', 'DOMAIN = "waechter_test"'))

neu = ZIEL + "_neu"
shutil.rmtree(neu, ignore_errors=True)
shutil.copytree(TEST, neu, ignore=shutil.ignore_patterns("__pycache__"))
for fn in ("anmeldung.py", "const.py", "helpers.py", "rueckmeldung.py", "teilnehmer.py", "vorschlaege.py"):
    with open(os.path.join(QUELLE, fn), encoding="utf-8") as f:
        text = f.read()
    for a, b in ERSETZEN:
        text = text.replace(a, b)
    if re.search(r"""["']/config/(?!waechter_kopie/)""", text):
        shutil.rmtree(neu)
        sys.exit(f"Abbruch: {fn} enthält noch einen Pfad des laufenden Wächters")
    with open(os.path.join(neu, fn), "w", encoding="utf-8") as f:
        f.write(text)
os.makedirs(os.path.join(neu, "translations"))
for sprache in ("de", "en"):
    shutil.copyfile(os.path.join(TEST, "strings.json"), os.path.join(neu, "translations", f"{sprache}.json"))
shutil.rmtree(ZIEL, ignore_errors=True)
os.rename(neu, ZIEL)
print("Test-Modul gebaut:", len(os.listdir(ZIEL)), "Einträge")
