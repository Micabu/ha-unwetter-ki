# 🌊 Unwetter-Wächter Sünzhausen – Ausführliche Vorstellung & Anleitung

## 1. Wofür wurde diese App entwickelt?
Der **Unwetter-Wächter Sünzhausen** ist ein lokales Frühwarnsystem für Bürger, Nachbarn, Hausbesitzer und Landwirte rund um Sünzhausen und Freising. Während herkömmliche Wetter-Apps oft nur allgemein melden, dass es „regnet“, schaut unser System genau auf die **Besonderheiten unserer Landschaft und Böden**: Wenn im Hügelland starker Regen auf Felder trifft, die kein Wasser mehr aufnehmen können, schießt das Wasser oberflächlich die Hänge hinunter und kann binnen Minuten Keller, Höfe und Straßen überfluten. Genau davor – sowie vor schwerem Hagel und Sturm – warnt diese App rechtzeitig und zuverlässig.

## 2. Wie arbeitet die Künstliche Intelligenz im Hintergrund?
Alle **10 Minuten** führt der Wächter auf dem heimischen Server eine vollständige Sicherheitsprüfung durch. Dabei verlässt sich das System niemals auf nur eine einzige Quelle, sondern prüft drei Ebenen gleichzeitig:
- **Überwachung des gesamten Einzugsgebiets (3-Sektoren-Trichter):** Die KI beobachtet nicht nur Sünzhausen direkt, sondern auch **Sektor West (Viehhausen)** und **Sektor Süd (Gremertshausen)**. Da Unwetter meist aus Westen oder Süden heranziehen und Wasser von höher gelegenen Feldern in unsere Senke läuft, erkennt das System herannahende Regenmassen, bevor sie im Ort ankommen.
- **Vergleich von drei Wettermodellen:** Es werden zeitgleich die Berechnungen des Deutschen Wetterdienstes (**ICON-D2**), des Europäischen Wetterzentrums (**ECMWF**) und des amerikanischen Wetterdienstes (**GFS**) ausgewertet. Zusätzlich fließen die amtlichen Unwetterwarnungen des Deutschen Wetterdienstes für den Landkreis Freising mit ein.
- **Prüfung der Boden-Aufnahmefähigkeit:** Die KI berechnet laufend, wie viel Wasser der Ackerboden aktuell überhaupt noch schlucken kann.

## 3. Nach welchen Regeln entscheidet die KI über Grün, Gelb und Rot?
Damit niemand durch unnötige Fehlalarme abgestumpft wird, unterscheidet die KI genau zwischen normalem Regen und echter Gefahr:
- **Grün (Lage ruhig):** Der Boden ist aufnahmefähig und es sind keine gefährlichen Regenmengen, Sturmböen oder Hagelgewitter im Anmarsch.
- **Gelb (Voralarm / Erhöhte Aufmerksamkeit):** Es ziehen kräftigere Regenfälle (ab 10 Liter pro Quadratmeter in 3 Stunden) oder stürmische Böen (ab 60 km/h) auf, oder der Deutsche Wetterdienst hat eine Warnung herausgegeben. **Besondere KI-Fronten-Erkennung:** Liegt ein Messwert noch knapp unter der Alarmgrenze (zum Beispiel bei 76 % Bodensättigung), sieht die KI aber auf den Wetterkarten, dass in den nächsten 3 bis 6 Stunden oder aus Richtung Viehhausen bereits die nächste Regenfront nachrückt, löst sie vorsorglich schon den **KI-Voralarm (Gelb)** aus.
- **Rot (Akuter Alarm – Flut, Hagel oder Sturm):**
  - *Sturzflut & Hangabfluss (Hauptfokus):* Normalerweise löst Rot bei einem Wolkenbruch ab **20 Litern in einer Stunde** oder **28 Litern in drei Stunden** aus. Ist der Boden jedoch bereits **sehr nass (über 80 % gesättigt)**, durch eine lange Trockenperiode von mindestens 5 Tagen **hart verkrustet (unter 22 % Feuchte)** oder **gefroren (unter 0 °C)**, greift eine automatische Sicherheitsregel (KI-Guardrail): Die KI senkt die Warnschwelle sofort auf **12 Liter pro Stunde** bzw. **18 Liter in drei Stunden**, weil das Wasser auf solchen Böden nicht mehr versickern kann und sofort abfließt.
  - *Hagel & Schwergewitter:* Wird ausgelöst bei sehr hoher Gewitterenergie in der Atmosphäre oder bei einer amtlichen Hagelwarnung.
  - *Sturm & Orkan:* Wird ausgelöst, sobald schwere Sturmböen ab **85 km/h** erwartet werden.

## 4. Transparenz & Meldungs-Archiv
Jede einzelne Entscheidung schreibt die KI in einfachen, für jeden verständlichen Sätzen direkt auf die Startseite der App (*„Aktuelle KI-Entscheidung & Meldungen“*). Dort steht genau, **wann** die Entscheidung getroffen wurde und **welche Messwerte** dazu geführt haben. Sobald eine neue Entscheidung vorliegt, wandert die vorherige Meldung sofort in das **Archiv („Alte Meldungen“)**, wo man sie jederzeit wieder nachlesen kann.

## 5. Schritt-für-Schritt-Anleitung: Telegram-Alarm einrichten (auch für Einsteiger)
Damit Ihr Handy Sie auch dann zuverlässig weckt, wenn der Bildschirm ausgeschaltet ist oder das Handy in der Tasche liegt, nutzt der Unwetter-Wächter den kostenlosen Nachrichtendienst **Telegram**:
1. **App herunterladen:** Öffnen Sie auf Ihrem Smartphone den **App Store** (iPhone) oder den **Google Play Store** (Android). Suchen Sie nach dem Wort **Telegram** (blaues Symbol mit einem weißen Papierflieger) und tippen Sie auf *Installieren*.
2. **Anmelden:** Öffnen Sie Telegram, geben Sie Ihre Handynummer ein und bestätigen Sie den kurzen Zahlencode, den Sie per SMS erhalten. Geben Sie Ihren Vornamen ein – fertig.
3. **Der Warn-Gruppe beitreten:** Tippen Sie auf den Einladungslink unserer Nachbarschafts-Warn-Gruppe (oder suchen Sie unseren Warn-Kanal) und tippen Sie unten auf **Beitreten**. Ab diesem Moment erhalten Sie automatisch alle Warnungen.
4. **Wichtig – Lauten Wecker-Ton einstellen:** Damit Sie einen Flut- oder Sturm-Alarm auch nachts hören, öffnen Sie in Telegram unseren Warn-Chat und tippen Sie ganz oben auf den Namen der Gruppe. Wählen Sie **Mitteilungen → Anpassen** (oder *Ton*). Suchen Sie dort einen **langen, lauten Klingelton** aus und schalten Sie – falls vorhanden – die Option **„Nicht stören ignorieren“** ein. Bei akutem Alarm sendet die KI zusätzlich **dreimal hintereinander** im Abstand von wenigen Sekunden eine Nachricht, damit Ihr Handy wie ein Wecker klingelt.
