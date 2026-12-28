"""v3.0.0: Der Wächter prüft nach jedem Lauf, ob die öffentliche Webseite frische Daten zeigt. Offline, nur Sandbox."""
import os, time, unittest
from datetime import datetime
from unittest import mock
import requests
from test_review_fixes import Basis, CFG_ENTRY, Resp, STORE, helpers, make_get, uk

CFG = {**CFG_ENTRY, "github_repo": "Micabu/suenzhausen-wetter", "github_token": "geheim", "ha_notify_service": "notify.x"}
NETZ_WEG = "GitHub ist nicht erreichbar"


class TestWebseite(Basis):
    def setUp(self):
        super().setUp()
        self.t0, self.n, self.urls = time.time(), [], []
        p = mock.patch.object(helpers, "_ha_nachricht", lambda cfg, titel, text, data: self.n.append((titel, text)))
        p.start(); self.addCleanup(p.stop)

    def lauf(self, minute, alter=5, upload="", weg=None):
        """alter = Minuten, die die Webseite hinterherhinkt; weg = 'netz' oder HTTP-Fehler."""
        jetzt = self.t0 + minute * 60
        def get(url, timeout=None, **k):
            self.urls.append(url)
            if weg == "netz": raise requests.ConnectionError("aus")
            if weg: raise_ = mock.Mock(); raise_.raise_for_status.side_effect = requests.HTTPError(str(weg)); return raise_
            return Resp({"timestamp_iso": datetime.fromtimestamp(jetzt - alter * 60).isoformat()})
        with mock.patch("requests.get", side_effect=get), mock.patch.object(helpers.time, "time", lambda: jetzt):
            helpers.pruefe_webseite(CFG, upload)

    def test_frische_seite_ist_still(self):
        for m in range(0, 120, 10): self.lauf(m, alter=25)
        self.assertEqual(self.n, [])
        self.assertTrue(self.urls[0].startswith("https://micabu." + "github.io/suenzhausen-wetter/status.json?t="))

    def test_upload_klemmt(self):
        for m in range(0, 130, 10): self.lauf(m, alter=m, upload="GitHub meldet Fehler 500")
        self.assertEqual(len(self.n), 1, "eine Nachricht, nicht bei jedem Lauf")
        self.assertIn("Fehler 500", self.n[0][1])
        self.lauf(130)
        self.assertEqual(self.n[-1][0], "✅ Webseite wieder aktuell")
        self.lauf(140); self.assertEqual(len(self.n), 2)

    def test_meldung_spaetestens_nach_70_minuten(self):
        for m in range(0, 71, 10): self.lauf(m, alter=m)
        self.assertEqual(len(self.n), 1); self.assertIn("veröffentlicht die Seite nicht", self.n[0][1])

    def test_seite_laedt_nicht(self):
        for m in (0, 10, 20): self.lauf(m, weg=503)
        self.assertEqual(len(self.n), 1); self.assertIn("lädt nicht", self.n[0][1])

    def test_wiederholung_erst_nach_sechs_stunden(self):
        for m in range(0, 7 * 60, 10): self.lauf(m, alter=60 + m)
        self.assertEqual(len(self.n), 2)

    def test_eigenes_internet_weg_meldet_healthchecks(self):
        for m in range(0, 120, 10): self.lauf(m, weg="netz", upload=NETZ_WEG)
        self.assertEqual(self.n, [])

    def test_nach_stromausfall_kein_fehlalarm(self):
        self.lauf(0, alter=60); self.lauf(180, alter=180); self.lauf(190, alter=3)
        self.assertEqual(self.n, [])

    def test_ohne_zugang_keine_pruefung(self):
        self.lauf(0, upload=None)
        self.assertEqual(self.urls, [])

    def test_grund_des_upload_fehlers(self):
        def antwort(code):
            r = requests.Response(); r.status_code = code; r._content = b"{}"; return r
        with mock.patch("requests.get", return_value=Resp({"sha": "1"})):
            with mock.patch("requests.put", return_value=antwort(200)): self.assertEqual(helpers.github_upload(CFG, {}), "")
            with mock.patch("requests.put", return_value=antwort(401)): self.assertIn("Token", helpers.github_upload(CFG, {}))
            with mock.patch("requests.put", side_effect=requests.ConnectionError("x")): self.assertEqual(helpers.github_upload(CFG, {}), NETZ_WEG)
        self.assertIsNone(helpers.github_upload({**CFG, "github_token": ""}, {}))
        self.assertEqual(helpers._webseite_adresse("A/a.github.io"), "https://a." + "github.io/")

    def test_fehler_der_pruefung_stoert_den_waechter_nicht(self):
        with mock.patch("requests.get", side_effect=make_get(st=True)), mock.patch.object(helpers, "pruefe_webseite", side_effect=RuntimeError("x")) as p:
            st = uk._berechne_ki_daten(CFG_ENTRY, self.settings())
        self.assertTrue(p.called); self.assertIn(st["ampel"], ("GRUEN", "GELB", "ROT"))

    def test_fehler_im_strassenwetter_haelt_den_lauf_nicht_auf(self):
        with mock.patch("requests.get", side_effect=make_get(st=True)), mock.patch.object(uk.strasse, "hole", side_effect=KeyError("x")) as h:
            st = uk._berechne_ki_daten(CFG_ENTRY, self.settings())
        self.assertTrue(h.called); self.assertEqual((st["strassen"]["anzahl"], st["strassen"]["hinweis"]), (0, ""))


if __name__ == "__main__":
    unittest.main()
