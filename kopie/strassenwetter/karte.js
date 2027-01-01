/* Zwei Karten für das Home-Assistant-Dashboard "Straßenwetter": Zustand der Datenpakete und Landkarte der Messstellen. */
const ORDNER = new URL(".", import.meta.url).href;
const zahl = (v, einheit) => (v === null || v === undefined ? null : `${String(v).replace(".", ",")} ${einheit}`);
const el = (tag, eigenschaften = {}, ...kinder) => {
  const e = Object.assign(document.createElement(tag), eigenschaften);
  e.append(...kinder);
  return e;
};

/* Punkt: frisch geladen kräftig grün, verblasst bis zur nächsten Abfrage, rot bei Fehler oder Verspätung */
class StrassenwetterStatus extends HTMLElement {
  setConfig(config) {
    this.takt = (config.takt_minuten || 5) * 60;
    if (this.shadowRoot) return;
    this.zuletzt = null;
    this.attachShadow({ mode: "open" });
    this.shadowRoot.append(
      el("style", { textContent: `
        ha-card{padding:16px} h2{font-size:1.25rem;font-weight:500;margin:0 0 8px} p{margin:8px 0;color:var(--secondary-text-color)}
        .zeile{display:flex;align-items:center;gap:12px;padding:10px 0;border-bottom:1px solid var(--divider-color)}
        .zeile b{flex:1;font-weight:500} .punkt{width:16px;height:16px;border-radius:50%;flex:none;transition:opacity 1s,background .3s}
        .gut{background:#2ecc40;box-shadow:0 0 10px #2ecc40} .fehler{background:#ff3b30;box-shadow:0 0 10px #ff3b30}` }),
      (this.karte = el("ha-card"))
    );
    this.zeilen = [["autobahn", "Autobahnen"], ["strasse", "Übrige Straßen"]].map(([id, name]) => {
      const punkt = el("span", { className: "punkt" }), text = el("span");
      return { id, punkt, text, zeile: el("div", { className: "zeile" }, punkt, el("b", { textContent: name }), text) };
    });
    this.zeit = el("p");
    this.karte.append(el("h2", { textContent: "So kommen die Werte" }),
      el("p", { textContent: "Der Deutsche Wetterdienst liefert die Stationen in zwei Paketen, nicht einzeln." }),
      ...this.zeilen.map((z) => z.zeile), this.zeit,
      el("p", { textContent: "Abfrage alle 5 Minuten, neue Messwerte etwa alle 15 Minuten. Der Punkt verblasst bis zur nächsten Abfrage. Rot heißt: nicht geladen oder überfällig." }));
  }
  set hass(hass) {
    this.abruf = hass.states["sensor.strassenwetter_abruf"];
    this.stationen = hass.states["sensor.strassenwetter_stationen"]?.attributes.stationen || [];
    const stand = this.abruf?.state;
    if (stand !== this.zuletzt) {
      // Neuer Stand während die Seite offen ist: eigene Uhr zählt, damit eine falsch gehende PC-Uhr nicht stört
      this.geladen = this.zuletzt ? Date.now() : Date.parse(stand);
      this.zuletzt = stand;
    }
    this.male();
  }
  connectedCallback() { this.uhr = setInterval(() => this.male(), 5000); }
  disconnectedCallback() { clearInterval(this.uhr); }
  male() {
    if (!this.zeilen) return;
    const alter = Math.max(0, (Date.now() - this.geladen) / 1000), puenktlich = alter <= this.takt + 45;
    for (const z of this.zeilen) {
      const anzahl = this.stationen.filter((s) => s.paket === z.id).length, gut = puenktlich && anzahl > 0;
      z.punkt.className = `punkt ${gut ? "gut" : "fehler"}`;
      z.punkt.style.opacity = gut ? Math.max(0.15, 1 - 0.85 * (alter / this.takt)) : 1;
      z.text.textContent = gut ? `${anzahl} Stationen` : anzahl > 0 ? "überfällig" : "nicht geladen";
    }
    const uhrzeit = (t) => new Date(t).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
    const gemessen = this.stationen.map((s) => s.zeit).sort().pop();
    this.zeit.textContent = (this.geladen ? `Abgefragt: ${uhrzeit(this.geladen)} Uhr` : "Noch nicht abgefragt") + (gemessen ? ` · Gemessen: ${gemessen.slice(11)} Uhr` : "");
  }
  getCardSize() { return 4; }
  getGridOptions() { return { columns: "full" }; }
}

