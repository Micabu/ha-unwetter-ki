#!/bin/sh
echo "Installiere Unwetter- & Flut-KI Waechter fuer Home Assistant..."
KOMP=/config/custom_components/unwetter_ki
DATEN=/config/unwetter_ki_daten
mkdir -p /config/custom_components "$DATEN"
# FIX K5: Gelernte Ereignisse & Modelle VOR dem Loeschen sichern/uebernehmen (nie ueberschreiben)
for f in gelernte_ereignisse.json hagel_ereignisse.json sturm_ereignisse.json \
         model.json model_flut.json model_hagel.json model_sturm.json; do
  if [ -f "$KOMP/$f" ] && [ ! -f "$DATEN/$f" ]; then
    cp -p "$KOMP/$f" "$DATEN/$f" && echo "  uebernommen: $f -> $DATEN"
  fi
done
rm -rf "$KOMP"
cp -r custom_components/unwetter_ki /config/custom_components/
echo "Fertig! Bitte starte jetzt Home Assistant neu (Einstellungen -> System -> Neu starten)."
