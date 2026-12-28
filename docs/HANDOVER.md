# 📋 Übergabe-Dossier: Unwetter- & Flut-KI Wächter (Stand v2.9.5)

## 1. Strikte Arbeitsregeln (Unbedingt einhalten!)
* **Code-Limit:** Terminal-Blöcke maximal 15–30 Zeilen lang (längere Blöcke schneidet der Browser ab).
* **Lovelace-YAML-Regel:** Dashboard-YAML-Karten immer **komplett am Stück** ausgeben (niemals zerstückeln).
* **URL-Schutz:** Niemals ausgeschriebene URLs am Stück in Code-Blöcken schreiben (immer zerstückeln, z. B. `"https://"+"github"+".com/Micabu/..."`).
* **Kompakte Ausgaben:** Terminal-Ausgaben auf ~15–20 Zeilen begrenzen (`| head -n 15`).
* **Pfad-Regel:** SSH nutzt `/homeassistant/...`, der HA-Container nutzt `/config/...`. In allen Python-Skripten MUSS `/config/...` stehen.
* **Keine C-Compiler:** `scikit-learn` oder `wradlib` gehen nicht (Alpine musl / Pi 5). Ausschließlich `numpy` und `pandas` nutzen.
* **Keine blinden Patches & Pflicht-Kontrollpunkte:** Vor Änderungen immer per `sed -n` / `grep` prüfen und nach jedem Schreibbefehl einen Kontrollpunkt (`py_compile`, `sed -n`, `wc -l`, `git status -s`) anhängen.
* **HA-Neustart-Pflicht:** Änderungen an `.py`-Dateien in `/config/custom_components/unwetter_ki/` erfordern einen **kompletten Home-Assistant-Neustart** (UI-„Neu laden“ aktualisiert den Python-Code im RAM nicht).
* **Git-Sync-Pflicht bei JEDER Änderung:** Jede Änderung sofort in beide Repos nachziehen!
  * `Micabu/suenzhausen-wetter`: Vor `git fetch` & `git reset --hard origin/main` immer lokale `.py`-Dateien nach `/tmp` sichern (wegen 10-Minuten-`status.json`-Commits).
  * `Micabu/ha-unwetter-ki`: Nach `custom_components/unwetter_ki/` kopieren, pushen und Release-Tag mit `git tag -f -a v2.3.0 -m "..." && git push -f origin v2.3.0` aktualisieren.

## 2. Systemarchitektur, Dateien & Datenbank-Schema
* **Hardware & Venv:** Raspberry Pi 5 (HA OS) · Python-Venv: `/config/suenzhausen_ki/venv/bin/python`.
* **Repo 1 (`Micabu/suenzhausen-wetter` -> `/config/suenzhausen_ki/`):**
  * `index.html`, `sw.js`, `manifest.json`, `status.json`: GitHub-Pages-Web-App (alle 10 Min. aktualisiert).
  * `pipeline_wrapper.py` & `run_training_pipeline.py`: Asynchrone Trainings-Pipeline. Ruft `export_data.py`, `train.py` und `evaluate.py` auf, berechnet aus `model.json` + `unwetter_ki_settings.json` alle 7 Werte für `unwetter_ki_ki_justage.json` (unter Beachtung der 🔒-Sperren) und schreibt XAI-Logs in `unwetter_ki_lern_log.json`.
  * `export_data.py`, `train.py`, `evaluate.py`: Exportiert SQLite-Daten nach `daten.csv`, trainiert Logistische Regression (Pure Numpy, **AUC 0.90, C=0.1**) und speichert Gewichte in `model.json` (Features (7): `rain_1h`, `rain_3h`, `rain_24h`, `soil_moisture_0`, `runoff_index`, `wind_gusts_max`, `pressure_drop_3h`).
* **Repo 2 (`Micabu/ha-unwetter-ki` -> `/config/custom_components/unwetter_ki/` & Git-Klon `/homeassistant/ha-unwetter-ki/`):**
  * `__init__.py`: Haupt-Engine (`_berechne_ki_daten`). Lädt DWD-Radar (HDF5 via `h5py`+`pyproj`), 19-Member-Ensemble (ICON-D2 EPS), ECMWF, GFS, BrightSky-DWD-Warnungen. Nutzt `settings = dict(settings)`, damit manuelle Standard-Werte nie überschrieben werden.
  * `sensor.py`, `number.py`, `switch.py`, `select.py`, `button.py`, `helpers.py`, `database.py`, `config_flow.py`, `manifest.json` (`v2.3.0`).
* **Speicherdateien (`/config/.storage/`):**
  * `unwetter_ki_daten.db`: Tabelle `weather_data` mit exakten Spalten: `['time', 'sector', 'precipitation', 'soil_moisture_0', 'soil_moisture_7', 'icon_rain', 'ecmwf_rain', 'gfs_rain', 'wind_gusts', 'pressure_msl']` (5+ Jahre inkl. `wind_gusts` & `pressure_msl` vollständig befüllt + stündliches Live-Logging via `log_live_observation`)..
  * `unwetter_ki_settings.json` (feste Standard-Werte & `lock_*`-Schalter), `unwetter_ki_ki_justage.json` (7 KI-Empfehlungen), `unwetter_ki_lern_log.json`.

## 3. Aktive Lokale Entitäts-IDs (Standort Sünzhausen)
* **Standard (`number.`):** `kritische_bodensattigung`, `boden_verkrustung_zu_trocken`, `regen_schwelle_hinweis_gelb`, `starkregen_spitze_1h_rot`, `starkregen_schwelle_alarm_rot`, `sturm_hinweis_boen_gelb`, `sturm_alarm_boen_rot` (Präfix jeweils `number.unwetter_ki_sunzhausen_sunzhausen_`).
* **KI-Justage (`sensor.unwetter_ki_sunzhausen_sunzhausen_ki_justage_...`):** `bodensattigung_3`, `boden_verkrustung_3`, `regen_hinweis_3h_3`, `starkregen_1h_3`, `dauerregen_3h_3`, `sturm_hinweis_2` (Achtung: `_2`!), `sturm_alarm_3`.
* **Sperren (`switch.unwetter_ki_sunzhausen_sunzhausen_ki_sperre_...`):** `bodensattigung`, `bodenverkrustung`, `regen_hinweis_3h`, `starkregen_1h`, `dauerregen_3h`, `sturm_hinweis`, `sturm_alarm`.

