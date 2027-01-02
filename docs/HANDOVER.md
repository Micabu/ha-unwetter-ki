# 📋 Übergabe-Dossier: Unwetter- & Flut-KI Wächter (Stand v3.1.0)

Für alle, die am Projekt weiterarbeiten. Was der Wächter kann, steht in der [README](../README.md), die ausführliche Methodik auf der Webseite unter „Über die App & KI“.

## 1. Arbeitsregeln (unbedingt einhalten)
* **Code-Limit:** Terminal-Blöcke höchstens 15–30 Zeilen (längere schneidet der Browser ab), Ausgaben mit `| head -n 15` begrenzen.
* **Lovelace-YAML** immer komplett am Stück ausgeben.
* **URL-Schutz:** URLs in Code-Blöcken nie am Stück schreiben, z. B. `"https://"+"github"+".com/Micabu/..."`.
* **Pfade:** SSH nutzt `/homeassistant/...`, der HA-Container `/config/...`. In Python-Skripten steht immer `/config/...`.
* **Nur `numpy` und `pandas`:** Pakete mit C-Compiler (`scikit-learn`, `wradlib`) gehen nicht (Alpine musl, Pi 5).
* **Nie blind patchen:** vorher mit `sed -n`/`grep` prüfen, nach jeder Änderung ein Kontrollpunkt (`py_compile`, `sed -n`, `wc -l`, `git status -s`).
* **HA-Neustart:** Änderungen an `.py` in `custom_components/unwetter_ki/` brauchen einen kompletten Neustart, „Neu laden“ reicht nicht.
* **Git-Sync:** Jede Änderung in beide Repositories nachziehen. Bei `suenzhausen-wetter` vorher lokale `.py` nach `/tmp` sichern, weil alle 10 Minuten eine neue `status.json` kommt.
* **Vor Push, Merge und Pull Request immer Michael fragen.**
* **Keine kostenpflichtigen Dienste** (kein Pushover). Pegel sind nur Information und lösen nie Alarm aus.
* **Geheimes nie hochladen:** Tokens, Bark-Schlüssel, ntfy-Kanäle, `anmeldungen.json`.

## 2. Aufbau
* **Rechner:** Raspberry Pi 5, Home Assistant OS, NVMe-Platte, an einer USV. Python für das Training: `/config/suenzhausen_ki/venv/bin/python`.
* **`suenzhausen-wetter`** (auf dem Pi `/config/suenzhausen_ki/`): Webseite auf GitHub Pages, Anmeldeseite `anmelden/`, USV-Seite `usv/`, Training (`pipeline_wrapper.py` ruft `export_data.py`, `train.py`, `evaluate.py`, `station_boeen.py`).
* **`ha-unwetter-ki`** (Git-Klon `/homeassistant/ha-unwetter-ki/`, wird nach `/config/custom_components/unwetter_ki/` kopiert):

| Datei | Aufgabe |
|---|---|
| `__init__.py` | Hauptlauf `_berechne_ki_daten` alle 10 Minuten: Daten holen, Ampel bestimmen, `status.json` bauen |
| `helpers.py` | Telegram, HA-Push, Weckruf (Bark/ntfy), `alarm_manager`, GitHub-Upload, Webseiten-Prüfung |
| `waechter.py` | Prognose-Archiv, Modellgewichte, 5-Minuten-Radar, Selbstkontrolle, Tagesbericht |
| `sparten.py` | Lernen für Pegel, Temperatur, Böen, Glätte, Waldbrand |
| `anmeldung.py`, `teilnehmer.py` | Anmeldung und Verwaltung für den lauten Alarm |
| `rueckmeldung.py` | Stimmen „Treffer“/„Fehlalarm“ je Alarm |
| `strasse.py` | DWD-Straßenwetterstationen (nur Anzeige und Archiv) |
| `ki_modell.py`, `trainer.py`, `database.py` | Modelle, Trainingsstart, Datenbank |

