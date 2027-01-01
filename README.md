# ⛈ Unwetter- & Flut-KI Wächter für Home Assistant (v3.1.0)

Ein lokales Frühwarnsystem für **Sturzflut und Hangabfluss, Dauerregen, Sturm, Hagel und Glatteis**. Die Integration läuft auf einem Raspberry Pi 5 mit Home Assistant OS, wertet alle 10 Minuten Wettermodelle, Radar, Messwerte und amtliche Warnungen aus und setzt daraus eine Ampel. Bei Rot alarmiert sie per Telegram und auf Wunsch so laut, dass auch ein stummes Handy klingelt.

Entstanden ist sie für Sünzhausen bei Freising, die Webseite dazu: [suenzhausen-wetter](https://github.com/Micabu/suenzhausen-wetter).

> Privates Projekt ohne Gewähr. Fehlalarme und verpasste Warnungen sind möglich. Es ersetzt keine amtlichen Warnungen (DWD WarnWetter, NINA, Hochwassernachrichtendienst Bayern). Bei Gefahr: 112.

## Neu in v3.1.0 (im Test)

- **Zugbahn aus dem Radar:** Der Wächter verfolgt starke Regenzellen alle 5 Minuten und rechnet aus, ob und wann sie das Dorf treffen. ROT nur, wenn eigene Rechnung und DWD-Vorschau sich einig sind und mindestens 10 mm in der nächsten Stunde zu erwarten sind.
- Zieht eine angekündigte Zelle vorbei, kommt eine leise Nachricht, wie es ausging.
- Im laufenden Betrieb rechnet die Zugbahn vorerst nur mit. Auf die Ampel wirkt sie erst mit der Einstellung `zugbahn_alarm`.

## Neu in v3.0.1
- **Echter Grund im Alarm:** Sturmwarnungen nennen Beginn, amtliche Windstärke und die eigene Vorhersage für diese Zeit statt der Böen der nächsten 3 Stunden.

## Neu in v3.0.0
- **Lauter Alarm** auch bei stummem Handy: Bark (iPhone) und ntfy (Android), mit Selbst-Anmeldung über den Telegram-Bot, Probealarm und Verwaltung im Gerät „Alarm-Teilnehmer“.
- **Weniger unnötiges Rot:** Der 15-km-Ring ergibt höchstens Gelb. Einfache DWD-Sturmböen und Gewitter sind Gelb. Schneefall gilt nicht mehr als Glatteis.
- **Keine falsche Entwarnung:** erst nach drei ruhigen Läufen und nur mit ausreichenden Wetterdaten. Nicht zugestellte Alarme werden nachgeholt.
- **Selbstkontrolle:** Jede Ampel-Entscheidung wird unabhängig nachgerechnet, Auffälligkeiten gehen nur an den Betreiber.
- **Messung zählt mit:** Böen und Stundenregen der nahen DWD-Station können selbst Gelb oder Rot auslösen.
- **Messpunkte** werden gleichmäßig um den eingestellten Ort berechnet, Moorboden verfälscht die Bodenfeuchte nicht mehr.
- **Straßenwetter:** DWD-Straßenstationen bis 15 km werden archiviert und in Home Assistant angezeigt (Paket `kopie/strassenwetter`), noch ohne Einfluss auf die Ampel.
- **Webseiten-Prüfung** vom Pi aus, Rückmeldungen („Treffer“/„Fehlalarm“) zählen als Stimmen, KI-Daten werden nicht mehr gelöscht.

## Die Ampel
| Farbe | Bedeutung | Nachricht |
|---|---|---|
| 🔴 **Rot** | Akute Gefahr im Ort oder bis 5 km | Alarm mit Ton, danach höchstens stündlich eine stille Erinnerung, am Ende die Entwarnung |
| 🟠 **Orange** | Amtliche Warnung, die später ROT auslöst (mehr als 3 h vor Beginn), Waldbrandstufe 4–5 oder Hitze ab 35 °C | eine leise Nachricht, nie Wecker |
| 🟡 **Gelb** | Hinweis, amtliche Warnung oder Unwetter im weiteren Umkreis | keine; nur bei amtlichem Regen-Unwetter eine leise Vorwarnung |
| 🟢 **Grün** | keine Gefahr erkennbar | keine |

**Grenzwerte für Rot** (Grundeinstellung; in Home Assistant einstellbar, die KI verschiebt sie nur in engen Grenzen):
- Regen ab 20 mm/h oder 28 mm in 3 h; bei vollem, gefrorenem oder verkrustetem Boden ab 12 bzw. 18 mm
- Dauerregen ab 45 mm in 24 h bei vollem Boden
- Böen ab 85 km/h
- Hagel und schweres Gewitter: CAPE ab 1.500 J/kg mit einsetzendem Regen
- Regen bei −1,5 bis 0,5 °C (Glatteis), sofern nicht überwiegend Schnee fällt
- Flut-Risiko der KI ab 80 % und zugleich mindestens 8 mm in 3 h oder 5 mm/h Regen
- DWD-Warnungen vor schweren Sturmböen, Orkan, schwerem Gewitter, Hagel, Glatteis oder Eisregen, dazu vor Stark- und Dauerregen bei vollem, gefrorenem oder verkrustetem Boden; jeweils ab 3 h vor Beginn

## Datenquellen
- **9 Punkte:** Ort, Nahring 5 km (N/O/S/W) und Fernring 15 km (NW/NO/SO/SW)
- **Wettermodelle** über Open-Meteo: Best Match, ICON-D2, ECMWF IFS, GFS und 20 Läufe ICON-D2-EPS
- **DWD-Radar** alle 5 Minuten mit 2 Stunden Vorschau (über Bright Sky), Ersatz: RADOLAN-RW
- **DWD-Station Weihenstephan** und DWD-Straßenwetterstationen
- **DWD-Warnungen** für Freising und 5 Nachbarkreise, DWD-Waldbrandindex
- **Pegel** Moosach, Glonn, Amper, Isar (HND Bayern), nur zur Information

Ohne Anpassung im Code sind Station, Nachbarkreise und Pegel fest auf den Raum Freising eingestellt.

## KI und Lernen
Drei logistische Regressionen, nur mit numpy, blockweise kreuzvalidiert (AUC: 0,5 = Zufall, 1,0 = perfekt):

| Modell | AUC (28.12.2026) | Ereignistage |
|---|---|---|
| 🌊 Flut | 0,76 | 12 |
| 💨 Sturm | 0,93 | 49 |
| 🧊 Hagel | 0,86 | 13 |

Bei so wenigen Ereignissen sind diese Werte unsicher. Deshalb entscheiden feste Grenzwerte, die Modelle ergänzen sie.

- **03:00 Uhr:** Alle drei Modelle lernen neu (Schalter „KI-Auto-Lernmodus“). Ein neues Modell wird nur ab AUC 0,60 und mindestens 5 Ereignistagen übernommen.
- **06:05 Uhr:** Die Wächter-KI vergleicht die Vorhersagen mit der DWD-Station, passt die Modellgewichte an, lernt Temperatur- und Böen-Korrekturen und schreibt den Prüfbericht für den Vortag (nur an den Betreiber).
- **Rückwärtstest** an sechs echten Ereignissen 2023/24 mit archivierten Vorhersagen, ohne Radar: 4 von 6 mit Rot erkannt, etwa 10,5 Rot-Tage pro Jahr ohne eingetragenes Ereignis.

## Ausfallsicherheit
- Fällt Open-Meteo aus, springt Bright Sky ein. Fehler einzelner Dienste brechen den Lauf nicht ab.
- Ohne Wetterdaten zeigt die Ampel Gelb „KEINE WETTERDATEN“, ein laufender Alarm bleibt bestehen.
- **Kontrolllicht:** prüft bei jedem Lauf Datenlage, Radar, Station und die Entscheidung selbst.
- **Heartbeat:** Ein Ping an Healthchecks.io meldet den Ausfall von Rechner oder Internet.
- **Testmodus:** Alarme gehen nur an den Test-Chat, künstliche Lagen (Starkregen, Sturm) zum Üben.

## Installation über HACS
1. **HACS** → drei Punkte oben rechts → **Benutzerdefinierte Repositories** → `Micabu/ha-unwetter-ki`, Kategorie **Integration**.
2. Herunterladen und Home Assistant **komplett neu starten**.
3. **Einstellungen → Geräte & Dienste → Integration hinzufügen** → „Unwetter- & Flut-KI Wächter“, dann Ort suchen.

Alles Weitere ist freiwillig und steht unter **Konfigurieren**:

| Feld | Wofür |
|---|---|
| Telegram Bot-Token, Chat-ID | Warnkanal |
| Telegram Test-Chat-ID | Testmodus und Test-Knöpfe |
| Telegram @Erwähnungen | Namen in der Alarmnachricht |
| HA App Wecker-Dienst | kritischer Push über die Home-Assistant-App (`notify.mobile_app_…`) |
| Bark-Schlüssel, ntfy-Kanal | lauter Alarm für fest eingetragene Handys |
| GitHub Repo, Token | Upload der `status.json` für die Webseite |
| Heartbeat-URL | Ausfall-Meldung über Healthchecks.io |

**Lauter Alarm für mehrere Leute:** Die Anmeldeseite liegt im Repository der Webseite (`anmelden/`). Der Telegram-Bot trägt das Handy ein und schickt sofort einen Probealarm. Grenzen: 200 iPhones, 50 Android-Handys (öffentlicher ntfy-Server). Das Dashboard zur Verwaltung ist `dashboard/alarm-teilnehmer.yaml`.

## Daten und Aufbau
Gelerntes, Archiv und Anmeldungen liegen in `/config/unwetter_ki_daten` und überleben Updates. `anmeldungen.json` enthält persönliche Daten und darf nie hochgeladen werden.

| Ordner | Inhalt |
|---|---|
| `custom_components/unwetter_ki/` | die Integration (`__init__.py` Bewertung, `helpers.py` Alarm, `waechter.py` Kontrolle, `sparten.py` Lernen, `anmeldung.py` und `teilnehmer.py` lauter Alarm, `strasse.py` Straßenwetter, `rueckmeldung.py` Stimmen) |
| `dashboard/`, `dashboard_v3.yaml` | Dashboards |
| `kopie/` | Parallelbetrieb zum gefahrlosen Testen neuer Versionen, Paket „Straßenwetter“ |
| `tests/` | automatische Tests ohne Netz, laufen bei GitHub Actions |
| `docs/HANDOVER.md` | Technik, Arbeitsregeln und Versionsgeschichte |

Die ausführliche Methodik mit Literatur steht auf der Webseite unter „Über die App & KI“.

## Lizenz
MIT-Lizenz, siehe [LICENSE](LICENSE). Der Code darf genutzt und angepasst werden, der Urheberhinweis muss erhalten bleiben. Keine Gewähr.