## 4. Gelöste Bugs (v2.3.0) & Geplante Ausbaustufen (v2.3.0)
* **Erledigt:** Dashboard-Kacheln (kompaktes 3-Spalten-Layout `tile` + `entities` Kippschalter); Standard-Werte von KI-Justage entkoppelt; kein ML-Rot-Fehlalarm bei feuchtem Winterboden ohne Starkregen (`max_r3h >= 8.0 or max_1h >= 5.0`); Glatteis-Rot erst bei DWD-Warnung oder starkem Niederschlag im Gefrierbereich; pauschale DWD-Windböen unter lokaler Sturm-Hinweis-Schwelle ausgefiltert.
* **To-Do für v2.3.0:**
  1. [ERLEDIGT v2.3.0] `dashboard_vorlage.yaml` im HACS-Repo auf das kompakte 3-Spalten-Layout aktualisiert..
  2. [ERLEDIGT v2.3.0] Windböen (`wind_gusts`) & Luftdruck (`pressure_msl`) in `database.py`, `__init__.py`, `export_data.py` & `pipeline_wrapper.py` (8-Feature-Modell: `wind_gusts_max`, `pressure_drop_3h`) integriert..
  3. [ERLEDIGT v2.3.0] `_attr_has_entity_name = True` in `sensor.py`, `number.py`, `switch.py`, `select.py` & `button.py` gesetzt (`dashboard_vorlage.yaml` auf `_ORT_` bereinigt)..
  4. [ERLEDIGT v2.3.0] Interaktive Telegram-Feedback-Buttons (`✅ Treffer` / `❌ Fehlalarm`) in `helpers.py` & 30s-Listener (`poll_telegram_feedback`) in `__init__.py` mit Auto-Retraining eingebaut..

  5. [ERLEDIGT v2.3.0] KI-Booster (`rain_24h` + Regularisierung `C=0.1` -> **AUC 0.90**, 9/11 Treffer) & Dashboard-Umstellung auf frei skalierbares `type: sections` (3 Spalten).
* **Ideen für v2.3.0:** Weitere historische Unwetterereignisse aus Freising/Sünzhausen über Telegram-Feedback oder Archiv nachpflegen (erhöht statistische Sicherheit bei >20 Events).

## 5. Geplante Ausbaustufen für v2.3.0 (Roadmap)
* **Telegram Wecker-Durchbruch & @Erwähnung:** Bei ROT-Alarm `@Benutzernamen` in der Telegram-Nachricht erwähnen (umgeht Gruppen-Stummschaltung) + optional kritischer Push über HA Companion App (`critical: 1` / `alarm_stream`, durchbricht „Nicht stören“).
* **Weitere historische Ereignisse:** 10–15 zusätzliche Unwetter-/Hochwassertage (Raum Freising/Sünzhausen 2021–2026) in `gelernte_ereignisse.json` ergänzen.
* **Pegelonline / HND Bayern:** Echte Pegelstände & Abfluss-Trends (Amper / Moosach / Isar) alle 15 Min. als Hydrologie-Bestätigung einbinden.
* **Lokale Wetterstation (Ground Truth):** Optionalen HA-Regensensor direkt als Echtzeit-Trigger koppeln.
* **24/7 Ausfallsicherheit:** Externer Heartbeat-Monitor (Dead-Man’s-Switch) + automatischer BrightSky-API-Fallback bei Open-Meteo-Ausfall.

## 5. Detaillierter Bauplan & Arbeitsauftrag für v2.3.0 (Nächste Session)
* **Aktueller Stand:** v2.3.0 ist live auf `main` (Tag `v2.3.0`), ML-Modell erreicht **AUC = 0.90** (7 Features: `rain_1h`, `rain_3h`, `rain_24h`, `soil_moisture_0`, `runoff_index`, `wind_gusts_max`, `pressure_drop_3h`, Regularisierung `C=0.1`). Dashboard läuft im 3-Spalten-`sections`-Layout inkl. Verlaufs-Diagramm.
* **Wichtige Einschränkung:** KEINE Anbindung eines lokalen HA-Regensensors (wurde explizit abgewählt). KEIN kostenpflichtiges Pushover.
* **Arbeitspaket A – Web-App (`Micabu/suenzhausen-wetter` -> `index.html` & `__init__.py` -> `status.json`):**
  1. **Waldbrandgefahr im Gefahrenindex:** Die bestehende 5-stufige Waldbrandgefahr (`wb_l`) aus `__init__.py` mit in `status.json` übergeben und als 6. Kachel (`🔥 Waldbrandgefahr`) mit farbigem Balken im Gefahrenindex von `index.html` anzeigen.
  2. **Rollende 7-Tage-Vorhersage im Meteoblue-Stil (5 Karten gleichzeitig sichtbar):**
     * Open-Meteo in `__init__.py` auf `forecast_days: 7` erweitern und `sunshine_duration` mit abfragen.
     * In `status.json` unter `forecast_7d` 7 rollende Tage (ab heute) inklusive Tagessummen (**Min/Max-Temp**, **Windgeschwindigkeit & -richtung**, **Böen**, **Niederschlag**, **erwartete Sonnenstunden**, **Luftdruck hPa**, **Bodenfeuchte %**, **KI-Treffsicherheit** als 4-Balken-Indikator aus Modell-Streuung + KI-MOS-Abgleich) sowie die zugehörigen **stündlichen Verläufe** (`hourly`: `time`, `temp`, `dew`, `humidity`, `precip`, `precip_prob`, `wind`, `gusts`, `wind_dir`, `pressure`) übergeben.
     * In `index.html` oben eine rollende Leiste mit **5 sichtbaren Tages-Karten** (plus `<` / `>` Blättern über alle 7 Tage), Hover-Tooltips auf allen Symbolen/Balken, und darunter den interaktiven **Tagesverlauf (umschaltbar 1h / 3h)**, der beim Klick auf eine Tages-Karte sofort auf den gewählten Tag umschaltet.
  3. **KI-MOS-Abgleich (Bias-Korrektur):** In `export_data.py` / `pipeline_wrapper.py` laufend Vorhersagen (`icon_rain`, `ecmwf_rain`, `gfs_rain`) gegen echte Messungen (`precipitation`) aus `unwetter_ki_daten.db` vergleichen und Modell-Trefferquoten/Korrekturfaktoren in `status.json` bereitstellen.
