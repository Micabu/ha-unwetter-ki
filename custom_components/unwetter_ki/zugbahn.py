"""Zugbahn: verfolgt Regenzellen im 5-Minuten-Radar des DWD und rechnet aus, ob und wann sie das Dorf treffen.

Eigene Rechnung: Bewegung jeder Zelle aus den letzten 15 Minuten (Bildvergleich), danach geradlinig weiter.
Zweite Rechnung: die amtliche Radar-Vorschau (RV) des DWD. ROT nur, wenn beide einen Treffer sehen.
Nur numpy. Koordinaten: km, x nach Osten, y nach Norden, Dorf = Bildmitte, Werte in mm/h.

Rückblick Mai bis September 2024 (eigene Rechnung allein): "Treffer" mit mindestens 10 mm in der nächsten Stunde meldet alle 7 Starkregen
ab 15 mm/h, im Mittel 20 Minuten vorher, mit 20 Auslösungen. Ohne die Regenmenge wären es 60 gewesen."""
import json, logging, math, os, sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import numpy as np
import requests
from .const import DATEN_DIR
from .helpers import _atomic_json_write
from .waechter import ARCHIV_DB, BS_RADAR, _radar_matrix

_LOGGER = logging.getLogger(__name__)
TZ = ZoneInfo("Europe/Berlin")
ZUSTAND = os.path.join(DATEN_DIR, "zugbahn.json")

KERN = 15.0             # mm/h: ab hier gilt ein Radarpunkt als Kern einer Zelle
MIN_PUNKTE = 3          # kleinere Flecken sind Störungen
MAX_ZELLEN = 12         # nur die stärksten Zellen rechnen
DORF_KM = 3             # Umkreis, der als Dorf zählt
V_MAX = 8               # km je 5 Minuten (96 km/h)
FEIN = 3                # Unterteilung der Geschwindigkeit (1/3 km je 5 Minuten)
FENSTER = 12            # halbe Kantenlänge des Vergleichsausschnitts in km
TREFFER_KM, TREFFER_MIN, TREFFER_MM = 5.0, 60, 10.0   # ROT: so nah, so bald, so viel Regen in der nächsten Stunde
DWD_MM = 5.0                                          # DWD-Vorschau bestätigt ab dieser Menge (sie glättet Spitzen)
VORWARN_KM, VORWARN_MIN, VORWARN_ZELLE = 10.0, 90, 50.0   # ORANGE: starke Zelle (mm/h) kommt in die Nähe
GETROFFEN_MM = 5.0      # ab dieser Menge gilt das Dorf als getroffen
RUHE_BILDER = 4         # so viele Bilder ohne Gefahr, dann ist die Vorwarnung zu Ende
UMKREIS_KM = 85
KLEIN_KM = 12           # Ausschnitt der DWD-Vorschau, wenn nur gewöhnlicher Regen zu vergleichen ist
ALT_MIN = 25            # ältere Radarbilder gelten als Ausfall
RICHTUNG = ("Norden", "Nordosten", "Osten", "Südosten", "Süden", "Südwesten", "Westen", "Nordwesten")


def richtung(x, y):
    return RICHTUNG[round(math.degrees(math.atan2(x, y)) % 360 / 45) % 8]


def zellen(feld, grenze=KERN):
    """Zusammenhängende Kerne (8er-Nachbarschaft) als Punktlisten, stärkste zuerst."""
    rest, out = set(zip(*(i.tolist() for i in np.nonzero(feld >= grenze)))), []
    while rest:
        stapel, teil = [rest.pop()], []
        while stapel:
            j, i = stapel.pop(); teil.append((j, i))
            for q in ((j + a, i + b) for a in (-1, 0, 1) for b in (-1, 0, 1)):
                if q in rest:
                    rest.remove(q); stapel.append(q)
        if len(teil) >= MIN_PUNKTE:
            out.append(np.array(teil))
    return sorted(out, key=lambda p: -float(feld[p[:, 0], p[:, 1]].sum()))[:MAX_ZELLEN]