## 3. Daten auf dem Pi
* **`/config/unwetter_ki_daten/`** (überlebt Updates): `model*.json`, `*_ereignisse.json`, `lern_archiv.json`, `modellgewichte.json`, `sparten_lernen.json`, `berichte/`, `anmeldungen.json` (persönliche Daten), `rueckmeldungen.json` und `pruef_archiv.db` mit den Tabellen `prognose`, `messung`, `entscheidung`, `boeen_std`, `pegel`, `sparte`, `strasse`. Seit v3.0.0 wird nichts mehr gelöscht.
* **`/config/.storage/`:** `unwetter_ki_settings.json` (Grundeinstellung und Sperren), `unwetter_ki_ki_justage.json` (Empfehlungen der KI), `unwetter_ki_alarm.json` (Alarm-Zustand, im Testmodus `_test`), `unwetter_ki_boden_cache.json`, `unwetter_ki_daten.db` mit `weather_data`: `['time', 'sector', 'precipitation', 'soil_moisture_0', 'soil_moisture_7', 'icon_rain', 'ecmwf_rain', 'gfs_rain', 'wind_gusts', 'pressure_msl']`.

## 4. Entitäts-IDs (Standort Sünzhausen)
* **Standard (`number.`):** `kritische_bodensattigung`, `boden_verkrustung_zu_trocken`, `regen_schwelle_hinweis_gelb`, `starkregen_spitze_1h_rot`, `starkregen_schwelle_alarm_rot`, `sturm_hinweis_boen_gelb`, `sturm_alarm_boen_rot` (Präfix jeweils `number.unwetter_ki_sunzhausen_sunzhausen_`).
* **KI-Justage (`sensor.unwetter_ki_sunzhausen_sunzhausen_ki_justage_...`):** `bodensattigung_3`, `boden_verkrustung_3`, `regen_hinweis_3h_3`, `starkregen_1h_3`, `dauerregen_3h_3`, `sturm_hinweis_2` (Achtung: `_2`!), `sturm_alarm_3`.
* **Sperren (`switch.unwetter_ki_sunzhausen_sunzhausen_ki_sperre_...`):** `bodensattigung`, `bodenverkrustung`, `regen_hinweis_3h`, `starkregen_1h`, `dauerregen_3h`, `sturm_hinweis`, `sturm_alarm`.

## 5. Täglicher Ablauf
* alle 10 Minuten: Lauf, Ampel, Alarm, Selbstkontrolle, Upload, danach Prüfung der Webseite
* 03:00: Training von Flut, Sturm, Hagel (Schalter „KI-Auto-Lernmodus“)
* 06:05: Tagesbericht, Modellgewichte, Lernen in den Sparten
* einmal im Jahr: Test-Alarm (Datum einstellbar, zurzeit 01.07.)

## 6. Offen und geplant (2027)
* Gewitter-Zugbahn aus dem 5-Minuten-Radar mit Ankunftszeit und früherer Vorwarnung (ORANGE); Rückblick Sommer 2024: 34 von 37 Starkregen, etwa 30 Minuten Vorlauf.
* Eigene Wetterstation, Regenmesser und Luftdruck-Sensor in den Wächter einbauen. Sie laufen im Probebetrieb in Home Assistant, als Zusatz zur DWD-Station.
* Straßenstationen als Bestätigung für Treffer und Fehlalarm, nach Vergleich mit echten Regentagen.
* Rückmeldungen der Leute mit den Messwerten abgleichen.
* Bekannte Schwäche: Dauerregen und Starkregen, den die Modelle nicht zeigen (August und Dezember 2023 im Rückwärtstest verpasst).
* Für mehr als 50 Android-Handys oder andere Regionen: eigener ntfy- und Bark-Server.

# Versionsgeschichte

