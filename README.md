# ⛈️ Unwetter- & Flut-KI Wächter für Home Assistant

Eine eigenständige Home-Assistant-Integration mit lokaler KI-Bewertung, 3-Modelle-Wetterabgleich (**DWD ICON-D2**, **ECMWF IFS**, **NOAA GFS**), Bodenfeuchte-Trendanalyse, Selbstlern-Funktion und Telegram-Sofortalarm.

## 🚀 Installation in Home Assistant (2 Wege)

### Weg 1: Über den Home Assistant Marketplace / HACS (Benutzerdefiniertes Repository)
1. Füge `https://github.com` als benutzerdefiniertes Repository (Typ: **Integration**) hinzu.
2. Lade **„Unwetter- & Flut-KI Wächter“** herunter und starte Home Assistant neu.

### Weg 2: Manuelle 1-Klick-Installation (ohne Store)
1. Öffne das Terminal in Home Assistant und führe aus:
   ```bash
   git clone https://github.com && cd ha-unwetter-ki && ./install.sh
   ```
2. Starte Home Assistant neu (**Einstellungen → System → Neu starten**).

## ⚙️ Einrichtung
1. Gehe zu **Einstellungen → Geräte & Dienste → + Integration hinzufügen**.
2. Suche nach **„Unwetter- & Flut-KI Wächter“**.
3. Gib deinen Ort ein (z. B. *Sünzhausen*) und wähle im zweiten Schritt den exakten Ortsteil sowie optional deine Telegram-Daten aus.
4. Über das Zahnrad-Symbol (**Konfigurieren**) lassen sich alle Zugangsdaten jederzeit nachträglich ändern, ohne dass Dashboard-Entitäten verloren gehen.