* **Arbeitspaket B – Alarmierung (Kostenlos & zuverlässig):**
  * Bei **ROT-Alarm** in `helpers.py` konfigurierbare **Telegram-`@Benutzernamen`** mit in die Alarmmeldung schreiben (umgeht Gruppen-Stummschaltung als persönliche Erwähnung).
  * Zusätzlich optionaler kritischer Push über die kostenlose **Home Assistant Companion App** (`notify.mobile_app_...` mit `data: {"push": {"sound": {"name": "default", "critical": 1, "volume": 1.0}}}` für iOS bzw. `{"ttl": 0, "priority": "high", "channel": "alarm_stream"}` für Android), um „Nicht stören“ zu durchbrechen.
* **Arbeitspaket C – Hydrologie, Region & 24/7-Ausfallsicherheit:**
  * **Pegelonline / HND Bayern:** Pegelstände (Amper / Moosach / Isar) **ausschließlich** als Vorbelastungs-/Rückstau-Indikator vor dem Regen oder als Oberlauf-Welle einbinden (niemals als verzögerter Starkregen-Trigger!).
  * **Regionale Warnungs-Dichte:** Vermehrte DWD-Warnungen in den Nachbarlandkreisen (BrightSky-Umkreisabfrage) als zusätzlichen Vorlauf-Indikator bewerten.
  * **Weitere Trainingsereignisse:** 10–15 weitere historische Unwetter-/Hochwassertage im Raum Freising/Sünzhausen (2021–2026) in `gelernte_ereignisse.json` ergänzen.
  * **24/7 Ausfallsicherheit:** Optionaler externer Heartbeat-Ping (z. B. Healthchecks.io) + automatischer BrightSky-API-Fallback in `__init__.py`, falls Open-Meteo nicht erreichbar ist.

## 6. Stand Ende v2.3.0 & Nächste Schritte (v2.3.1 / v2.4.0)
* **Erledigt in v2.3.0:** Meteoblue-7-Tage-Vorhersage (5 Karten + 1h/3h-Chart), Waldbrand-Kachel, KI-MOS-Abgleich (`unwetter_ki_mos.json`), Telegram-@Erwähnung & HA-App-Wecker (`helpers.py`), HND-Bayern-Pegel (`Moosach`, `Glonn`, `Amper`, `Isar`) & Nachbarlandkreise in `__init__.py` (`pegel_region`, `nachbar_warnungen`), BrightSky-Fallback & Heartbeat-URL.
* **Schritt 1 (Nächster Chat):** Animierte Flusspegel-Kacheln (Min / animierte Live-Wasserwelle / Max) für Moosach, Glonn, Amper & Isar + Nachbarlandkreis-Warnungen in `index.html` (`Micabu/suenzhausen-wetter`) einbauen.
* **Schritt 2 (v2.4.0 Multi-Hazard-KI):** Trennung des ML-Modells in spezialisierte Teil-Modelle (`Flut/Starkregen`, `Sturm/Orkan`, `Hagel/Konvektion`) mit eigenen Ereignislisten (inkl. historischer Hagel-Events Freising/Oberbayern in hagel_ereignisse.json für mehr Statistik ohne Feature-Verwässerung) und 3–4 physikalisch passenden Features pro Modell (vermeidet Feature Interference).

* **Erledigt in v2.4.0:** Animierte Flusspegel-Kacheln (Moosach, Glonn, Amper, Isar) & Nachbarlandkreis-Warnungen in index.html + Multi-Hazard-KI (3 getrennte Spezial-Modelle: Flut AUC 0.82, Sturm AUC 0.83, Hagel AUC 0.86 inkl. hagel_ereignisse.json).

## 7. Stand Ende v2.4.0 & Nächste Schritte (v2.5.0)
* **Erledigt in v2.4.0:** Animierte Flusspegel-Kacheln (Moosach, Glonn, Amper, Isar inkl. Min/Max-Meldestufen) & Nachbarlandkreis-Warnungen in `index.html`; Multi-Hazard-KI mit 3 getrennten Spezial-Modellen (`Flut AUC 0.82`, `Sturm AUC 0.83`, `Hagel AUC 0.86` inkl. `hagel_ereignisse.json` & `sturm_ereignisse.json`); saisonaler Spätfrost-Check (Apr–Okt); Async-Safe `sensor.py`; ausführliche wissenschaftliche Dokumentation (inkl. ausgeschriebener Abkürzungen) auf Webseite & in beiden GitHub-READMEs.
* **Schritt 1 (v2.5.0 – Interaktiver 2-stufiges 360°-Radar (5-km-Nahring & 14-km-Fernring) in `index.html`):** Visuelle Einzugsgebiets-Karte für Sünzhausen (Mitte) sowie die vorgelagerten Zulauf-Sektoren *West (Viehhausen)* und *Süd (Gremertshausen)* mit Live-Niederschlagsintensität (`mm/h`), Regenrisiko und Zugbahn-Anzeige (Hinweis: Flusspegel bleiben rein informativ, kein Oberlauf-Flut-Booster).
* **Schritt 2 (v2.5.0 – Intelligentes Telegram-Feedback `✅ Treffer`):** Automatische Zuordnung bestätigter Warnungen anhand von `alarm_typ` (`FLUT`, `STURM`, `HAGEL`) in die jeweilige Spezial-Ereignisliste (`gelernte_ereignisse.json`, `sturm_ereignisse.json` oder `hagel_ereignisse.json`) samt anschließendem Neutraining.