## v3.0.0 (01.01.2027) – Lauter Alarm, Selbstkontrolle, weniger Fehlalarme
* Ab 26.12.2026 als Test-Kopie neben v2.9.6 gelaufen. Enthält die nie einzeln eingespielten Pakete „Alarm-Sicherheit“ und „Modell-Status, Messpunkte, Handlungssätze“ (unten).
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
* ORANGE als Vorwarnung (Michael 31.12.2026): Beginnt eine amtliche Warnung, die ROT auslösen würde, erst in mehr als 3 h, zeigt die Ampel ORANGE mit genau einer leisen Telegram-Nachricht, ohne Wecker und HA-App. Vorabinformationen und einfache STURMBÖEN bleiben GELB. `status.gefahren_orange` nennt die Gefahren (FLUT/HAGEL/STURM/GLATTEIS).
* DWD-Unwetterwarnung vor Stark-/Dauerregen oder Tauwetter bei aufnahmefähigem Boden (Michael 27.12.): GELB und eine leise Telegram-Nachricht „VORWARNUNG“, dieselbe Lage nur einmal. Bei vollem Boden weiter ROT.
* Messung schlägt Vorhersage: Böen und Stundenregen der DWD-Station (bis 10 km, höchstens 45 min alt) zählen wie ein naher Punkt.
* Glatteis: überwiegend Schnee (Open-Meteo `snowfall`, ohne Wettercode für gefrierenden Regen) nur GELB. Glatteis-Text überdeckt eine gleichzeitige Flutwarnung nicht mehr. DWD-Glatteis bleibt auch ohne Wetterdaten ROT.
* Radar-Ausfall während Flut/Hagel-ROT: Entwarnung frühestens nach 2 h.
* Straßenwetter (Michael 28.12.): `strasse.py` liest die DWD-Straßenstationen bis 15 km (Open Data, zwei BUFR-Dateien, alle 15 min, eigener Leser ohne Zusatzpakete, gegen ecCodes geprüft: 535 Stationen gleich). Vorerst nur Anzeige (`strassen` in status.json) und Archiv (neue Tabelle `strasse`), kein Einfluss auf Ampel, Alarm und Lernen. `abgleich()` prüft ROT-Phasen gegen die Messungen, sichtbar in `kopie_lauf.py --stand`. `hinweis` hält fest, wann die Stationen gewarnt hätten: Grundlage für die Entscheidung im Januar. Live-Werte in Home Assistant, unabhängig vom Wächter: `kopie/strassenwetter/` (Paket `strassenwetter.yaml`, `strasse.py` nach `/config/strassenwetter/`, `karte.js` + Leaflet 1.9.4 nach `/config/www/strassenwetter/` als Dashboard-Ressource: Zustandspunkte und Landkarte, Kacheln von basemap.de, ohne Schlüssel; CARTO verlangt inzwischen einen).
* `kopie/`: Startprogramm für den Parallelbetrieb auf dem Pi (`/config/waechter_kopie`), sendet nichts, liest den laufenden Wächter nur. Vergleich in `protokoll/vergleich.csv`, `--stand` und `--probe`. Ende: Paketdatei löschen, YAML neu laden.
* Webseiten-Prüfung vom Pi aus (Michael 27.12.): `helpers.pruefe_webseite` liest nach jedem Lauf die öffentliche status.json. Älter als 45 min oder nicht ladbar, und das seit 20 min: Nachricht nur an `ha_notify_service` mit Grund (`github_upload` gibt ihn jetzt zurück), alle 6 h, danach „wieder aktuell“. Sind GitHub und Webseite beide unerreichbar, fehlt das eigene Internet, das meldet healthchecks.io. In der Test-Kopie ohne Wirkung (kein Upload).
* Böen-Lernen (Michael 27.12.): Open-Meteo nennt den Höchstwert der Stunde, verglichen wurde bisher die 10-Minuten-Böe. Neue Tabelle `boeen_std` mit `wind_gust_speed_60`, alte Werte zählen nicht mehr. Tabelle `messung` ist unverändert, damit der Rückweg auf v2.9.6 geht.
* v3.1.0 (Michael 01.01.2027): `zugbahn.py` verfolgt Zellen ab 15 mm/h im DWD-Radar RV (Bright Sky, 85 km Umkreis, 5 Minuten). Bewegung je Zelle per Bildvergleich über 15 Minuten, dann geradlinig weiter. ROT: Abstand höchstens 5 km in 60 Minuten, mindestens 10 mm in der nächsten Stunde und die DWD-Vorschau bestätigt (höchstens 5 km, mindestens 5 mm); ohne DWD-Vorschau erst beim zweiten Bild. ORANGE: nur eine der beiden Rechnungen sieht den Treffer, oder Zelle ab 50 mm/h höchstens 10 km entfernt in 90 Minuten. Nach 20 ruhigen Minuten eine leise Schlussmeldung. Wirkt nur mit `zugbahn_alarm` in den Einstellungen (Kopie: an, sonst aus), Archiv in Tabelle `zugbahn_gemessen`. Rückblick Mai bis September 2024 (ohne DWD-Abgleich, dafür gibt es kein Archiv): 20 Treffer-Meldungen an 19 Tagen, alle 7 Starkregen ab 15 mm/h im Mittel 20 Minuten vorher, 4-mal blieb es unter 5 mm. Ohne die Mengenregel wären es 60 Meldungen gewesen. Vor dem Einschalten muss die Webseite die Gefahr `REGENZELLE` in `gefahren_orange` kennen.
* v3.0.1 (Michael 01.01.2027, Anlass: ROT mit „Böen bis 30.6 km/h“, drei Stunden vor dem Sturm): Löst nur der DWD den Sturmalarm aus, nennt der Text alle Sturmwarnungen mit amtlicher Stärke (aus `description_de`) und Beginn und die eigene Vorhersage für genau diesen Zeitraum (`_warnung_text`, `_boeen_im_zeitraum`). Ebenso Telegram-Zusatz, Selbstkontrolle und Klartext. Warnungen in status.json haben zusätzlich `von_iso`, `bis_iso`, `kmh`. Alarmregeln unverändert. Tests: `test_v301.py` (6).
* Tests: `test_v300.py` (23), `test_kopie.py` (4), `test_selbstkontrolle.py` (25), `test_webseite.py` (11), `test_rueckmeldung.py` (6), `test_strasse.py` (9), gesamt 202.