let leafletGeladen;
const ladeLeaflet = () => (leafletGeladen ||= new Promise((ok, fehler) => {
  if (window.L?.map) return ok(window.L);
  document.head.append(el("script", { src: `${ORDNER}leaflet.js`, onload: () => ok(window.L), onerror: fehler }));
}));

class StrassenwetterKarte extends HTMLElement {
  setConfig(config) {
    this.config = { latitude: 48.388, longitude: 11.6593, hoehe: 640, ...config };
    if (this.shadowRoot) return;
    this.attachShadow({ mode: "open" });
    this.punkte = new Map();
    this.shadowRoot.append(
      el("link", { rel: "stylesheet", href: `${ORDNER}leaflet.css` }),
      el("style", { textContent: `
        ha-card{overflow:hidden} #karte{height:${Number(this.config.hoehe)}px;max-height:80vh;background:var(--card-background-color);z-index:0}
        .dunkel .leaflet-tile-pane{filter:invert(1) hue-rotate(180deg) brightness(.9) contrast(.85)}
        .leaflet-tooltip{font:14px/1.5 var(--paper-font-body1_-_font-family,Roboto,sans-serif);padding:10px 12px;border-radius:10px;background:var(--card-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color);white-space:nowrap}
        .leaflet-tooltip:before{display:none} .leaflet-tooltip b{font-size:16px} .ort{opacity:.75}
        .wert{display:flex;justify-content:space-between;gap:20px}
        .legende{display:flex;flex-wrap:wrap;gap:6px 18px;padding:10px 16px;font-size:14px;color:var(--secondary-text-color)}
        .legende i{display:inline-block;width:11px;height:11px;border-radius:50%;margin-right:6px}` }),
      el("ha-card", {}, (this.feld = el("div", { id: "karte" })), el("div", { className: "legende" },
        ...[["#2ecc40", "trocken"], ["#1e90ff", "Regen"], ["#ff9500", "Böen ab 50 km/h"], ["#8e8e93", "misst weder Regen noch Wind"], ["#ff2d95", "Sünzhausen"]]
          .map(([farbe, text]) => { const i = el("i"); i.style.background = farbe; return el("span", {}, i, text); }))));
    ladeLeaflet().then((L) => this.starte(L)).catch(() => { this.feld.textContent = "Die Landkarte konnte nicht geladen werden."; });
  }
  starte(L) {
    this.L = L;
    const mitte = [this.config.latitude, this.config.longitude];
    this.map = L.map(this.feld, { scrollWheelZoom: false }).setView(mitte, 11);
    L.tileLayer("https://sgx." + "geodatenzentrum.de/wmts_basemapde/tile/1.0.0/de_basemapde_web_raster_grau/default/GLOBAL_WEBMERCATOR/{z}/{y}/{x}.png", { maxZoom: 18, attribution: "© GeoBasis-DE / BKG (2026) CC BY 4.0, Messwerte: Deutscher Wetterdienst" }).addTo(this.map);
    L.circle(mitte, { radius: 15000, color: "#8e8e93", weight: 1, dashArray: "6 6", fill: false, interactive: false }).addTo(this.map);
    L.circleMarker(mitte, { radius: 7, color: "#fff", weight: 2, fillColor: "#ff2d95", fillOpacity: 1 }).bindTooltip("Sünzhausen").addTo(this.map);
    // Ausschnitt erst wählen, wenn die Karte sichtbar ist: ohne Breite würde Leaflet die ganze Welt zeigen
    this.beobachter = new ResizeObserver(() => {
      this.map.invalidateSize();
      if (this.eingepasst || this.feld.clientWidth < 50 || this.feld.clientHeight < 50) return;
      this.eingepasst = true;
      this.map.fitBounds(L.latLng(mitte).toBounds(31000), { animate: false });
    });
    this.beobachter.observe(this.feld);
    if (this.stationen) this.male();
  }
  set hass(hass) {
    this.feld.classList.toggle("dunkel", !!hass.themes?.darkMode);
    const neu = hass.states["sensor.strassenwetter_stationen"]?.attributes.stationen || [];
    if (neu === this.stationen) return;
    this.stationen = neu;
    if (this.map) this.male();
  }
  male() {
    const da = new Set();
    for (const s of this.stationen) {
      if (typeof s.lat !== "number" || typeof s.lon !== "number") continue;
      da.add(s.id);
      let p = this.punkte.get(s.id);
      if (!p) {
        p = this.L.circleMarker([s.lat, s.lon], { radius: 7, color: "#fff", weight: 1.5, fillOpacity: 1 }).bindTooltip("", { sticky: false, direction: "auto", offset: [10, 0], opacity: 1 }).addTo(this.map);
        p.on("click", () => p.openTooltip());                                  // Handy: antippen statt darüberfahren
        this.punkte.set(s.id, p);
      }
      const farbe = s.boeen_kmh >= 50 ? "#ff9500" : s.regen_mm_h > 0 ? "#1e90ff" : s.regen_mm_h === null && s.boeen_kmh === null ? "#8e8e93" : "#2ecc40";
      p.setStyle({ fillColor: farbe });
      p.setTooltipContent(this.text(s));
    }
    for (const [id, p] of this.punkte) if (!da.has(id)) { p.remove(); this.punkte.delete(id); }
  }
  text(s) {
    const werte = [["Regen", zahl(s.regen_mm_h, "mm/h")], ["Böen", zahl(s.boeen_kmh, "km/h")], ["Wind", zahl(s.wind_kmh, "km/h")], ["Luft", zahl(s.luft_c, "°C")], ["Luftfeuchte", zahl(s.feuchte, "%")], ["Taupunkt", zahl(s.taupunkt_c, "°C")],
      ["Straße", zahl(s.fahrbahn_c, "°C")], ["Fahrbahn", s.zustand], ["Wasserfilm", zahl(s.wasserfilm_mm, "mm")], ["Boden 5 cm", zahl(s.untergrund_c, "°C")],
      ["Boden tief", zahl(s.untergrund_tief_c, "°C")], ["Niederschlag", s.niederschlag], ["Sicht", zahl(s.sicht_m, "m")]].filter((w) => w[1]);
    const ort = [s.strasse, `${String(s.km).replace(".", ",")} km entfernt`, s.hoehe_m === null ? "" : `${s.hoehe_m} m hoch`].filter(Boolean).join(" · ");
    return el("div", {}, el("b", { textContent: s.name }), el("div", { className: "ort", textContent: ort }),
      el("div", { className: "ort", textContent: `Standort: ${s.lat.toFixed(4)}, ${s.lon.toFixed(4)}` }),
      ...(werte.length ? werte.map(([n, w]) => el("div", { className: "wert" }, el("span", { textContent: n }), el("b", { textContent: w }))) : [el("div", { textContent: "Gerade keine Werte" })]),
      el("div", { className: "ort", textContent: `Gemessen um ${s.zeit.slice(11)} Uhr` }));
  }
  disconnectedCallback() { this.beobachter?.disconnect(); }
  connectedCallback() { if (this.map) { this.beobachter.observe(this.feld); this.map.invalidateSize(); } }
  getCardSize() { return 12; }
  getGridOptions() { return { columns: "full" }; }
}

for (const [name, klasse, titel] of [["strassenwetter-status", StrassenwetterStatus, "Straßenwetter Zustand"], ["strassenwetter-karte", StrassenwetterKarte, "Straßenwetter Landkarte"]]) {
  if (customElements.get(name)) continue;
  customElements.define(name, klasse);
  (window.customCards ||= []).push({ type: name, name: titel });
}