## v2.5.0 (16.12.2026) – Gesamtprüfung
* Modell- und Ensemble-Abruf zeitlich korrekt ausgerichtet (vorher 2 Tage versetzt: Modellabgleich, 7-Tage-Prognose, MOS-Log und ML-Merkmale nutzten falsche Stunden).
* Ensemble (ICON-D2-EPS) über die Ensemble-API (vorher immer 0 %), nur Heimatpunkt.
* Spalten nur noch exakt (Regenwahrscheinlichkeit füllte sonst Regenlücken).
* Meldungsarchiv nur einmal pro Lauf (kein GRÜN/GELB-Flattern mehr).
* Echte DWD-Station Weihenstephan über Bright Sky (`status.station`), alle Messkanäle je Punkt + Koordinaten in `trichter_vergleich`/`koordinaten`.
* Nachttraining 03:00 jetzt wirklich eingeplant, Doppelstart-Sperre 30 min.
* Stufe ORANGE (Michael 16.12.): Waldbrand Stufe 4–5, Hitze ≥ 35 °C (vorher ROT ab 34 °C), UV ≥ 8 nur Kachel. Eine leise Telegram-Nachricht beim Eintritt, keine Serie/kein Wecker. Waldbrand/Hitze nie ROT. Spätfrost ≤ −2 °C jetzt GELB (vorher wirkungslos).
* Nachttraining 03:00 nur bei Schalter „KI-Auto-Lernmodus“ an. Alte YAML-Automation „Nächtliches Auto-Training“ (falsche Entity) löschen.
* Open-Meteo: zweiter Versuch nach 3 s bei 503/Timeout. MIT-Lizenz in beiden Repos.

## v2.6.0 (16.12.2026) – Kontrolllicht
* `status.plausi` + Sensor „Plausibilitäts-Check (Kontrolllicht)“: GRÜN/GELB/ROT. Prüft Punkte (9/5), Radar, Stationsalter, Temperatur Modell vs. Station (GELB ≥ 5 °C, ROT ≥ 8 °C), Druck (≥ 5 hPa), Regen gemessen aber Modell/Radar trocken, Böen. Ändert die Ampel nicht.

## v2.7.0 (16.12.2026) – Gefahren-Sensoren & Aufrufzähler
* Neue Sensoren aus `gefahren_check`: Glätte-Gefahr, UV-Belastung, Waldbrand-Gefahr, Hitze, Spätfrost (Zustand GRUEN/GELB/ORANGE/ROT, Attribut `text`).
* Sensor „Webseiten-Aufrufe“ (abacus-Zähler, nur lesen, `total_increasing`), auch als `status.besucher`.
* Dashboard v3.1 (Glas-Design, Mushroom/card-mod/mini-graph/weather-radar): `dashboard_v3.yaml`.
* v2.7.1: Gefahren-Sensoren liefern Zahl 0–3 (Grün/Gelb/Orange/Rot, für Diagramme/Statistik), Klartext in Attributen `stufe`/`text`. Neuer Select „Diagramm-Zeitraum“ (Stunde/Tag/Woche/Monat/Jahr, löst keinen KI-Lauf aus). Dashboard v3.2: Lage als Seitenleisten-Ansicht, rechts 5 Gefahren-Liniendiagramme mit Zeitraum-Wahl.
* v2.7.2: Sensoren „Temperatur (Messung)“ (DWD-Station Weihenstephan, Fallback Modell) und „UV-Index (heute max.)“ (Open-Meteo-Vorhersage, keine Messstation). Dashboard v3.3: Hitze/UV zeigen Messwerte als Kurve.
* v2.7.3 (17.12.2026): DWD-Schneefall/Glätte nur noch GELB, ROT nur bei Glatteis/Eisregen (DWD) oder Regen bei -1,5 bis 0,5 °C (Michael-Entscheidung). Glätte-Text nennt jetzt den erwarteten Tiefstwert statt der aktuellen Temperatur.

## v2.8.0 (18.12.2026) – Wächter-KI
* Neues Modul `waechter.py` (nur numpy/pandas/sqlite3). Daten in `/config/unwetter_ki_daten/`: `pruef_archiv.db` (Tabellen `prognose` 48 h je Stunde, `messung` DWD-Station, `entscheidung` je Lauf, 400 Tage), `berichte/bericht-JJJJ-MM-TT.json/.md`, `pruefbericht.json`, `modellgewichte.json`.
* Radar: DWD RV über Bright Sky `/radar` (5 min, Vorschau 2 h) an den 5 Nah-Punkten, Rückfall auf RW-HDF5. Liegt schon eine Zelle ≥ 5 mm/h vor, zählt die Vorschau der nächsten Stunde wie eine Messung (ROT ab Starkregen-Schwelle); Vorschau ≥ 60 % der Schwelle → GELB „Radar-Vorschau“.
* Modellgewichte: täglich 06:05 Treffsicherheit (CSI, Regen ≥ 0,5 mm/h, Vorlauf 1–6 h, 30 Tage) gegen Station Weihenstephan; Mischung aus eingestellten Gewichten und Messung, Anteil Messung 0 % unter 5 Regenstunden, max. 80 %. Schalter „Wächter-KI: Wettermodelle nach Treffsicherheit gewichten“ (an).
* Obergrenzen (`GRENZEN`): Regen 0–150 mm/h, Temp −40…45 °C, Druck 900–1080 hPa, Böen ≤ 250 km/h; Ausreißer werden aussortiert und im Kontrolllicht (GELB „Ausreißer“) gemeldet.
* Wächter-KI je Lauf: Vertrauen in die Ampel (0–100 %), Quellen-Zeugnis, ähnliche Lagen (kNN, 20 Nachbarn je ≥ 48 h auseinander, 5 Jahre `weather_data`, Etiketten aus `gelernte_ereignisse.json`). Darf nur GRÜN → GELB hochstufen, nur mit Schalter „Wächter-KI: darf Ampel auf GELB hochstufen“ (aus) und nur bei ≥ 40 % gefährlichen Vergleichslagen + ≥ 10 mm/24 h. Senkt nie.
* Täglich 06:05 Prüfbericht für gestern (Note 0–100, Ampel-Phasen gegen Messung, Vorhersage je Modell/Vorlauf, Ausreißer, Kontrolllicht), Kurzfassung nur an Michael: HA-Benachrichtigung + HA-App (ha_notify_service), nie Telegram-Gruppe (Schalter „Tagesbericht als Nachricht an mich“). Claude prüft parallel und vergleicht über `status.pruefbericht_kurz`.
* Nur in HA (nicht hochgeladen, Schlüssel `_ha`): Sensoren Prüfnote, Vertrauen, Treffsicherheit je Modell, Radar-Vorschau, „Wächter-Archiv: Bericht“ + Select „Wächter-Archiv: Tag“ (Markdown im Attribut `bericht`).
* Tests: `tests/test_waechter.py` (14) + `tests/test_review_fixes.py` (25), nur Sandbox.