### Teil von v3.0.0: Alarm-Sicherheit (vorher als v2.9.7 vorbereitet)
* Entwarnung: erst nach 3 ruhigen Läufen (20 min) und nur, wenn mindestens 5 Punkte vollständige Daten haben. Vorher löste ein Datenausfall während ROT eine ENTWARNUNG aus. Im Testmodus weiter sofort.
* Eskalation Sturm -> Flut sofort, deutlich mehr Regen (+5 mm/3h) nach 25 min; war durch die 60-Minuten-Sperre wirkungslos. Stündliche Wiederholung bleibt.
* Telegram: zweiter Versuch, nicht zugestellter Alarm wird im nächsten Lauf nachgeholt; Token erscheint nicht mehr im Fehlerprotokoll.
* Ersatzbetrieb (Bright Sky): Feld heißt `wind_gust_speed`, Zeiten mit `tz=Europe/Berlin` (vorher UTC), Bodenfeuchte aus `unwetter_ki_boden_cache.json` (max. 72 h). Kontrolllicht GELB „Ersatzbetrieb“.
* Fehlt nur der Heimatpunkt: Temperatur der Nachbarpunkte statt 0 °C (vorher Glatteis-Alarm im Sommer möglich).
* DWD: „UNWETTERWARNUNG“ allein zählt nicht mehr als Sturzflut (Schnee nur GELB, Orkan = STURM). Texte nennen die DWD-Warnung.
* `trocken_tage`: 14 statt 2 Tage Rückblick am Heimatpunkt, sonst griff die Verkrustungs-Regel (ab 5 Tagen) nie.
* Tests: `tests/test_v297.py` (15), gesamt 86.

### Teil von v3.0.0: Modell-Status, Messpunkte, Handlungssätze (vorher als v2.9.5 vorbereitet)
* `status.modell_status`: je Wettermodell `ok` | `ausfall` | `unplausibel` für die nächsten 3 Stunden, geprüft vor dem Auffüllen von Lücken (`_modell_status`). Bisher wurden fehlende Modelle still durch die Hauptvorhersage ersetzt und sahen „einig“ aus.
  `station_status.models` ist jetzt nur noch wahr, wenn mindestens ein Modell liefert.
* Messpunkte: `_messpunkte` berechnet Nahring (5 km) und Fernring (15 km) aus den eingestellten Koordinaten. Vorher lagen sie um einen Punkt 4,5 km nordöstlich des Dorfs. Neue Namen (z. B. „Sektor Süd (Neufahrn)“). **Wirkt auf die Ampel**, weil alle Punkte in die Höchstwerte eingehen. Das Training nutzt eigene Punkte (database.py) und ändert sich nicht.
* `status.gefahren_rot`: Liste der akuten Gefahren (FLUT, HAGEL, STURM, GLATTEIS) für den Handlungssatz der Webseite.
* Tests: `tests/test_v295.py`.

