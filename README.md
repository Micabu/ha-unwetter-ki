# ⛈ Unwetter- & Flut-KI Wächter für Home Assistant (v2.9.5)

Ein lokales hydrometeorologisches Frühwarnsystem für Home Assistant (entwickelt für Raspberry Pi 5 / HA OS). Die Integration verbindet DWD-Radar, eine echte DWD-Messstation, Ensemble-Vorhersagen, regionale Pegel und drei getrennte Machine-Learning-Modelle. Daraus berechnet sie alle 10 Minuten eine Ampel für **Sturzflut/Hangabfluss**, **Dauerregen**, **Sturm** und **Hagel**.

> Privates Projekt ohne Gewähr. Ersetzt keine amtlichen Warnungen (DWD WarnWetter, NINA, Hochwassernachrichtendienst Bayern). Bei Gefahr: 112.

## 🔬 Methodik (v2.9.x)

### 1. Daten
- **9 Punkte in zwei Ringen:** Zentrum, Nahring 5 km (N/O/S/W), Fernring 15 km (NW/NO/SO/SW), automatisch gleichmäßig um den eingestellten Ort, für Zulauf-Erkennung.
- **Wettermodelle:** Open-Meteo Best Match (stündlich, −48 h bis +7 Tage) plus **ICON-D2**, **ECMWF IFS** und **GFS**, über die Uhrzeit ausgerichtet.
- **Ensemble:** 20 Läufe ICON-D2-EPS (Open-Meteo Ensemble-API) → Regenwahrscheinlichkeit.
- **DWD-Radar RV** (5-Minuten-Werte mit 2-Stunden-Vorschau, über Bright Sky) an den 5 Nahpunkten; Rückfall RADOLAN-RW (Stundensumme, älter als 120 min = Ausfall).
- **DWD-Station Weihenstephan** (über Bright Sky): echte Messwerte für Temperatur, Taupunkt, Feuchte, Druck, Wind, Böen, Regen, Sonne, Bewölkung, Sicht.
- **DWD-Warnungen** für Freising und 5 Nachbarkreise, **Pegel** Moosach, Glonn, Amper, Isar (HND Bayern, nur informativ).

### 2. KI-Modelle (nur numpy)
L2-regularisierte logistische Regression mit Klassengewichten, Blockweise kreuzvalidiert:
- **🌊 Flut (AUC 0.76, Stand 21.12.2026):** Regen 1 h / 3 h / 24 h, Bodenfeuchte, Abflussindex.
- **💨 Sturm (AUC 0.93):** Spitzenböen, 3-h-Druckabfall, Regen 3 h.
- **🧊 Hagel (AUC 0.86):** konvektive Regenspitze (April–September), Druckabfall, Bodenfeuchte.
- **Lernen:** Neutraining aller drei Modelle täglich 03:00 Uhr (Schalter „KI-Auto-Lernmodus“). Telegram-Rückmeldungen (`✅ Treffer` / `❌ Fehlalarm`) werden als Stimmen gesammelt und verändern das Lernen nicht direkt. Schwellen werden innerhalb fester Grenzen nachjustiert und sind einzeln sperrbar.

### 3. Regeln und Ampel
- **ROT:** Regen ≥ 20 mm/h oder ≥ 28 mm/3 h (bei vollem, gefrorenem oder verkrustetem Boden 12 / 18 mm), Dauerregen ≥ 45 mm/24 h bei vollem Boden, Böen ≥ 85 km/h, Hagel (CAPE ≥ 1.500 J/kg + Regen), Glatteis, passende DWD-Warnungen.
- **ORANGE (Vorwarnung):** Waldbrand Stufe 4–5, Hitze ab 35 °C. Eine leise Telegram-Nachricht, nie ROT, kein Wecker.
- **GELB:** Hinweise (z. B. Dauerregen ≥ 30 mm/24 h, Böen ≥ 60 km/h, KI-Voralarm, Glätte, Spätfrost, DWD-Warnung).
- Bodenfeuchte-Skala 0,15–0,45 m³/m³ = 0–100 %.

### 4. Wächter-KI und Lernen in allen Sparten
- **Wächter-KI (ab v2.8.0):** Prognose-Archiv (400 Tage), Vergleich mit der DWD-Station, Modellgewichte, Vertrauenswert, täglicher Prüfbericht 06:05 nur an den Betreiber.
- **Sparten (ab v2.9.0):** Temperatur-/Böen-Korrektur, Pegel-Vorschläge, Abgleich Glätte und Waldbrand mit dem DWD.
- **Testmodus (ab v2.9.1):** Alarme nur an den Test-Chat, künstliche Testlagen, Webseite zeigt TESTBETRIEB.

### 5. Alarmierung und Ausfallsicherheit
- **ROT:** Telegram-Alarmserie mit `@Benutzername`-Erwähnung, optional kritischer Push über die HA-App, automatische Entwarnung.
- **Kontrolllicht (Plausibilitäts-Check):** prüft bei jedem Lauf Punkte, Radar, Stationsalter, Modell gegen echte Messung (Temperatur, Druck, Regen, Böen). Sensor „Plausibilitäts-Check (Kontrolllicht)“, ändert die Ampel nicht.
- **Ausfälle:** Open-Meteo zweiter Versuch bei 503/Timeout, sonst Bright Sky; einzelne Dienste brechen den Lauf nie ab.
- **Heartbeat:** optionaler Ping an Healthchecks.io meldet einen Ausfall von Rechner oder Internet.
- Validierung inkl. Rückwärtstest an 6 echten Ereignissen: siehe Doku in der Web-App.

## 🚀 Installation via HACS
1. **HACS** → **Integrationen** → Drei Punkte oben rechts → **Benutzerdefinierte Repositories**.
2. Repository `Micabu/ha-unwetter-ki` (Kategorie: **Integration**) hinzufügen, herunterladen und Home Assistant neu starten.
3. Unter **Einstellungen → Geräte & Dienste → + Integration hinzufügen** nach **„Unwetter- & Flut-KI Wächter“** suchen.
4. Optional unter **Konfigurieren**: Telegram, GitHub (für die Web-App), @Erwähnungen, HA-App-Wecker, Heartbeat-URL.

Gelernte Ereignisse und Modelle liegen in `/config/unwetter_ki_daten` und überleben Updates.

## Lizenz
MIT-Lizenz, siehe [LICENSE](LICENSE). Der Code darf genutzt und angepasst werden, der Urheberhinweis muss erhalten bleiben. Keine Gewähr.
