#!/bin/sh
echo "Installiere Unwetter- & Flut-KI Waechter fuer Home Assistant..."
mkdir -p /config/custom_components
rm -rf /config/custom_components/unwetter_ki
cp -r custom_components/unwetter_ki /config/custom_components/
echo "Fertig! Bitte starte jetzt Home Assistant neu (Einstellungen -> System -> Neu starten)."