## v2.9.6 (26.12.2026) – DWD-Glättewarnungen kamen nie an
* Systemcheck 26.12.: Der Filter der DWD-Warnliste entfernt „GLÄTTE“, die Glätte-Prüfung las aber genau diese Liste. Folge: gelbe DWD-Glättewarnungen ohne Wirkung, Lern-Abgleich immer „0 DWD, n nur KI“ (18.–23.12. warnte der DWD an allen 5 Nachbarpunkten).
* Fix: Glättewarnungen vor dem Filter merken (`dwd_glaette`) -> Glätte-Kachel und Ampel GELB mit Text „Amtliche DWD-Warnung vor Glätte“, nie ROT (ROT weiter nur Glatteis/Eisregen), keine Telegram-Nachricht. FROST, NEBEL und leichter Schneefall bleiben ausgefiltert.
* Lern-Abgleich: eigene Stufe ohne DWD (`glatt_eigen`) gegen DWD; Abruf fehlgeschlagen -> kein Eintrag. Neuer Archivname `glaette`, die falschen Alt-Einträge `glatteis` bleiben liegen und zählen nicht mehr.
* Tagesbericht: GELB wegen DWD-Glättewarnung gilt als „amtliche Warnung übernommen“, nicht als fraglich.

## v2.9.5 (25.12.2026) – Radar sah nie Regen (Bright-Sky-Position)
* Tägliche Prüfung 24.12.: DWD-Station bis 1,6 mm/h Dauerregen, Radar an allen Punkten den ganzen Tag 0,0 (auch nie > 0 seit v2.8.0).
* Ursache: `latlon_position` von Bright Sky /radar ist relativ zur bbox (z. B. bbox [901,675,907,681], x=2,55, y=3,27). `waechter.radar_brightsky` zog die bbox nochmals ab -> negativer Index -> leeres 3x3-Fenster -> 0,0. Der Test nutzte dasselbe falsche Format und war deshalb grün.
* Fix: Position relativ zur bbox nehmen (Absolutwerte weiter verstanden), Position außerhalb -> Warnung + Punkt übersprungen. Tests auf echtes Format umgestellt, +2 Tests (64 grün).
* Wirkung: Radar-Regel (lokale Zellen, 01.09.24-Fall), Radar-Vorschau 60 min und Kontrolllicht arbeiten wieder mit echten Werten.

## v2.9.4 (22.12.2026) – Kontrolllicht-Fehlalarm durch negative Modellwerte (Testplan M12)
* ECMWF liefert bei Trockenheit Rundungswerte knapp unter 0 (-0,03 mm). Die M3-Prüfung (v2.9.2) zählte sie als „unmöglich“ -> Kontrolllicht dauerhaft GELB, Wächter-KI -10 Punkte je Lauf (Tagesnote 75).
* Jetzt: Werte bis 0,5 unter der Untergrenze still auf die Untergrenze; nur echte Ausreißer werden gemeldet, mit Vorzeichen. Ampel war nie betroffen. Tests: 62.

## v2.9.3 (20.12.2026) – HA-App-Alarm repariert (Testplan T13/M11)
* Der Alarm in der HA-App (kritischer Push, durchbricht „Nicht stören“) wurde über http://supervisor/core/api geschickt; HA lehnte das ab, ohne Fehlermeldung. Er kam nie an.
* Jetzt direkter HA-Dienst-Aufruf (helpers.setze_hass in async_setup_entry, run_coroutine_threadsafe aus dem Hintergrund-Thread); Fehler kommen ins Log.
* Voraussetzung: Feld „HA-Benachrichtigungsdienst“ = z. B. notify.mobile_app_mein_iphone. Tests: 60.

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

