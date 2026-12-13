# ⛈️ Unwetter- & Flut-KI Wächter für Home Assistant (v2.1.0)

Ein lokales, edge-basiertes hydrometeorologisches Frühwarnsystem für Home Assistant. Die Integration kombiniert hochauflösende DWD-Radardaten, probabilistische Ensemble-Vorhersagen und ein lokal trainiertes Machine-Learning-Modell zur präzisen Vorhersage von Sturzfluten, Oberflächenabfluss, Hagel und Sturm.

---

## 🔬 Wissenschaftliche Methodik & Systemarchitektur

### 1. Multi-Modell-Ensemble & Probabilistische Prognose
* **19-Member-Ensemble (ICON-D2 EPS):** Auswertung der streuenden Ensemble-Läufe des Deutschen Wetterdienstes zur Berechnung echter Eintrittswahrscheinlichkeiten statt deterministischer Einzelwerte.
* **Multi-Modell-Fusion:** Kombinierte Auswertung von **DWD ICON-D2** (2,2 km Auflösung), **ECMWF IFS** und **NOAA GFS** über dynamisch gewichtbare Modell-Parameter.
* **3-Sektoren-Einzugsgebietsanalyse (Topografischer Trichter):** Überwachung des Zielorts sowie der vorgelagerten Anströmsektoren (West/Süd), um heranziehende Konvektionszellen und Hangabfluss-Szenarien frühzeitig zu erfassen.

### 2. Echtzeit-Radar-Fernerkundung & Bodenhydrologie
* **DWD-Radar-HDF5-Verarbeitung:** Direkte Extraktion und Georeferenzierung binärer Radar-Komposite mittels `h5py` und `pyproj` (stereografische DWD-Projektion).
* **Boden-Wasserhaushalt & Infiltrations-Guardrails:** Kontinuierliche Bewertung der Oberboden- und Tiefenfeuchte (`soil_moisture_0`, `soil_moisture_7`). Bei starker Wassersättigung (> 80 %) oder hydrophober Bodenverkrustung (< 22 %) senkt das System die Starkregenschwellen automatisch ab, da die Infiltrationskapazität erschöpft ist.

### 3. Edge-Machine-Learning & Explainable AI (XAI)
* **Logistische Regression (Pure Numpy):** Vollständig ohne schwere C-Compiler-Abhängigkeiten auf ARM64/Alpine-Systemen (Raspberry Pi 5) implementiert.
* **5-Jahres-Reanalyse-Training (AUC = 0.86 (8 Features inkl. Windböen & Luftdruck-Abfall)):** Das Modell wurde auf historischen 5-Jahres-Zeitreihen (SQLite-Datenbank) auf kritische Niederschlags- und Abflussereignisse trainiert und erreicht im Validierungstest eine **Area Under the ROC Curve (AUC) von 0.86**.
* **Asynchrone Trainings-Pipeline:** Ein entkoppelter Hintergrund-Wrapper exportiert neue Ereignisdaten, trainiert die Gewichtsmatrix neu und führt automatisierte Gütetests durch, ohne den Home-Assistant-Event-Loop zu blockieren.
* **Explainable AI (XAI) & Guardrail-Justage:** Nach jedem Trainingslauf protokolliert die KI transparent, welche Prädiktoren (z. B. 3h-Niederschlagssumme oder Oberbodenfeuchte) am stärksten gewichtet wurden, und überführt diese in abgesicherte Schwellenwert-Empfehlungen – geschützt durch individuelle Hardware-Sperrschalter (🔒).

---

## 🚀 Installation via HACS (Empfohlen)
1. Öffne **HACS** in Home Assistant → **Integrationen** → Drei Punkte oben rechts → **Benutzerdefinierte Repositories**.
2. Füge `https://github.com/Micabu/ha-unwetter-ki` (Kategorie: **Integration**) hinzu.
3. Lade **„Unwetter- & Flut-KI Wächter“** herunter und starte Home Assistant neu.

## ⚙️ Einrichtung & Steuerung
1. Gehe zu **Einstellungen → Geräte & Dienste → + Integration hinzufügen** und wähle **„Unwetter- & Flut-KI Wächter“**.
2. Konfiguriere Koordinaten, Einzugsgebiets-Radius und optional deinen Telegram-Bot für mehrstufige Eskalationsalarme.
3. Im Dashboard lassen sich **Standard-Schwellenwerte** (manuell) und **KI-Justage-Werte** (modellbasiert) getrennt überwachen und einzeln sperren.