## v2.8.1 (18.12.2026) – Anzeige Gewichtung
* `status.ki_mos.modell_gewichte` = tatsächlich genutzte Gewichte (vorher alte Schätzung 34/33/33 aus `export_data.py`, die die KI nie benutzt hat). Neu: `gewichte_quelle` (`vorgabe`/`station`), `gewichte_messanteil_pct`, `gewichte_regenstunden`. Lern-Archiv-Eintrag hat `wq` (Herkunft); Webseite wertet Gewichte nur bei Einträgen mit `wq` aus.

## v2.9.0 (19.12.2026) – Lernen in allen Sparten
* Nachttraining 03:00 (`pipeline_wrapper.py` in suenzhausen-wetter) lernt jetzt **Flut, Sturm und Hagel** (vorher nur Flut; Sturm/Hagel waren seit v2.4.0 eingefroren). Neues Modell wird nur übernommen bei AUC ≥ 0,60 und ≥ 5 Beispielen, sonst bleibt das alte. Sturmtage zusätzlich automatisch aus gemessenen Böen ≥ 75 km/h der DWD-Station 05404 (`station_boeen.py`, Bright Sky, Cache `station_boeen.json`). Sturm-Schwellen (`sturm_hinweis_ki`/`sturm_alarm_ki`) richten sich nach dem Sturm-Modell statt fälschlich nach dem Flut-Modell.
* Neues Modul `sparten.py` (Tabellen `pegel`, `sparte` in `pruef_archiv.db`, Tagesjob 06:05 nach dem Wächter-Bericht, Ergebnis `sparten_lernen.json`):
  * Pegel: Stände archivieren, Anstieg je 10 mm Regen lernen; Anstieg ≥ 40 cm/24 h an Moosach/Glonn -> Vorschlag Flut-Tag (`flut_vorschlaege.json`), Michael bestätigt per Knopf „Pegel-Vorschlag: war ein Flut-Tag“ / „kein Flut-Tag“. Pegel lösen weiter keinen Alarm aus.
  * Temperatur/Böen-Korrektur (Median Messung − Vorhersage, Vorlauf ≤ 6 h, 30 Tage, ±3 °C, Böen-Faktor 1,0–1,3) – nur in Richtung vorsichtiger: Glätte/Frost kälter, Hitze wärmer, Böen nur nach oben.
  * Glätte: eigene Stufe vs. DWD-Glättewarnung (Abgleich im Bericht).
  * Waldbrand: eigene Stufe vs. DWD-Waldbrandindex (`_get_dwd_waldbrand`, DWD Open Data, Station 5404, Datei je Station, CSV `StationsID;Termin;wbi_0..wbi_6`, nur März–Oktober), Ausgleich ±1 Stufe ab 7 Vergleichstagen; DWD-Stufe ist Untergrenze, ohne DWD-Wert nie abschwächen.
* Sensoren „Wächter-KI: Gelerntes (alle Sparten)“, „Pegel-Vorschläge für Flut-Tage“; `status.sparten_lernen` für die Webseite.
* Tests: `tests/test_sparten.py` (7), gesamt 46, nur Sandbox.