## v2.9.0 (19.12.2026) – Lernen in allen Sparten
* Nachttraining 03:00 (`pipeline_wrapper.py` in suenzhausen-wetter) lernt jetzt **Flut, Sturm und Hagel** (vorher nur Flut; Sturm/Hagel waren seit v2.4.0 eingefroren). Neues Modell wird nur übernommen bei AUC ≥ 0,60 und ≥ 5 Beispielen, sonst bleibt das alte. Sturmtage zusätzlich automatisch aus gemessenen Böen ≥ 75 km/h der DWD-Station 05404 (`station_boeen.py`, Bright Sky, Cache `station_boeen.json`). Sturm-Schwellen (`sturm_hinweis_ki`/`sturm_alarm_ki`) richten sich nach dem Sturm-Modell statt fälschlich nach dem Flut-Modell.
* Neues Modul `sparten.py` (Tabellen `pegel`, `sparte` in `pruef_archiv.db`, Tagesjob 06:05 nach dem Wächter-Bericht, Ergebnis `sparten_lernen.json`):
  * Pegel: Stände archivieren, Anstieg je 10 mm Regen lernen; Anstieg ≥ 40 cm/24 h an Moosach/Glonn -> Vorschlag Flut-Tag (`flut_vorschlaege.json`), Michael bestätigt per Knopf „Pegel-Vorschlag: war ein Flut-Tag“ / „kein Flut-Tag“. Pegel lösen weiter keinen Alarm aus.
  * Temperatur/Böen-Korrektur (Median Messung − Vorhersage, Vorlauf ≤ 6 h, 30 Tage, ±3 °C, Böen-Faktor 1,0–1,3) – nur in Richtung vorsichtiger: Glätte/Frost kälter, Hitze wärmer, Böen nur nach oben.
  * Glätte: eigene Stufe vs. DWD-Glättewarnung (Abgleich im Bericht).
  * Waldbrand: eigene Stufe vs. DWD-Waldbrandindex (`_get_dwd_waldbrand`, DWD Open Data, Station 5404, Datei je Station, CSV `StationsID;Termin;wbi_0..wbi_6`, nur März–Oktober), Ausgleich ±1 Stufe ab 7 Vergleichstagen; DWD-Stufe ist Untergrenze, ohne DWD-Wert nie abschwächen.
* Sensoren „Wächter-KI: Gelerntes (alle Sparten)“, „Pegel-Vorschläge für Flut-Tage“; `status.sparten_lernen` für die Webseite.
* Tests: `tests/test_sparten.py` (7), gesamt 46, nur Sandbox.

## v2.8.1 (18.12.2026) – Anzeige Gewichtung
* `status.ki_mos.modell_gewichte` = tatsächlich genutzte Gewichte (vorher alte Schätzung 34/33/33 aus `export_data.py`, die die KI nie benutzt hat). Neu: `gewichte_quelle` (`vorgabe`/`station`), `gewichte_messanteil_pct`, `gewichte_regenstunden`. Lern-Archiv-Eintrag hat `wq` (Herkunft); Webseite wertet Gewichte nur bei Einträgen mit `wq` aus.

## v2.8.0 (18.12.2026) – Wächter-KI
* Neues Modul `waechter.py` (nur numpy/pandas/sqlite3). Daten in `/config/unwetter_ki_daten/`: `pruef_archiv.db` (Tabellen `prognose` 48 h je Stunde, `messung` DWD-Station, `entscheidung` je Lauf, 400 Tage), `berichte/bericht-JJJJ-MM-TT.json/.md`, `pruefbericht.json`, `modellgewichte.json`.
* Radar: DWD RV über Bright Sky `/radar` (5 min, Vorschau 2 h) an den 5 Nah-Punkten, Rückfall auf RW-HDF5. Liegt schon eine Zelle ≥ 5 mm/h vor, zählt die Vorschau der nächsten Stunde wie eine Messung (ROT ab Starkregen-Schwelle); Vorschau ≥ 60 % der Schwelle → GELB „Radar-Vorschau“.
* Modellgewichte: täglich 06:05 Treffsicherheit (CSI, Regen ≥ 0,5 mm/h, Vorlauf 1–6 h, 30 Tage) gegen Station Weihenstephan; Mischung aus eingestellten Gewichten und Messung, Anteil Messung 0 % unter 5 Regenstunden, max. 80 %. Schalter „Wächter-KI: Wettermodelle nach Treffsicherheit gewichten“ (an).
* Obergrenzen (`GRENZEN`): Regen 0–150 mm/h, Temp −40…45 °C, Druck 900–1080 hPa, Böen ≤ 250 km/h; Ausreißer werden aussortiert und im Kontrolllicht (GELB „Ausreißer“) gemeldet.
* Wächter-KI je Lauf: Vertrauen in die Ampel (0–100 %), Quellen-Zeugnis, ähnliche Lagen (kNN, 20 Nachbarn je ≥ 48 h auseinander, 5 Jahre `weather_data`, Etiketten aus `gelernte_ereignisse.json`). Darf nur GRÜN → GELB hochstufen, nur mit Schalter „Wächter-KI: darf Ampel auf GELB hochstufen“ (aus) und nur bei ≥ 40 % gefährlichen Vergleichslagen + ≥ 10 mm/24 h. Senkt nie.
* Täglich 06:05 Prüfbericht für gestern (Note 0–100, Ampel-Phasen gegen Messung, Vorhersage je Modell/Vorlauf, Ausreißer, Kontrolllicht), Kurzfassung nur an Michael: HA-Benachrichtigung + HA-App (ha_notify_service), nie Telegram-Gruppe (Schalter „Tagesbericht als Nachricht an mich“). Claude prüft parallel und vergleicht über `status.pruefbericht_kurz`.
* Nur in HA (nicht hochgeladen, Schlüssel `_ha`): Sensoren Prüfnote, Vertrauen, Treffsicherheit je Modell, Radar-Vorschau, „Wächter-Archiv: Bericht“ + Select „Wächter-Archiv: Tag“ (Markdown im Attribut `bericht`).
* Tests: `tests/test_waechter.py` (14) + `tests/test_review_fixes.py` (25), nur Sandbox.

