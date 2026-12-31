"""Baut aus den vorhandenen Dashboards ein neues mit Startseite. Liest nur, ändert kein Dashboard.
Aufruf: python3 zusammen.py <Ordner .storage> <texte.json> <Ausgabedatei>
Ausgabe ist reines ASCII-JSON (= gültiges YAML) zum Einfügen im Raw-Konfigurationseditor."""
import copy, glob, json, os, sys

NEU = "unwetter-zentrale"                       # Adresse des neuen Dashboards
P, W = "sensor.unwetter_ki_sunzhausen_sunzhausen_", "sensor.unwetter_ki_sunzhausen_wachter_ki_"
QUELLEN = {"lage": "lage", "radar": "karte", "verlauf": "verlauf", "garten": "funk-wetterstation", "regen": "regen-live",
           "strassen": "strassenwetter", "ki": "waechter-ki", "lernen": "ki-pruefung", "teilnehmer": "teilnehmer",
           "ideen": "ideenkasten", "usv": "usv", "steuerung": "steuerung", "grenzwerte": "schwellen", "regentest": "regentest"}
EINSTELLBAR = {"garten", "heute", "teilnehmer", "ideen", "steuerung", "grenzwerte"}
VOLL = {"grid_options": {"columns": "full"}}


def ansichten(ordner):
    """Alle Seiten nach Pfad; bei Doppelten gewinnt das Dashboard mit den meisten bekannten Seiten."""
    alle = []
    for f in glob.glob(os.path.join(ordner, "lovelace*")):
        if f.endswith(("_dashboards", "_resources")): continue
        try: daten = json.load(open(f, encoding="utf-8"))["data"]
        except Exception: continue
        v = (daten.get("config") or {}).get("views") or []
        if any(x.get("path") == "start" for x in v): continue   # das neue Dashboard selbst
        name = os.path.basename(f)
        alle.append((sum(x.get("path") in QUELLEN.values() for x in v), "test" not in name, os.path.getmtime(f), name, v))
    seiten = {}
    for *_, name, v in sorted(alle, key=lambda a: a[:3]):
        for x in v:
            if x.get("path"): seiten[x["path"]] = (name, x)
    return {k: seiten[p] for k, p in QUELLEN.items() if p in seiten}


def geh(seite): return {"action": "navigate", "navigation_path": f"/{NEU}/{seite}"}
def titel(abschnitt): return next((c.get("heading", "") for c in abschnitt.get("cards", []) if c.get("type") == "heading"), "")
def rahmen(farbe): return {"style": "ha-card { --ha-tile-info-primary-font-size: 16px; --ha-tile-info-secondary-font-size: 13.5px; background: linear-gradient(145deg, rgba(22,30,48,.94), rgba(10,14,24,.94)); "
                                    f"border: 1px solid {farbe}; border-radius: 16px; }}"}


def leiste(gruppe, seite, T):
    chips = [{"type": "template", "icon": "mdi:" + T["seiten"][p]["ic"], "content": T["seiten"][p]["t"],
              "icon_color": gruppe["c"] if p == seite else "disabled", "tap_action": geh(p),
              **({"card_mod": {"style": f"ha-card {{ --chip-background: {gruppe['c']}40; --chip-border-color: {gruppe['c']}; }}"}} if p == seite else {})}
             for p in gruppe["p"]]
    return {"type": "custom:mushroom-chips-card", "alignment": "start", "chips": chips, **VOLL,
            "card_mod": {"style": "ha-card { --chip-height: 44px; --chip-font-size: 15px; --chip-border-radius: 14px; }"}}


def erklaerung(s):
    z = [f"**Was ist das hier?** {s['um']}", "", "<details><summary><b>Erklärung zeigen</b></summary>", "", "### Das siehst du", ""]
    z += [f"- **{n}:** {w}" for n, w in s["sehen"]] + ["", "### Das kannst du einstellen", ""]
    z += [f"- **{x[0]}** ({x[1]}): {x[2]}" + (f" ⚠️ **{x[3]}**" if len(x) > 3 else "") for x in s["stellen"]] or ["Nichts. Diese Seite ist nur zum Anschauen."]
    return {"type": "markdown", "content": "\n".join(z + ["", "</details>"]), **VOLL, "card_mod": rahmen("rgba(0,229,255,.25)")}


def startseite(T, da):
    ampel = next(c for c in da["lage"][1]["cards"][0]["cards"] if "mushroom-template-card" in c["type"])
    ampel = {**copy.deepcopy(ampel), **VOLL, "tap_action": geh("lage")}
    chips = [copy.deepcopy(c) for c in da["lage"][1]["cards"][0]["cards"] if "mushroom-chips-card" in c["type"]]
    warnung = [copy.deepcopy(c) for c in da["lage"][1]["cards"][0]["cards"] if c["type"] == "markdown"]
    abschnitte = [{"type": "grid", "column_span": 3, "cards": [ampel] + [{**c, **VOLL} for c in chips + warnung]}]
    for g in T["gruppen"]:
        karten = [{"type": "custom:mushroom-template-card", "primary": g["t"], "secondary": g["live"], "icon": "mdi:" + g["ic"],
                   "color": g["c"], "icon_color": g["c"], "tap_action": {"action": "none"}, "multiline_secondary": True, **VOLL,
                   "card_mod": {"style": "ha-card { background: none; border: none; box-shadow: none; --card-primary-font-size: 20px; --ha-tile-info-primary-font-size: 20px; --ha-tile-info-secondary-font-size: 14px; }"}}]
        for p in g["p"]:
            s = T["seiten"][p]
            karten.append({"type": "custom:mushroom-template-card", "primary": s["t"] + (" · einstellbar" if p in EINSTELLBAR else ""),
                           "secondary": s["kurz"], "icon": "mdi:" + s["ic"], "color": g["c"], "icon_color": g["c"],
                           "multiline_secondary": True, "tap_action": geh(p), **VOLL, "card_mod": rahmen(g["c"] + "55")})
        abschnitte.append({"type": "grid", "cards": karten})
    return {"title": "Unwetter-Wächter", "path": "start", "icon": "mdi:home", "type": "sections", "max_columns": 3, "sections": abschnitte}


