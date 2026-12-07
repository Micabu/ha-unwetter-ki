# 🌊 Unwetter-Wächter & Agrar-KI (Freising / Sünzhausen)

Ein intelligentes Frühwarnsystem für **Sturzfluten, Hangabfluss, Hagel, Sturm und Landwirtschaft**, das lokal auf Home Assistant läuft und alle Bürger, Nachbarn und Landwirte über eine **Web-App (PWA)** und **Telegram** schützt.

## 🌟 Was macht diese App besonders?
- **Fokus auf Sturzflut & Hangabfluss:** Erkennt, wenn gesättigte Böden (`>= 80%`), ausgetrocknete/verkrustete Ackerflächen (`<= 22%`) oder gefrorener Boden (`<= 0°C`) auf intensiven Starkregen treffen und Wasser ungebremst von den Feldern ins Tal schießt.
- **3-Sektoren-Trichter-Überwachung:** Prüft nicht nur den eigenen Ort, sondern auch das Einzugsgebiet (Sektor West & Sektor Süd), um heranziehende Regenmassen frühzeitig zu erkennen.
- **KI-Ensemble aus 3 Wettermodellen:** Vergleicht alle 10 Minuten **ICON-D2 (DWD)**, **ECMWF (IFS)** und **GFS (NOAA)** und verbindet sie mit amtlichen **DWD-Unwetterwarnungen**.
- **3-fach-Telegram-Wecker & Sirenen-Warnton:** Alarmiert bei **Flut (Priorität 1)**, **Hagel (Priorität 2)** und **Sturm (Priorität 3)** mit 3 kurzen Wecker-Pings auf Telegram (auch bei gesperrtem Handy) und einem integrierten 2-Ton-Warnton in der Web-App – ganz ohne zusätzliche Zweit-App.
- **Agrar- & Ackerbau-Modul:** Zeigt Boden-Aufnahmefähigkeit, Erosions- & Abspülrisiko, Trockenphasen-Indikator, Spritzwetter, Verdunstung, Taupunkt sowie historische Verläufe (Tag, Woche, Monat, Jahr).
