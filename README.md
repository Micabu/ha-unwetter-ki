# Unwetter-KI Sünzhausen (v2.0.0)
Dies ist eine hochentwickelte Home-Assistant-Integration zur lokalen Unwetterwarnung.
Sie vereint 19-Modell-Ensemble-Vorhersagen (ICON-D2), Echtzeit-Radardaten des DWD und Live-Messwerte der Station Weihenstephan.

## Installation via HACS (Empfohlen)
1. Öffne HACS in Home Assistant.
2. Gehe auf "Integrationen" -> Drei Punkte oben rechts -> "Benutzerdefinierte Repositories".
3. Füge diese URL hinzu: `https://github.com/Micabu/ha-unwetter-ki` (Kategorie: Integration).
4. Suche nach "Unwetter-KI", installiere sie und starte Home Assistant neu.

## Manuelle Installation
1. Lade den Ordner `custom_components/unwetter_ki` herunter.
2. Kopiere ihn nach `/config/custom_components/` in deinem Home Assistant.
3. Starte Home Assistant neu.
4. Füge die Integration unter "Einstellungen -> Geräte & Dienste" hinzu.