def _aehnlichkeit(vorlage, f_alt, f_alt2, form):
    """Ähnlichkeit (0..1) der Vorlage mit einem älteren Bild für jede Verschiebung, per FFT."""
    f_v, f_m = np.fft.rfft2(vorlage, form), np.fft.rfft2((vorlage > 0).astype(float), form)
    kreuz = np.fft.irfft2(f_alt * np.conj(f_v), form)
    energie = np.fft.irfft2(f_alt2 * np.conj(f_m), form)
    return kreuz / np.sqrt(np.maximum(energie, 1e-6) * float((vorlage ** 2).sum()) + 1e-3)


def bewegungen(bilder, kerne, stuetze=0.5):
    """Bewegung (vx, vy) in km je 5 Minuten für jede Zelle, dazu die des ganzen Bildes. bilder: neuestes zuletzt, je 5 Minuten Abstand, None = fehlt."""
    logs = [None if b is None else np.log1p(np.where(b >= 1.0, b, 0.0)) for b in bilder]
    jetzt, v = logs[-1], np.arange(-V_MAX * FEIN, V_MAX * FEIN + 1) / FEIN
    h, b = jetzt.shape
    form = tuple((n + V_MAX * 3 + 23) // 16 * 16 for n in (h, b))
    alt = [(k, np.fft.rfft2(m, form), np.fft.rfft2(m ** 2, form)) for k, m in ((k, logs[-1 - k]) for k in (1, 2, 3) if len(logs) > k) if m is not None and m.any()]
    if not alt:
        return [None] * len(kerne), None

    def flaeche(vorlage):
        s = np.zeros((v.size, v.size))
        for k, f1, f2 in alt:
            a, d = _aehnlichkeit(vorlage, f1, f2, form), np.rint(-k * v).astype(int)
            s += a[np.ix_(d, d)]
        return s / len(alt)

    def spitze(s):  # Mittel der fast gleich guten Lösungen: genauer als ein Gitterpunkt
        j, i = np.nonzero(s >= s.max() - 0.02)
        sj, si = np.unravel_index(s.argmax(), s.shape)
        n = np.hypot(j - sj, i - si) <= 3
        return float(v[i[n]].mean()), float(v[j[n]].mean())
    if not jetzt.any():
        return [], None
    gesamt, out = flaeche(jetzt), []
    for p in kerne:
        cj, ci = p.mean(0).round().astype(int)
        maske = np.zeros_like(jetzt)
        maske[max(0, cj - FENSTER):cj + FENSTER + 1, max(0, ci - FENSTER):ci + FENSTER + 1] = 1
        out.append(spitze(flaeche(jetzt * maske) + stuetze * gesamt))
    return out, spitze(gesamt)


def vorbeizug(px, py, vx, vy, minuten):
    """Kleinster Abstand der Zellpunkte zum Dorf in den nächsten Minuten und wann (Minuten)."""
    v2 = vx * vx + vy * vy
    t = np.zeros_like(px, dtype=float) if v2 < 1e-6 else np.clip(-(px * vx + py * vy) / v2, 0, minuten / 5)
    d = np.hypot(px + vx * t, py + vy * t)
    k = int(d.argmin())
    return float(d[k]), float(t[k] * 5)


def regensumme(feld, vx, vy, minuten=60, umkreis=DORF_KM, art=np.max):
    """Regen in mm, den das Feld beim geradlinigen Weiterziehen in den nächsten Minuten im Dorf bringt (stärkster Punkt oder Mittel)."""
    h, b = feld.shape
    dy, dx = np.mgrid[-umkreis:umkreis + 1, -umkreis:umkreis + 1]
    kreis = np.hypot(dx, dy) <= umkreis
    dy, dx = dy[kreis], dx[kreis]
    summe = np.zeros(dy.size)
    for k in range(1, minuten // 5 + 1):
        j, i = np.rint(h // 2 + dy - k * vy).astype(int), np.rint(b // 2 + dx - k * vx).astype(int)
        ok = (j >= 0) & (j < h) & (i >= 0) & (i < b)
        summe[ok] += feld[j[ok], i[ok]] / 12
    return float(art(summe))


def verfolge(bilder, minuten=VORWARN_MIN):
    """Alle Zellen mit Bewegung, kleinstem Abstand, Ankunft und Regensumme; dazu die Regensumme aus der Bewegung des ganzen Bildes."""
    feld = bilder[-1]
    mj, mi, out = feld.shape[0] // 2, feld.shape[1] // 2, []
    kerne = zellen(feld)
    einzeln, gesamt = bewegungen(bilder, kerne)
    for p, bew in zip(kerne, einzeln):
        if bew is None:
            continue
        y, x = p[:, 0] - mj, p[:, 1] - mi
        d, t = vorbeizug(x, y, *bew, minuten)
        out.append({"x": float(x.mean()), "y": float(y.mean()), "abstand_km": float(np.hypot(x, y).min()), "mm_h": float(feld[p[:, 0], p[:, 1]].max()),
                    "vx": bew[0], "vy": bew[1], "naechster_km": d, "ankunft_min": t, "summe_mm": regensumme(feld, *bew)})
    return out, None if gesamt is None else regensumme(feld, *gesamt, art=np.mean)


def _kreis(feld, km=DORF_KM):
    h, b = feld.shape
    y, x = np.mgrid[-(h // 2):h - h // 2, -(b // 2):b - b // 2]
    return feld[np.hypot(x, y) <= km]


def dwd_vorschau(kuenftig):
    """Amtliche Vorschau auswerten. kuenftig: [(Minuten ab jetzt, Feld)]. None, wenn sie fehlt."""
    if not kuenftig:
        return None
    km, wann, summe = None, None, 0.0
    for minuten, feld in kuenftig:
        if minuten <= 60:
            summe = summe + _kreis(feld) / 12
        if minuten > VORWARN_MIN:
            continue
        for p in zellen(feld):
            d = float(np.hypot(p[:, 0] - feld.shape[0] // 2, p[:, 1] - feld.shape[1] // 2).min())
            if km is None or d < km - 0.5:
                km, wann = d, minuten
    return {"naechster_km": None if km is None else round(km, 1), "ankunft_min": wann, "summe_mm": round(float(np.max(summe)), 1), "mittel_mm": round(float(np.mean(summe)), 2)}


def einstufen(zugliste, dwd, vorher_treffer=False):
    """(Stufe, maßgebliche Zelle, eigener Treffer). Ohne DWD-Vorschau muss der Treffer zwei Bilder nacheinander bestehen."""
    treffer = [z for z in zugliste if z["naechster_km"] <= TREFFER_KM and z["ankunft_min"] <= TREFFER_MIN and z["summe_mm"] >= TREFFER_MM]
    nah = [z for z in zugliste if z["naechster_km"] <= VORWARN_KM and z["mm_h"] >= VORWARN_ZELLE]
    dwd_da = bool(dwd) and dwd["naechster_km"] is not None and dwd["naechster_km"] <= TREFFER_KM and dwd["ankunft_min"] <= TREFFER_MIN
    zelle = max(treffer, key=lambda z: z["summe_mm"]) if treffer else min(nah or zugliste, key=lambda z: z["naechster_km"], default=None)
    if treffer and (dwd_da and dwd["summe_mm"] >= DWD_MM if dwd else vorher_treffer):
        return "ROT", zelle, True
    if treffer or nah or (dwd_da and dwd["summe_mm"] >= TREFFER_MM):
        return "ORANGE", zelle, bool(treffer)
    return "KEINE", zelle, False


def _uhr(ts):
    return ts.astimezone(TZ).strftime("%H:%M")


def lagetext(stufe, z, dwd, ts, regen=0.0):
    """Ein Satz für Alarm und Anzeige. Zeiten sind Schätzungen, deshalb auf 5 Minuten gerundet."""
    if stufe == "KEINE":
        art = "leicht" if regen < 2.5 else "mäßig" if regen < 10 else "kräftig"
        return "Keine starke Regenzelle auf dem Weg zum Dorf." + (f" Im Dorf regnet es {art} (bis {f'{regen:.1f}'.replace('.', ',')} mm/h)." if regen >= 0.1 else "")
    if z is None or stufe == "ORANGE" and z["naechster_km"] > VORWARN_KM:
        return f"Laut DWD-Radarvorschau erreicht Starkregen in etwa {dwd['ankunft_min']} Minuten das Dorf."
    wo = f"{z['abstand_km']:.0f} km im {richtung(z['x'], z['y'])}"
    an = ts + timedelta(minutes=z["ankunft_min"])
    an -= timedelta(minutes=an.minute % 5)
    kopf = f"Starke Regenzelle (bis {z['mm_h']:.0f} mm/h) {wo}" if z["abstand_km"] > DORF_KM else f"Starke Regenzelle (bis {z['mm_h']:.0f} mm/h) über dem Dorf"
    if z["abstand_km"] <= DORF_KM:
        return f"{kopf}. Erwartet werden etwa {z['summe_mm']:.0f} mm in der nächsten Stunde."
    wann = f"Ankunft etwa {_uhr(an)} Uhr (in rund {max(5, 5 * round(z['ankunft_min'] / 5))} Minuten)"
    if stufe == "ROT" or z["summe_mm"] >= TREFFER_MM:
        return f"{kopf} zieht auf das Dorf zu. {wann}, erwartet werden etwa {z['summe_mm']:.0f} mm in der nächsten Stunde."
    if z["naechster_km"] <= TREFFER_KM:
        return f"{kopf} streift voraussichtlich das Dorf. {wann}, erwartet werden etwa {z['summe_mm']:.0f} mm."
    return f"{kopf} zieht in unsere Richtung, nach jetziger Rechnung mit etwa {z['naechster_km']:.0f} km Abstand vorbei. {wann.replace('Ankunft', 'Am nächsten ist sie')}."


def _schluss(a):
    """Meldung, wenn die Gefahr vorbei ist: durchgezogen, vorbeigezogen oder aufgelöst."""
    mm, d = float(np.max(a["regen"])), a.get("min_km")
    if mm >= GETROFFEN_MM:
        return "getroffen", f"Die Regenzelle ist durchgezogen. Im Dorf fielen laut Radar etwa {mm:.0f} mm."
    if d is not None and d <= DORF_KM:
        return "gestreift", f"Die Regenzelle hat das Dorf um {a['min_zeit']} Uhr nur gestreift (etwa {mm:.0f} mm). Die Vorwarnung ist aufgehoben."
    if d is not None and d <= 20:
        return "vorbei", f"Die Regenzelle (bis {a['mm_h']:.0f} mm/h) ist um {a['min_zeit']} Uhr etwa {d:.0f} km im {a['min_richtung']} vorbeigezogen. Die Vorwarnung ist aufgehoben."
    return "aufgeloest", "Die Regenzelle hat sich abgeschwächt oder die Richtung geändert. Die Vorwarnung ist aufgehoben."


def schritt(zustand, ts, bilder, kuenftig=None, aktuell=True):
    """Ein Radarbild auswerten und den Zustand fortschreiben. bilder: 4 Felder im Abstand von 5 Minuten, neuestes zuletzt.
    aktuell=False: nachgeholtes älteres Bild, dazu gibt es keine DWD-Vorschau mehr (zählt dann nicht als ROT)."""
    liste, gesamt_mm = verfolge(bilder)
    dwd, feld = dwd_vorschau(kuenftig), bilder[-1]
    stufe, z, treffer = einstufen(liste, dwd, bool(zustand.get("treffer")) and aktuell)
    dorf, a = _kreis(feld) / 12, zustand.get("aktiv")
    zustand["treffer"] = treffer
    if stufe != "KEINE":
        a = a or {"beginn": ts.isoformat(), "stufe": stufe, "mm_h": 0.0, "regen": [0.0] * dorf.size, "ruhe": 0}
        a.update(ruhe=0, mm_h=max(a["mm_h"], z["mm_h"] if z else 0.0), stufe="ROT" if "ROT" in (stufe, a["stufe"]) else "ORANGE")
    elif a:
        a["ruhe"] += 1
    if a:
        a["regen"] = [round(x, 2) for x in (np.asarray(a["regen"]) + dorf).tolist()]
        for p in zellen(feld):
            y, x = p[:, 0] - feld.shape[0] // 2, p[:, 1] - feld.shape[1] // 2
            k = int(np.hypot(x, y).argmin()); d = float(np.hypot(x[k], y[k]))
            if d < a.get("min_km", 1e9):
                a.update(min_km=round(d, 1), min_zeit=_uhr(ts), min_richtung=richtung(x[k], y[k]))
        if a["ruhe"] >= RUHE_BILDER:
            art, text = _schluss(a)
            zustand["beendet"] = {"id": a["beginn"], "zeit": ts.isoformat(), "art": art, "text": text, "stufe": a["stufe"]}
            a = None
    zustand["aktiv"] = a
    r = lambda v, n=1: None if v is None else round(v, n)
    eigen = {} if z is None else {"abstand_km": r(z["abstand_km"]), "naechster_km": r(z["naechster_km"]), "ankunft_min": round(z["ankunft_min"]), "mm_h": r(z["mm_h"]),
                                  "summe_mm": r(z["summe_mm"]), "richtung": richtung(z["x"], z["y"]), "tempo_kmh": round(math.hypot(z["vx"], z["vy"]) * 12)}
    return {"stufe": stufe, "text": lagetext(stufe, z, dwd, ts, float(dorf.max()) * 12), "stand": ts.isoformat(), "zellen": len(liste), "eigen": eigen, "dwd": dwd or {},
            "regen_eigen_60min_mm": r(gesamt_mm, 2), "regen_jetzt_mm_h": r(float(dorf.mean()) * 12, 2)}


# ---------------------------------------------------------------- Abruf, Zustand, Archiv
def _hole(lat, lon, von, bis, umkreis=UMKREIS_KM, nur_gemessen=False):
    """Radarfelder über Bright Sky, auf das Dorf zentriert und nach Norden gedreht: {Zeit: mm/h}.
    Ist das neueste Bild noch nicht da, steht an seiner Stelle schon die Vorhersage (Quelle mit älterer Zeit). nur_gemessen lässt sie weg."""
    f = "%Y-%m-%dT%H:%M:%SZ"
    r = requests.get(BS_RADAR, params={"lat": lat, "lon": lon, "distance": (umkreis + 3) * 1000, "date": von.strftime(f), "last_date": bis.strftime(f), "format": "compressed"}, timeout=20)
    r.raise_for_status()
    j = r.json()
    bb, pos, out = j["bbox"], j["latlon_position"], {}
    h, b = bb[2] - bb[0] + 1, bb[3] - bb[1] + 1
    zy, zx = int(pos["y"]), int(pos["x"])
    k = min(umkreis, zy, zx, h - 1 - zy, b - 1 - zx)
    if k < min(20, umkreis):
        raise ValueError(f"Dorf liegt nicht in der Bildmitte: {pos} {bb}")
    for rec in j.get("radar") or []:
        zeit = datetime.fromisoformat(str(rec["timestamp"]).replace("Z", "+00:00"))
        quelle = str(rec.get("source") or "").rsplit("::", 1)[-1]
        if nur_gemessen and quelle and datetime.fromisoformat(quelle.replace("Z", "+00:00")) != zeit:
            continue
        m = _radar_matrix(rec, h, b)
        if m is None:
            continue
        m = np.where(m > 6000, 0.0, m)[zy - k:zy + k + 1, zx - k:zx + k + 1][::-1] * 0.12   # Fehlwerte weg, 0,01 mm je 5 min -> mm/h
        out[zeit] = m
    return out


def _archiviere(zeilen):
    if not zeilen:
        return
    con = sqlite3.connect(ARCHIV_DB, timeout=20)
    try:
        con.execute("""CREATE TABLE IF NOT EXISTS zugbahn_gemessen (zeit TEXT PRIMARY KEY, stufe TEXT, zellen INTEGER, abstand REAL, naechster REAL, ankunft REAL, mm_h REAL,
                       summe REAL, dwd_km REAL, dwd_min REAL, dwd_mm REAL, eigen_mm REAL, regen_jetzt REAL, ende TEXT, dwd_mittel REAL)""")
        con.executemany("INSERT OR REPLACE INTO zugbahn_gemessen VALUES (" + ",".join("?" * 15) + ")", [
            (e["stand"][:16], e["stufe"], e["zellen"], *(e["eigen"].get(k) for k in ("abstand_km", "naechster_km", "ankunft_min", "mm_h", "summe_mm")),
             *(e["dwd"].get(k) for k in ("naechster_km", "ankunft_min", "summe_mm")), e["regen_eigen_60min_mm"], e["regen_jetzt_mm_h"], ende, e["dwd"].get("mittel_mm")) for e, ende in zeilen])
        con.commit()
    finally:
        con.close()


def lauf(lat, lon, hoechstalter_s=0, jetzt=None):
    """Neue Radarbilder holen, auswerten, archivieren. Ist das letzte Ergebnis jünger als hoechstalter_s, wird es wiederverwendet.
    Fehler lösen nie einen Alarm aus und halten nichts auf: dann Stufe UNBEKANNT."""
    jetzt = jetzt or datetime.now(timezone.utc)
    try:
        with open(ZUSTAND, encoding="utf-8") as f:
            zu = json.load(f)
    except Exception:
        zu = {}
    alt = zu.get("ergebnis")
    if alt and hoechstalter_s and 0 <= (jetzt - datetime.fromisoformat(zu["gerechnet"])).total_seconds() <= hoechstalter_s:
        return alt
    try:
        ab = datetime.fromisoformat(zu["stand"]) if zu.get("stand") else jetzt - timedelta(minutes=15)
        luecke = jetzt - ab > timedelta(minutes=45)
        if luecke:  # nach einer Pause nicht an einer alten Zelle weiterrechnen
            ab = jetzt - timedelta(minutes=15); zu.pop("aktiv", None); zu.pop("treffer", None)
        bilder = {t: m for t, m in _hole(lat, lon, ab - timedelta(minutes=16), jetzt, nur_gemessen=True).items() if t <= jetzt}
        if not bilder or jetzt - max(bilder) > timedelta(minutes=ALT_MIN):
            raise ValueError("kein aktuelles Radarbild")
        neu, zeilen, erg = sorted(t for t in bilder if t > ab), [], alt
        for t in neu:
            reihe, letztes = [bilder.get(t - timedelta(minutes=5 * k)) for k in (3, 2, 1, 0)], t == neu[-1]
            kuenftig = None
            if letztes and (reihe[-1] >= 1.0).any():  # Vorschau nur laden, wenn es etwas zu prüfen gibt; ohne starke Zelle genügt das Dorf
                try:
                    kuenftig = [((z - t).total_seconds() / 60, m) for z, m in sorted(_hole(lat, lon, t + timedelta(minutes=5), t + timedelta(minutes=VORWARN_MIN), UMKREIS_KM if zellen(reihe[-1]) else KLEIN_KM).items()) if z > t]
                except Exception as err:
                    _LOGGER.warning("Zugbahn: DWD-Vorschau fehlt (%s)", err)
            vorher = (zu.get("beendet") or {}).get("id")
            erg = schritt(zu, t, reihe, kuenftig, letztes)
            ende = zu.get("beendet") or {}
            zeilen.append((erg, ende["art"] if ende.get("id") != vorher else ""))
        if erg is None:
            raise ValueError("kein neues Radarbild")
        erg = {**erg, "beendet": zu.get("beendet") or {}, "aktiv_seit": (zu.get("aktiv") or {}).get("beginn")}
        zu.update(stand=max(bilder).isoformat(), gerechnet=jetzt.isoformat(), ergebnis=erg)
        os.makedirs(DATEN_DIR, exist_ok=True)
        _atomic_json_write(ZUSTAND, zu)
        try:
            _archiviere(zeilen)
        except Exception as err:
            _LOGGER.error("Zugbahn-Archiv: %s", err)
        return erg
    except Exception as err:
        _LOGGER.warning("Zugbahn: %s", err)
        return {"stufe": "UNBEKANNT", "text": "Zugbahn gerade nicht berechenbar, das Radar fehlt.", "eigen": {}, "dwd": {}, "zellen": 0, "stand": zu.get("stand"), "beendet": {}}