## v2.7.0 (16.12.2026) – Gefahren-Sensoren & Aufrufzähler
* Neue Sensoren aus `gefahren_check`: Glätte-Gefahr, UV-Belastung, Waldbrand-Gefahr, Hitze, Spätfrost (Zustand GRUEN/GELB/ORANGE/ROT, Attribut `text`).
* Sensor „Webseiten-Aufrufe“ (abacus-Zähler, nur lesen, `total_increasing`), auch als `status.besucher`.
* Dashboard v3.1 (Glas-Design, Mushroom/card-mod/mini-graph/weather-radar): `dashboard_v3.yaml`.
* v2.7.1: Gefahren-Sensoren liefern Zahl 0–3 (Grün/Gelb/Orange/Rot, für Diagramme/Statistik), Klartext in Attributen `stufe`/`text`. Neuer Select „Diagramm-Zeitraum“ (Stunde/Tag/Woche/Monat/Jahr, löst keinen KI-Lauf aus). Dashboard v3.2: Lage als Seitenleisten-Ansicht, rechts 5 Gefahren-Liniendiagramme mit Zeitraum-Wahl.
* v2.7.2: Sensoren „Temperatur (Messung)“ (DWD-Station Weihenstephan, Fallback Modell) und „UV-Index (heute max.)“ (Open-Meteo-Vorhersage, keine Messstation). Dashboard v3.3: Hitze/UV zeigen Messwerte als Kurve.
* v2.7.3 (17.12.2026): DWD-Schneefall/Glätte nur noch GELB, ROT nur bei Glatteis/Eisregen (DWD) oder Regen bei -1,5 bis 0,5 °C (Michael-Entscheidung). Glätte-Text nennt jetzt den erwarteten Tiefstwert statt der aktuellen Temperatur.

## v2.6.0 (16.12.2026) – Kontrolllicht
* `status.plausi` + Sensor „Plausibilitäts-Check (Kontrolllicht)“: GRÜN/GELB/ROT. Prüft Punkte (9/5), Radar, Stationsalter, Temperatur Modell vs. Station (GELB ≥ 5 °C, ROT ≥ 8 °C), Druck (≥ 5 hPa), Regen gemessen aber Modell/Radar trocken, Böen. Ändert die Ampel nicht.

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

## v2.3.0 und v2.4.0 (vor der Gesamtprüfung)
* v2.3.0: 7-Tage-Vorhersage, Waldbrand-Kachel, Pegel, @Erwähnungen, HA-App-Wecker, Heartbeat, Ersatzdienst Bright Sky.
* v2.4.0: drei getrennte Modelle für Flut, Sturm und Hagel mit eigenen Ereignislisten, animierte Pegel-Kacheln, Warnungen der Nachbarkreise, 360°-Radar.
* Die damaligen Baupläne stehen in der Git-Historie dieser Datei.
