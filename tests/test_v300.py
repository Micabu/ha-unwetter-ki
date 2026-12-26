"""v3.0.0: Waldbrand-Ring, Regenfaktor, keine Löschung. Offline, nur Sandbox."""
import json, os, unittest
from datetime import datetime, timedelta
from unittest import mock
from test_review_fixes import Basis, CFG_ENTRY, DATEN, STORE, uk
from test_v297 import V297, HEIM
from unwetter_ki import sparten, waechter


class TestV300(Basis):
    def test_waldbrand_ring(self):
        for stufe, pct in ((1, 0), (2, 25), (3, 50), (5, 100)):
            with mock.patch.object(sparten, "waldbrand_stufe", return_value=stufe):
                self.assertEqual(self.lauf()["gefahren_index"]["waldbrand_prozent"], pct)

    def test_regenfaktor_ohne_station_ist_eins(self):
        json.dump({"bias": {m: 1.5 for m in waechter.MODELLE}, "treffer_quote": {}}, open(f"{STORE}/unwetter_ki_mos.json", "w"))
        st = self.lauf(regen=1.0)
        self.assertEqual(set(st["ki_mos"]["bias"].values()), {1.0})
        self.assertEqual(st["forecast_7d"][1]["regen_ki"], 24.0)

    def test_regenfaktor_aus_station(self):
        os.makedirs(DATEN, exist_ok=True)
        json.dump({"gewichte": {m: 33.3 for m in waechter.MODELLE}, "anteil_messung_pct": 34, "regenstunden": 17,
                   "bias": {m: 0.75 for m in waechter.MODELLE}}, open(waechter.GEWICHTE_DATEI, "w"))
        self.assertEqual(self.lauf(regen=1.0)["forecast_7d"][1]["regen_ki"], 18.0)

    def test_alte_daten_bleiben(self):
        alt = (datetime.now() - timedelta(days=900)).strftime("%Y-%m-%dT%H:%M")
        con = sparten._con()
        con.execute("INSERT INTO messung VALUES (?,?,?,?,?)", (alt, 1, 0, 0, 1000)); con.execute("INSERT INTO pegel VALUES (?,?,?)", (alt, "Test", 10)); con.commit()
        waechter.aufraeumen(); sparten.tagesjob()
        self.assertEqual([con.execute(f"SELECT COUNT(*) FROM {t} WHERE zeit = ?", (alt,)).fetchone()[0] for t in ("messung", "pegel")], [1, 1])
        con.close()


class TestMoorboden(V297):
    """Ein Punkt im Moos (0,66 m³/m³) darf Ampel und KI-Risiko nicht hochtreiben; echte Nässe am Ort muss weiter zählen."""
    MOOR = "Fern SO (Eichenried)"

    def welt(self, moor=0.66, **kw):
        basis, (lat, lon) = super().welt(**kw), uk._messpunkte(HEIM, CFG_ENTRY["latitude"], CFG_ENTRY["longitude"])[self.MOOR]
        def get(url, params=None, timeout=None, **k):
            a = basis(url, params=params, timeout=timeout, **k)
            if "open-meteo" in url and ((params or {}).get("latitude"), (params or {}).get("longitude")) == (lat, lon) and "models" not in params:
                for f in ("soil_moisture_0_to_7cm", "soil_moisture_7_to_28cm"): a.json()["hourly"][f] = [moor] * len(a.json()["hourly"]["time"])
            return a
        return get

    def test_moor_zaehlt_wie_heimatpunkt(self):
        st, _ = self.l(boden=0.39)
        self.assertEqual((st["ampel"], st["spitzenwerte_trichter"]["bodensaettigung_prozent"]), ("GRUEN", 80))
        v = st["trichter_vergleich"]
        self.assertEqual([k for k in v if v[k]["moorboden"]], [self.MOOR])
        self.assertLess(st["gefahren_index"]["regen_prozent"], 70)

    def test_moor_bleibt_im_sommer_erkannt(self):
        self.l(boden=0.39); st, _ = self.l(minute=20, boden=0.24, moor=0.44)
        self.assertEqual(st["spitzenwerte_trichter"]["bodensaettigung_prozent"], 30)

    def test_moor_ohne_heimatpunkt_und_im_ersatzbetrieb(self):
        st, _ = self.l(boden=0.39, heim=False); self.assertEqual(st["spitzenwerte_trichter"]["bodensaettigung_prozent"], 80)
        self.l(boden=0.39); st, _ = self.l(minute=20, om=False); self.assertEqual(st["spitzenwerte_trichter"]["bodensaettigung_prozent"], 80)

    def test_echte_naesse_und_regen_zaehlen_weiter(self):
        st, _ = self.l(boden=0.45); self.assertEqual(st["spitzenwerte_trichter"]["bodensaettigung_prozent"], 100)
        st, msg = self.l(minute=20, boden=0.45, regen=15.0); self.assertEqual(st["ampel"], "ROT"); self.assertIn("FLUT", msg.upper())


if __name__ == "__main__":
    unittest.main()
