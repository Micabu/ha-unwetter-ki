# ⛈️ Unwetter- & Flut-KI Wächter für Home Assistant

Eine eigenständige Home-Assistant-Integration mit lokaler KI-Bewertung, Multi-Wettermodell-Abgleich und automatischer Einzugsgebiets-Analyse (Trichter- & Oberflächenabfluss-Überwachung).

## 🌟 Funktionen im Überblick
- **Automatische Ortserkennung:** Einfach Ortsnamen eingeben – Koordinaten und ein 3-Sektoren-Einzugsgebiet (Zentrum, West, Süd) werden automatisch berechnet.
- **Multi-Modell-KI-Abgleich:** Vergleicht **DWD ICON-D2**, **ECMWF IFS** und **NOAA GFS** alle 10 Minuten miteinander und entscheidet nach deiner gewählten Strategie.
- **Boden- & Regendauer-Analyse:** Misst die ununterbrochene Regendauer am Stück, die Bodensättigung in % sowie den Sättigungs-Trend.
- **Intelligente Stufenlogik:** Vermeidet Fehlalarme im Winter – eine Warnung wird erst ausgelöst, wenn gesättigte Böden auf einsetzenden Regen treffen.
- **Telegram-Sofortalarm & Watchdog:** Sendet bei Stufe ROT automatisch Push-Nachrichten über Telegram und überwacht die Aktualität der Daten.

---

## 🚀 Installation in Home Assistant
1. Kopiere den Ordner `custom_components/unwetter_ki` in dein Home-Assistant-Verzeichnis `/config/custom_components/`.
2. Starte Home Assistant neu (**Einstellungen → System → Neu starten**).
3. Gehe zu **Einstellungen → Geräte & Dienste → + Integration hinzufügen**.
4. Suche nach **„Unwetter- & Flut-KI Wächter“** und gib deinen Ort ein.

---

## 🎛️ Erklärung aller Regler & Optionen (im Gerät einstellbar)

| Regler / Auswahl | Standard | Bedeutung & Empfehlung |
| :--- | :---: | :--- |
| **Kritische Bodensättigung (%)** | `80 %` | Ab diesem Wert gilt der Ackerboden als voll gesättigt und nimmt kaum noch Wasser auf. |
| **Regen-Schwelle Hinweis (Gelb)** | `4.0 mm` | Fällt bei vollem Boden mindestens diese Regenmenge (in 3 Std.), schaltet die Ampel auf **GELB**. |
| **Starkregen-Schwelle Alarm (Rot)** | `12.0 mm` | Fällt bei vollem Boden dieser Starkregen (in 3 Std.), schaltet die Ampel auf **ROT** und löst Telegram-Alarm aus. |
| **KI-Empfindlichkeit (%)** | `50 %` | Steuert die Strenge der KI-Bewertung (höher = warnt früher/vorsichtiger; niedriger = nur bei extremen Lagen). |
| **Wettermodell-Entscheidung** | `KI-Gewichtet` | **KI-Gewichtet:** 50% ICON-D2, 35% ECMWF, 15% GFS.<br>**Vorsichtig (Max):** Nimmt immer das strengste Modell.<br>**Konservativ (Median):** Warnt nur, wenn mindestens 2 von 3 Modellen Regen melden. |
| **App-Farbschema** | `Dunkel` | Steuert das Design der optionalen Web-App (`Dunkel`, `Hell`, `Kontrast`). |

---

## 📱 Telegram-Alarm einrichten (Optional)
1. Öffne in Telegram **`@BotFather`**, sende `/newbot` und kopiere den **Bot-Token**.
2. Starte deinen neuen Bot einmal mit `/start`.
3. Schreibe **`@userinfobot`** an, um deine **Chat-ID** zu erhalten (für Gruppen den Bot in die Gruppe einladen und die Gruppen-ID mit `-` davor eintragen).
4. Beide Werte beim Einrichten der Integration eintragen – fertig!