## v3.0.0 (Test-Kopie ab 26.12.2026, Aufspielen auf den echten Wächter geplant am 01.01.2027)
* Enthält v2.9.7 (Alarm-Sicherheit) und das Paket Modell-Status/Messpunkte/Handlungssätze (unten).
* Waldbrand-Ring: Stufe 1 = 0 %, Stufe 5 = 100 %. Regenfaktor der Tagesmengen: Stationswert, ohne genug Messungen 1,0 (alte Schätzung 1,5 entfällt). Treffsicherheits-Sensoren erst ab 5 Regenstunden. KI-Daten werden nie mehr gelöscht.
* Moorboden (erster Fund der Test-Kopie, 26.12.): Der neue Punkt Eichenried liegt im Erdinger Moos (0,66 m³/m³) und meldete dauerhaft 100 % und KI-Risiko 99 %. Punkte über 0,55 gelten dauerhaft als Moor (`moor` im Boden-Cache, `moorboden` in status.json) und übernehmen die Bodenfeuchte des Heimatpunkts. Ihr Regen und Wind zählen weiter.
* Alarmregeln (Michael 26.12.): DWD „STURMBÖEN“ und DWD-Gewitter bei vollem Boden nur noch GELB. ROT bleiben schwere Sturmböen/Orkan, Starkregen/Dauerregen bei vollem Boden, schwere Gewitter/Hagel und alle eigenen Grenzwerte. Stündliche Wiederholung derselben Gefahr ohne Ton („DAUERT AN“); neue Gefahr, +5 mm Regen oder ein nachgeholter Alarm klingeln weiter.
* Fernring (15 km) löst allein höchstens GELB aus (`fern_alarm`), ROT nur durch Ort und Nahring (5 km), Radar und DWD. Rückblick E3 (alte Messpunkte): 16,5 auf 10,5 ROT-Tage/Jahr ohne Ereignis, weiter 4 von 6 Fluten.
* Jeder ROT-Alarm trägt den Satz, dass Fehlwarnungen möglich sind und amtliche Warnungen gelten (`helpers.HINWEIS`, Michael 26.12.).
* Weckruf (Michael 26.12.): `helpers.sende_weckruf` klingelt auch bei stummem Handy, Bark fürs iPhone (30 s Dauerton) und ntfy für Android. Felder `bark_keys`, `ntfy_topic` in der Integration. Testmodus erreicht nur den ersten Bark-Schlüssel. ntfy-Kanäle auf dem öffentlichen Server kann jeder beschreiben, der den Namen kennt: für größere Gruppen eigener Server nötig.
* Selbst-Anmeldung (Michael 26.12.): `anmeldung.py` nimmt private Nachrichten an den Bot an (`/start i_<Bark-Schlüssel>`, `/start a_<ntfy-Kanal>`, `Test`, `Stopp`), schickt einen Probealarm und speichert nur Telegram-Kennung, Vorname, Handy-Art, Schlüssel, Datum, Zustellung und diese Antworten in `unwetter_ki_daten/anmeldungen.json` (nie hochladen). Verwaltung nur in Home Assistant: Gerät „Alarm-Teilnehmer“ (`teilnehmer.py`, Dashboard `dashboard/alarm-teilnehmer.yaml`), je Handy Name, Dauer, Probealarm, die freiwilligen Antworten nach dem Probealarm (gehört, wie oft, stumm, Handy-Modell; Knöpfe im Bot, `frage_nach`/`verarbeite_antwort`; danach fragt der Bot 60 s lang per Long-Polling ab, damit die nächste Frage sofort kommt) und Zustellung des letzten Alarms; Schlüssel und Telegram-Kennung stehen nie in Zuständen. `anmeldungen_verlauf.json` enthält nur Nummern, keine Namen. Jedes Android-Handy hat einen eigenen zufälligen Kanal. iOS bricht den Bark-Dauerton ab, sobald eine andere Nachricht mit Ton kommt: darum hat nur die erste Telegram-Nachricht eines Alarms einen Ton, Bark kommt zuletzt und klingelt nach 45 s ein zweites Mal (gleiche `id`). Grenzen: 200 iPhones, 50 Android (ntfy.sh). Seite: `anmelden/` in suenzhausen-wetter, liest den Botnamen aus `status.anmeldung`. Test ohne den laufenden Wächter: `kopie/anmeldung_test.py` mit eigenem Test-Bot. Vorab-Test in Home Assistant: `kopie/ha_test_bauen.py` baut die eigene Integration `waechter_test` (eigener Bot, eigene Daten in `waechter_kopie/daten_ha`); vor dem Aufspielen von v3.0.0 löschen, dann behalten die Entitäten ihre Namen. Tests: `tests/test_anmeldung.py` (27).
* Rückmeldungen (Michael 28.12.): `rueckmeldung.py` sammelt Treffer/Fehlalarm als Stimmen je Alarm (eine pro Person, nur aus der eigenen Gruppe) in `rueckmeldungen.json`. Sie ändern das Lernen nicht mehr sofort. Eine fehlerhafte Bot-Nachricht blockiert den Abruf nicht mehr. Januar: Abgleich mit den Messwerten der Stationen.
* Selbstkontrolle (Michael 27.12., Anlass: ROT „Schwere Böen bis 29 km/h (Schwelle 82)“ allein wegen DWD-Sturmböen): `waechter.pruefe_entscheidung` rechnet jede Ampel unabhängig aus den Punktwerten nach. Meldet ROT ohne eigenen Grund, fehlendes ROT, GRÜN/GELB ohne passenden Grund, amtliches Unwetter ohne ROT, ungültige Zahlen, verdrehte Schwellen, 4 Wechsel in 3 h, ROT über 11 h. Ergebnis im Kontrolllicht (`selbstkontrolle` in status.json) und als Nachricht nur an `ha_notify_service` (je Befund alle 6 h). Ändert Ampel und Alarm nie. Rückblick 19. bis 27.12.: 1.145 Entscheidungen, Befund nur bei den 7 ROT vom 27.12.
* DWD-Abruf: Fehlschlag galt als „keine Warnung“ und hätte entwarnt. Jetzt letzter Stand bis zum Ende der Warnung, höchstens 6 h (`_dwd_warnungen`), Hinweis im Kontrolllicht. Übungen, Aufhebungen und abgelaufene Warnungen fallen weg. ROT erst ab 3 h vor Beginn, Vorabinformationen nur GELB.
* DWD-Unwetterwarnung vor Stark-/Dauerregen oder Tauwetter bei aufnahmefähigem Boden (Michael 27.12.): GELB und eine leise Telegram-Nachricht „VORWARNUNG“, dieselbe Lage nur einmal. Bei vollem Boden weiter ROT.
* Messung schlägt Vorhersage: Böen und Stundenregen der DWD-Station (bis 10 km, höchstens 45 min alt) zählen wie ein naher Punkt.
* Glatteis: überwiegend Schnee (Open-Meteo `snowfall`, ohne Wettercode für gefrierenden Regen) nur GELB. Glatteis-Text überdeckt eine gleichzeitige Flutwarnung nicht mehr. DWD-Glatteis bleibt auch ohne Wetterdaten ROT.
* Radar-Ausfall während Flut/Hagel-ROT: Entwarnung frühestens nach 2 h.
* Straßenwetter (Michael 28.12.): `strasse.py` liest die DWD-Straßenstationen bis 15 km (Open Data, zwei BUFR-Dateien, alle 15 min, eigener Leser ohne Zusatzpakete, gegen ecCodes geprüft: 535 Stationen gleich). Vorerst nur Anzeige (`strassen` in status.json) und Archiv (neue Tabelle `strasse`), kein Einfluss auf Ampel, Alarm und Lernen. `abgleich()` prüft ROT-Phasen gegen die Messungen, sichtbar in `kopie_lauf.py --stand`. `hinweis` hält fest, wann die Stationen gewarnt hätten: Grundlage für die Entscheidung im Januar. Live-Werte in Home Assistant, unabhängig vom Wächter: `kopie/strassenwetter/` (Paket `strassenwetter.yaml`, `strasse.py` nach `/config/strassenwetter/`, `karte.js` + Leaflet 1.9.4 nach `/config/www/strassenwetter/` als Dashboard-Ressource: Zustandspunkte und Landkarte, Kacheln von basemap.de, ohne Schlüssel; CARTO verlangt inzwischen einen).
* `kopie/`: Startprogramm für den Parallelbetrieb auf dem Pi (`/config/waechter_kopie`), sendet nichts, liest den laufenden Wächter nur. Vergleich in `protokoll/vergleich.csv`, `--stand` und `--probe`. Ende: Paketdatei löschen, YAML neu laden.
* Webseiten-Prüfung vom Pi aus (Michael 27.12.): `helpers.pruefe_webseite` liest nach jedem Lauf die öffentliche status.json. Älter als 45 min oder nicht ladbar, und das seit 20 min: Nachricht nur an `ha_notify_service` mit Grund (`github_upload` gibt ihn jetzt zurück), alle 6 h, danach „wieder aktuell“. Sind GitHub und Webseite beide unerreichbar, fehlt das eigene Internet, das meldet healthchecks.io. In der Test-Kopie ohne Wirkung (kein Upload).
* Böen-Lernen (Michael 27.12.): Open-Meteo nennt den Höchstwert der Stunde, verglichen wurde bisher die 10-Minuten-Böe. Neue Tabelle `boeen_std` mit `wind_gust_speed_60`, alte Werte zählen nicht mehr. Tabelle `messung` ist unverändert, damit der Rückweg auf v2.9.6 geht.
* Tests: `test_v300.py` (23), `test_kopie.py` (3), `test_selbstkontrolle.py` (25), `test_webseite.py` (10), `test_rueckmeldung.py` (6), `test_strasse.py` (8), gesamt 199.