def unterseiten(T, da):
    v = {k: copy.deepcopy(x[1]) for k, x in da.items()}
    if "garten" in v:                                        # Regenvergleich wandert zu "Regen", Nummern zu "Garten"
        weg = [a for a in v["garten"]["sections"] if titel(a).startswith("Regen")]
        v["garten"]["sections"] = [a for a in v["garten"]["sections"] if a not in weg]
        if "regen" in v:
            nummern = [a for a in v["regen"]["sections"] if titel(a).startswith("Nummern")]
            v["regen"]["sections"] = [a for a in v["regen"]["sections"] if a not in nummern]
            v["garten"]["sections"] += nummern
            for a in weg:
                a["cards"] = [c for c in a["cards"] if c.get("period") != "hour"]
                v["regen"]["sections"].append(a)
            if "regentest" in v:
                v["regen"]["sections"].append({"type": "grid", "column_span": 2, "cards": [{"type": "custom:mushroom-template-card", "primary": "Regenmesser-Test öffnen",
                    "secondary": "Wassertest mit Start und Stopp", "icon": "mdi:test-tube", "color": "cyan", "icon_color": "cyan", "tap_action": geh("regentest"), **VOLL}]})
    if "ki" in v:                                            # Wächter-KI aufteilen: Heute, Archiv, Verlauf -> Heute + Lernen
        ki = v.pop("ki"); teile = ki["sections"]
        archiv = [a for a in teile if titel(a) == "Archiv"]
        verlauf = [a for a in teile if titel(a) == "Verlauf"]
        v["archiv"] = {**ki, "max_columns": 2, "sections": [{**a, "column_span": 2} for a in archiv]}
        for a in verlauf:
            treffer = [c for c in a["cards"] if "Treffsicherheit" in c.get("title", "")]
            a["cards"] = [c for c in a["cards"] if c not in treffer]
            if "lernen" in v and treffer: v["lernen"]["sections"].append({"type": "grid", "column_span": 2, "cards": [{**c, **VOLL} for c in treffer]})
        v["heute"] = {**ki, "max_columns": 2, "sections": [a for a in teile if a not in archiv]}
    for c in v.get("radar", {}).get("cards", []):            # Marke saß 4,5 km daneben (nordöstlich)
        if "center_latitude" in c: c.update(center_latitude=48.388, center_longitude=11.6593, marker_latitude=48.388, marker_longitude=11.6593)
    fertig = []
    for g in T["gruppen"]:
        for p in g["p"]:
            a, s = v[p], T["seiten"][p]
            kopf = ([leiste(g, p, T)] if len(g["p"]) > 1 else []) + [erklaerung(s)]
            if a.get("type") == "sections":
                a["sections"].insert(0, {"type": "grid", "column_span": a.get("max_columns") or 4, "cards": kopf})
            elif a.get("type") == "panel":
                a["cards"] = [{"type": "vertical-stack", "cards": kopf + a["cards"]}]
            else:
                a["cards"][:0] = [{"type": "vertical-stack", "cards": kopf}]
            fertig.append({**a, "title": s["t"], "path": p, "icon": "mdi:" + s["ic"], "subview": True, "back_path": f"/{NEU}/start"})
    if "regentest" in v: fertig.append({**v["regentest"], "subview": True, "back_path": f"/{NEU}/regen"})
    return fertig


def alte_wege(x):
    """Verweise der alten Seiten (z. B. "schwellen") auf die neuen umstellen."""
    neu = {alt: k for k, alt in QUELLEN.items() if k != "ki"} | {"waechter-ki": "heute"}
    if isinstance(x, list): return [alte_wege(y) for y in x]
    if isinstance(x, dict):
        return {k: (f"/{NEU}/{neu[y.split('/')[-1]]}" if k == "navigation_path" and isinstance(y, str) and not y.startswith(f"/{NEU}/") and y.split("/")[-1] in neu
                    else alte_wege(y)) for k, y in x.items()}
    return x


def main(ordner, texte, ziel):
    T, da = json.load(open(texte, encoding="utf-8")), ansichten(ordner)
    gibt = set(da) | ({"heute", "archiv"} if "ki" in da else set())
    fehlt = [p for g in T["gruppen"] for p in g["p"] if p not in gibt]
    if "lage" not in da: sys.exit("Seite 'Lage' nicht gefunden, nichts geschrieben.")
    for g in T["gruppen"]: g["p"] = [p for p in g["p"] if p in gibt]
    T["gruppen"] = [g for g in T["gruppen"] if g["p"]]
    config = alte_wege({"title": "Unwetter-Wächter", "views": [startseite(T, da)] + unterseiten(T, da)})
    with open(ziel, "w", encoding="utf-8") as f: json.dump(config, f, indent=1)
    for k, (name, x) in da.items(): print(f"{k:11} aus {name}")
    print("Fehlt noch:", ", ".join(fehlt) or "nichts")
    print("Fertig:", len(config["views"]), "Seiten,", os.path.getsize(ziel) // 1024, "KB")


if __name__ == "__main__": main(*sys.argv[1:4])
