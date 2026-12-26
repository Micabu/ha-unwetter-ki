"""v3.0.0: Waldbrand-Ring, Regenfaktor, keine Löschung. Offline, nur Sandbox."""
import json, os, unittest
from datetime import datetime, timedelta
from unittest import mock
from test_review_fixes import Basis, DATEN, STORE, uk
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


if __name__ == "__main__":
    unittest.main()