## v2.9.7 (vorbereitet 26.12.2026, NICHT eingespielt) – Alarm-Sicherheit
* Entwarnung: erst nach 3 ruhigen Läufen (20 min) und nur, wenn mindestens 5 Punkte vollständige Daten haben. Vorher löste ein Datenausfall während ROT eine ENTWARNUNG aus. Im Testmodus weiter sofort.
* Eskalation Sturm -> Flut sofort, deutlich mehr Regen (+5 mm/3h) nach 25 min; war durch die 60-Minuten-Sperre wirkungslos. Stündliche Wiederholung bleibt.
* Telegram: zweiter Versuch, nicht zugestellter Alarm wird im nächsten Lauf nachgeholt; Token erscheint nicht mehr im Fehlerprotokoll.
* Ersatzbetrieb (Bright Sky): Feld heißt `wind_gust_speed`, Zeiten mit `tz=Europe/Berlin` (vorher UTC), Bodenfeuchte aus `unwetter_ki_boden_cache.json` (max. 72 h). Kontrolllicht GELB „Ersatzbetrieb“.
* Fehlt nur der Heimatpunkt: Temperatur der Nachbarpunkte statt 0 °C (vorher Glatteis-Alarm im Sommer möglich).
* DWD: „UNWETTERWARNUNG“ allein zählt nicht mehr als Sturzflut (Schnee nur GELB, Orkan = STURM). Texte nennen die DWD-Warnung.
* `trocken_tage`: 14 statt 2 Tage Rückblick am Heimatpunkt, sonst griff die Verkrustungs-Regel (ab 5 Tagen) nie.
* Tests: `tests/test_v297.py` (15), gesamt 86.

## v2.9.6 (26.12.2026, Einspielen ab 02.01.2027) – DWD-Glättewarnungen kamen nie an
* Systemcheck 26.12.: Der Filter der DWD-Warnliste entfernt „GLÄTTE“, die Glätte-Prüfung las aber genau diese Liste. Folge: gelbe DWD-Glättewarnungen ohne Wirkung, Lern-Abgleich immer „0 DWD, n nur KI“ (18.–23.12. warnte der DWD an allen 5 Nachbarpunkten).
* Fix: Glättewarnungen vor dem Filter merken (`dwd_glaette`) -> Glätte-Kachel und Ampel GELB mit Text „Amtliche DWD-Warnung vor Glätte“, nie ROT (ROT weiter nur Glatteis/Eisregen), keine Telegram-Nachricht. FROST, NEBEL und leichter Schneefall bleiben ausgefiltert.
* Lern-Abgleich: eigene Stufe ohne DWD (`glatt_eigen`) gegen DWD; Abruf fehlgeschlagen -> kein Eintrag. Neuer Archivname `glaette`, die falschen Alt-Einträge `glatteis` bleiben liegen und zählen nicht mehr.
* Tagesbericht: GELB wegen DWD-Glättewarnung gilt als „amtliche Warnung übernommen“, nicht als fraglich.

