# ⛈ Unwetter- & Flut-KI Wächter für Home Assistant (v2.4.0)

Ein lokales, edge-basiertes hydrometeorologisches Frühwarnsystem für Home Assistant (entwickelt für Raspberry Pi 5 / HA OS). Die Integration kombiniert hochauflösende DWD-Radardaten, probabilistische Ensemble-Vorhersagen, regionale Flusspegel und drei physikalisch getrennte Machine-Learning-Modelle zur präzisen Vorhersage von **Sturzfluten/Hangabfluss**, **Sturm/Orkan** und **Hagel/Konvektion**.

## 🔬 Wissenschaftliche Methodik & Architektur (v2.4.0)

### 1. Multi-Hazard-KI (3 getrennte Spezial-Modelle, Pure Numpy)
Um gegenseitige Feature-Verwässerung zu vermeiden, nutzt das System drei spezialisierte Modelle (Logistische Regression auf 5+ Jahren / > 2.175 Tagen Reanalyse- & Live-Daten):
- **🌊 Flut & Hangabfluss (AUC 0.82):** Bewertet 1h-, 3h- und 24h-Niederschlag, Oberbodenfeuchte (`soil_moisture_0`) und den Oberflächenabfluss-Index (`runoff_index`).
- **💨 Sturm & Orkan (AUC 0.83):** Bewertet Spitzenböen (`wind_gusts_max`), 3h-Luftdruckabfall (`pressure_drop_3h`) und Sturmtief-Niederschlag.
- **🧊 Hagel & Konvektion (AUC 0.86):** Trainiert auf dokumentierte Hagel- & Superzellen-Ereignisse aus Freising/Oberbayern anhand konvektiver Niederschlags-Spitzen, Druckabfall und Sommer-Konvektion.
- **Selbstlernen & XAI:** Nächtliches Neutraining um 03:00 Uhr + interaktives Telegram-Feedback (`✅ Treffer` / `❌ Fehlalarm`). Alle 3 AUC-Werte und Gewichts-Änderungen erscheinen transparent in Home Assistant.

### 2. Multi-Modell-Ensemble, KI-MOS & Reality-Check
- **19-Member-Ensemble (ICON-D2 EPS):** Echte Eintrittswahrscheinlichkeiten aus 19 streuenden DWD-Ensemble-Läufen.
- **Multi-Modell-Fusion & KI-MOS:** Kombiniert **DWD ICON-D2**, **ECMWF IFS** und **NOAA GFS** inklusive täglicher Bias-Korrektur (Model Output Statistics) anhand realer Messwerte.
- **DWD-Radar (RADOLAN-RW) & Station Weihenstephan:** Alle 10 Minuten Abgleich des 1,1-km-Radarkomposits (HDF5 / polar-stereografisch) mit den Live-Messwerten vor Ort.
- **2-stufiges 360°-Radar (9 Sektoren: Zentrum + 5-km-Nahring & 14-km-Fernring) & Umkreis-Hydrologie:** Überwacht Zentrum, Sektor West & Sektor Süd, 5 Nachbarlandkreise (DWD BrightSky) sowie Live-Pegel vom HND Bayern (Moosach, Glonn, Amper, Isar).

### 3. KI-Guardrails, Alarmierung & 24/7-Ausfallsicherheit
- **Bodenphysik-Guardrails:** Dynamische Absenkung der Flutschwellen bei gesättigtem (> 80 %), verkrustetem (< 22 %) oder gefrorenem Boden (<= 0 °C); saisonaler Spätfrost-Check (April–Oktober).
- **Stufe ORANGE (Vorwarnung, ab v2.5.0):** Waldbrand Stufe 4–5 und Hitze ab 35 °C lösen keinen Alarm aus, sondern eine einzelne leise Telegram-Nachricht. Flut, Sturm, Hagel und Glatteis bleiben ROT.
- **Wecker-Alarmierung:** 3-fache Telegram-Alarmserie bei ROT inklusive `@Benutzername`-Erwähnung (umgeht Gruppen-Stummschaltung) + optionalem kritischem Push über die Home Assistant Companion App.
- **24/7-Schutz:** Automatischer BrightSky-Fallback bei Open-Meteo-Ausfall + externer Dead-Man's-Switch (Heartbeat-Ping, z. B. Healthchecks.io).

## 🚀 Installation via HACS
1. **HACS** → **Integrationen** → Drei Punkte oben rechts → **Benutzerdefinierte Repositories**.
2. Repository `Micabu/ha-unwetter-ki` (Kategorie: **Integration**) hinzufügen, herunterladen und Home Assistant neu starten.
3. Unter **Einstellungen → Geräte & Dienste → + Integration hinzufügen** nach **„Unwetter- & Flut-KI Wächter“** suchen.


## Lizenz
MIT-Lizenz, siehe [LICENSE](LICENSE). Der Code darf genutzt und angepasst werden, der Urheberhinweis muss erhalten bleiben. Keine Gewähr.
