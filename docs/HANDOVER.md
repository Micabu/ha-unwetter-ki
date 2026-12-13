# 📋 Übergabe-Dossier: Unwetter- & Flut-KI Wächter (Stand v2.0.1 -> v2.2.0)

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
  * `Micabu/ha-unwetter-ki`: Nach `custom_components/unwetter_ki/` kopieren, pushen und Release-Tag mit `git tag -f -a v2.0.1 -m "..." && git push -f origin v2.0.1` aktualisieren.

## 2. Systemarchitektur, Dateien & Datenbank-Schema
* **Hardware & Venv:** Raspberry Pi 5 (HA OS) · Python-Venv: `/config/suenzhausen_ki/venv/bin/python`.
* **Repo 1 (`Micabu/suenzhausen-wetter` -> `/config/suenzhausen_ki/`):**
  * `index.html`, `sw.js`, `manifest.json`, `status.json`: GitHub-Pages-Web-App (alle 10 Min. aktualisiert).
  * `pipeline_wrapper.py` & `run_training_pipeline.py`: Asynchrone Trainings-Pipeline. Ruft `export_data.py`, `train.py` und `evaluate.py` auf, berechnet aus `model.json` + `unwetter_ki_settings.json` alle 7 Werte für `unwetter_ki_ki_justage.json` (unter Beachtung der 🔒-Sperren) und schreibt XAI-Logs in `unwetter_ki_lern_log.json`.
  * `export_data.py`, `train.py`, `evaluate.py`: Exportiert SQLite-Daten nach `daten.csv`, trainiert Logistische Regression (Pure Numpy, **AUC 0.88**) und speichert Gewichte in `model.json` (Features: `rain_1h`, `rain_3h`, `rain_6h`, `soil_moisture_0`, `soil_moisture_7`, `runoff_index`, `wind_gusts_max`, `pressure_drop_3h`).
* **Repo 2 (`Micabu/ha-unwetter-ki` -> `/config/custom_components/unwetter_ki/` & Git-Klon `/homeassistant/ha-unwetter-ki/`):**
  * `__init__.py`: Haupt-Engine (`_berechne_ki_daten`). Lädt DWD-Radar (HDF5 via `h5py`+`pyproj`), 19-Member-Ensemble (ICON-D2 EPS), ECMWF, GFS, BrightSky-DWD-Warnungen. Nutzt `settings = dict(settings)`, damit manuelle Standard-Werte nie überschrieben werden.
  * `sensor.py`, `number.py`, `switch.py`, `select.py`, `button.py`, `helpers.py`, `database.py`, `config_flow.py`, `manifest.json` (`v2.0.1`).
* **Speicherdateien (`/config/.storage/`):**
  * `unwetter_ki_daten.db`: Tabelle `weather_data` mit exakten Spalten: `['time', 'sector', 'precipitation', 'soil_moisture_0', 'soil_moisture_7', 'icon_rain', 'ecmwf_rain', 'gfs_rain', 'wind_gusts', 'pressure_msl']` (**Wichtig:** Wind/Druck sind noch nicht in der DB!).
  * `unwetter_ki_settings.json` (feste Standard-Werte & `lock_*`-Schalter), `unwetter_ki_ki_justage.json` (7 KI-Empfehlungen), `unwetter_ki_lern_log.json`.

## 3. Aktive Lokale Entitäts-IDs (Standort Sünzhausen)
* **Standard (`number.`):** `kritische_bodensattigung`, `boden_verkrustung_zu_trocken`, `regen_schwelle_hinweis_gelb`, `starkregen_spitze_1h_rot`, `starkregen_schwelle_alarm_rot`, `sturm_hinweis_boen_gelb`, `sturm_alarm_boen_rot` (Präfix jeweils `number.unwetter_ki_sunzhausen_sunzhausen_`).
* **KI-Justage (`sensor.unwetter_ki_sunzhausen_sunzhausen_ki_justage_...`):** `bodensattigung_3`, `boden_verkrustung_3`, `regen_hinweis_3h_3`, `starkregen_1h_3`, `dauerregen_3h_3`, `sturm_hinweis_2` (Achtung: `_2`!), `sturm_alarm_3`.
* **Sperren (`switch.unwetter_ki_sunzhausen_sunzhausen_ki_sperre_...`):** `bodensattigung`, `bodenverkrustung`, `regen_hinweis_3h`, `starkregen_1h`, `dauerregen_3h`, `sturm_hinweis`, `sturm_alarm`.

## 4. Gelöste Bugs (v2.0.1) & Geplante Ausbaustufen (v2.2.0)
* **Erledigt:** Dashboard-Kacheln (kompaktes 3-Spalten-Layout `tile` + `entities` Kippschalter); Standard-Werte von KI-Justage entkoppelt; kein ML-Rot-Fehlalarm bei feuchtem Winterboden ohne Starkregen (`max_r3h >= 8.0 or max_1h >= 5.0`); Glatteis-Rot erst bei DWD-Warnung oder starkem Niederschlag im Gefrierbereich; pauschale DWD-Windböen unter lokaler Sturm-Hinweis-Schwelle ausgefiltert.
* **To-Do für v2.2.0:**
  1. [ERLEDIGT v2.2.0] `dashboard_vorlage.yaml` im HACS-Repo auf das kompakte 3-Spalten-Layout aktualisiert..
  2. [ERLEDIGT v2.2.0] Windböen (`wind_gusts`) & Luftdruck (`pressure_msl`) in `database.py`, `__init__.py`, `export_data.py` & `pipeline_wrapper.py` (8-Feature-Modell: `wind_gusts_max`, `pressure_drop_3h`) integriert..
  3. [ERLEDIGT v2.2.0] `_attr_has_entity_name = True` in `sensor.py`, `number.py`, `switch.py`, `select.py` & `button.py` gesetzt (`dashboard_vorlage.yaml` auf `_ORT_` bereinigt)..
  4. [ERLEDIGT v2.2.0] Interaktive Telegram-Feedback-Buttons (`✅ Treffer` / `❌ Fehlalarm`) in `helpers.py` & 30s-Listener (`poll_telegram_feedback`) in `__init__.py` mit Auto-Retraining eingebaut..