## v2.9.5 (25.12.2026) – Radar sah nie Regen (Bright-Sky-Position)
* Tägliche Prüfung 24.12.: DWD-Station bis 1,6 mm/h Dauerregen, Radar an allen Punkten den ganzen Tag 0,0 (auch nie > 0 seit v2.8.0).
* Ursache: `latlon_position` von Bright Sky /radar ist relativ zur bbox (z. B. bbox [901,675,907,681], x=2,55, y=3,27). `waechter.radar_brightsky` zog die bbox nochmals ab -> negativer Index -> leeres 3x3-Fenster -> 0,0. Der Test nutzte dasselbe falsche Format und war deshalb grün.
* Fix: Position relativ zur bbox nehmen (Absolutwerte weiter verstanden), Position außerhalb -> Warnung + Punkt übersprungen. Tests auf echtes Format umgestellt, +2 Tests (64 grün).
* Wirkung: Radar-Regel (lokale Zellen, 01.09.24-Fall), Radar-Vorschau 60 min und Kontrolllicht arbeiten wieder mit echten Werten.
## v2.9.4 (vorbereitet 21.12.2026, Einspielen erst nach dem Änderungsstopp) – Modell-Status für die Webseite
## v2.9.4 (vorbereitet 21.12.2026, Einspielen erst nach dem Änderungsstopp) – Modell-Status, Messpunkte, Handlungssätze
## v2.9.5 (vorbereitet 21.12.2026, Einspielen erst nach dem Änderungsstopp) – Modell-Status, Messpunkte, Handlungssätze
* `status.modell_status`: je Wettermodell `ok` | `ausfall` | `unplausibel` für die nächsten 3 Stunden, geprüft vor dem Auffüllen von Lücken (`_modell_status`). Bisher wurden fehlende Modelle still durch die Hauptvorhersage ersetzt und sahen „einig“ aus.
  `station_status.models` ist jetzt nur noch wahr, wenn mindestens ein Modell liefert.
* Messpunkte: `_messpunkte` berechnet Nahring (5 km) und Fernring (15 km) aus den eingestellten Koordinaten. Vorher lagen sie um einen Punkt 4,5 km nordöstlich des Dorfs. Neue Namen (z. B. „Sektor Süd (Neufahrn)“). **Wirkt auf die Ampel**, weil alle Punkte in die Höchstwerte eingehen. Das Training nutzt eigene Punkte (database.py) und ändert sich nicht.
* `status.gefahren_rot`: Liste der akuten Gefahren (FLUT, HAGEL, STURM, GLATTEIS) für den Handlungssatz der Webseite.
* Tests: `tests/test_v295.py`.

## v2.9.4 (22.12.2026) – Kontrolllicht-Fehlalarm durch negative Modellwerte (Testplan M12)
* ECMWF liefert bei Trockenheit Rundungswerte knapp unter 0 (-0,03 mm). Die M3-Prüfung (v2.9.2) zählte sie als „unmöglich“ -> Kontrolllicht dauerhaft GELB, Wächter-KI -10 Punkte je Lauf (Tagesnote 75).
* Jetzt: Werte bis 0,5 unter der Untergrenze still auf die Untergrenze; nur echte Ausreißer werden gemeldet, mit Vorzeichen. Ampel war nie betroffen. Tests: 62.

## v2.9.3 (20.12.2026) – HA-App-Alarm repariert (Testplan T13/M11)
* Der Alarm in der HA-App (kritischer Push, durchbricht „Nicht stören“) wurde über http://supervisor/core/api geschickt; HA lehnte das ab, ohne Fehlermeldung. Er kam nie an.
* Jetzt direkter HA-Dienst-Aufruf (helpers.setze_hass in async_setup_entry, run_coroutine_threadsafe aus dem Hintergrund-Thread); Fehler kommen ins Log.
* Voraussetzung: Feld „HA-Benachrichtigungsdienst“ = z. B. notify.mobile_app_michaels_iphone_2. Tests: 60.

## v2.9.2 (19.12.2026) – Mängel aus dem Testplan (M1–M5, M7)
* M1: Open-Meteo langsam/weg -> nach 2 Fehlschlägen keine weiteren Abrufe in diesem Lauf (Lauf bei Totalausfall ~2,5 statt ~12 Min.).
* M2: Alle Wetterdienste weg -> GELB „KEINE WETTERDATEN“ mit klarer Begründung statt erfundener Glätte-/Frosttexte.
* M3: Obergrenzen (waechter.GRENZEN) jetzt auch auf Modell-/Böenwerte; unmögliche Werte -> 0 + Eintrag in `ausreisser`, kein ROT.
* M7: Text „gesättigter Boden“ nur bei wirklich vollem Boden; GELB-Text nennt erwarteten 24-h-Regen und hohes KI-Risiko.
* Web (suenzhausen-wetter): M4 leere/kaputte status.json zeigt „Daten veraltet / unbekannt“ statt „Stufe Grün“; M5/M6 train.py überspringt Zeilen mit Lücken/NaN/unmöglichen Werten, pipeline_wrapper trainiert Sturm/Hagel weiter, wenn Flut scheitert.
* Tests: tests/test_v292.py (5), gesamt 58.

## v2.9.1 (19.12.2026) – Testmodus (Testplan T14/E15)
* Neues Feld „Telegram Test-Chat-ID“ (Integration → Konfigurieren). Knöpfe „Telegram Test-Alarm senden“ und „Manuellen Unwetter-Alarm auslösen (Test)“ senden mit eingetragenem Test-Chat nur dorthin, sonst wie bisher.
* Schalter „Testmodus“: alle Nachrichten nur an den Test-Chat (Vorsatz „TEST – keine echte Warnung“, ohne Test-Chat wird nichts gesendet), HA-App-Titel „TEST:“, eigener Alarm-Zustand (`unwetter_ki_alarm_test.json`, keine Entwarnung an die Gruppe nach dem Test), `status.testmodus`, Titel „TESTBETRIEB – …“. Webseite: Hinweisleiste, kein Alarmton.
* Auswahl „Testmodus: künstliche Lage“ (Keine / Starkregen 30 mm/h / Sturm 100 km/h), wirkt nur bei Testmodus; künstliche Lagen landen nicht im Meldungsarchiv und nicht im Wächter-Archiv. Beim Ausschalten des Testmodus wird die Lage auf „Keine“ gesetzt.
* Fix: Knopf „Manueller Test-Alarm“ setzte den echten Alarm-Zustand (Typ FLUT) -> 10 min später ENTWARNUNG an die Gruppe. Jetzt Typ TEST.
* Fix: Auswahl-Einstellungen werden atomar und außerhalb der Event-Loop gespeichert (HA-Warnung „blocking call“).
* Tests: `tests/test_testmodus.py` (7), gesamt 53, nur Sandbox.
