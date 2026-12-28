"""Tests sans Internet : un petit serveur local joue le rôle des médias."""
import json
import shutil
import threading
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np
import pytest
import yaml

from veille import __main__ as cli, collecte, fiabilite, notif, rapport, regroupement
from veille.modeles import Article, EtatSource, Evenement

RACINE = Path(__file__).resolve().parent.parent
CFG = yaml.safe_load((RACINE / "config/reglages.yaml").read_text(encoding="utf-8"))
MAINTENANT = datetime.now(timezone.utc)


def rss(articles):
    corps = "".join(
        f"<item><title><![CDATA[{t}]]></title><link>{l}</link><description><![CDATA[{d}]]></description>"
        f"<pubDate>{format_datetime(MAINTENANT - timedelta(hours=h))}</pubDate></item>" for t, l, d, h in articles)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{corps}</channel></rss>'.encode()


@pytest.fixture
def serveur():
    pages = {}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            corps = pages.get(self.path)
            self.send_response(200 if corps else 503)
            self.end_headers()
            self.wfile.write(corps or b"")

        def log_message(self, *a):
            pass
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield pages, f"http://127.0.0.1:{s.server_port}"
    s.shutdown()


def art(sid="a", type="prive", titre="Titre", origine=None, **k):
    return Article(sid, sid, type, titre, f"https://{sid}.test/{abs(hash(titre))}", origine=origine or f"source:{sid}", **k)


def niveau(*articles):
    return fiabilite.classer(Evenement("x", "t", list(articles)))


def test_flux_ok_vieux_fige_panne(serveur, monkeypatch):
    monkeypatch.setattr(collecte.time, "sleep", lambda s: None)
    pages, base = serveur
    pages["/ok"] = rss([("Neuf <b>gras</b>", "https://x.test/1?utm_source=rss&id=2", "<p>Texte (Reuters)</p>", 2),
                        ("Vieux", "https://x.test/2", "", 50), ("Futur", "https://x.test/3", "", -48),
                        ("Piège", "javascript:alert(1)", "", 1)])
    pages["/fige"] = rss([("Ancien", "https://x.test/9", "", 24 * 400)])
    pages["/html"] = b"<html>bloque</html>"
    s = lambda n: {"id": n, "nom": n, "url": f"{base}/{n}", "type": "prive"}
    lot, e = collecte.lire_source(s("ok"), CFG["collecte"], MAINTENANT)
    assert e.ok and [a.titre for a in lot] == ["Neuf gras"]
    assert lot[0].lien == "https://x.test/1?id=2" and lot[0].origine == "agence:Reuters"
    assert "figé" in collecte.lire_source(s("fige"), CFG["collecte"], MAINTENANT)[1].erreur
    assert "sans article" in collecte.lire_source(s("html"), CFG["collecte"], MAINTENANT)[1].erreur
    assert "503" in collecte.lire_source(s("panne"), CFG["collecte"], MAINTENANT)[1].erreur


def test_origines():
    f = collecte.trouver_origine
    assert f(art("allafrica", "agregateur", extrait="[Vanguard] Lagos…"), "") == "journal:Vanguard"
    assert f(art("aljazeera", "etat", etat="Qatar"), "") == "etat:Qatar"
    assert f(art("bbc", "public", groupe="bbc"), "Par l'AFP") == "agence:AFP"
    assert f(art("bbc", "public", groupe="bbc"), "a gap in the map") == "source:bbc"


def test_niveaux():
    assert niveau(art("a"), art("b")).niveau == "confirmé"
    assert niveau(art("a")).niveau == "probable"
    r = niveau(art("a", titre="Un", origine="agence:AFP"), art("b", titre="Deux", origine="agence:AFP"))
    assert r.niveau == "probable" and "une seule origine (AFP)" in r.raison
    assert niveau(art("t", "etat", origine="etat:Russie"), art("q", "etat", origine="etat:Qatar")).niveau == "probable"
    assert niveau(art("t", "etat", origine="etat:Russie"), art("a")).niveau == "confirmé"
    assert niveau(art("bce", "institution", preuve_directe=True)).niveau == "confirmé"
    assert niveau(art("bsky", "reseau"), art("tg", "reseau")).niveau == "rumeur"
    assert niveau(art("g", "inconnu"), art("h", "inconnu")).niveau == "à vérifier"
    assert niveau(art("a"), art("g", "inconnu")).niveau == "probable"      # GDELT ne confirme rien
    assert niveau(art("a", titre="Iran denies attack")).dementi_signale


def test_depeche_recopiee_sans_signature():
    t = "Explosion au port de Karsk, les autorités évacuent trois quartiers de la ville"
    e = niveau(art("a", titre=t), art("b", titre=t + " ce soir"))
    assert e.niveau == "probable" and len(e.origines) == 1


def test_regroupement_par_vecteurs():
    v = np.array([[1, 0, 0], [.95, .31, 0], [0, 0, 1]], dtype=np.float32)
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    evs, _, _ = regroupement.regrouper([art("a"), art("b"), art("c")], CFG["regroupement"], v, 0.62)
    assert sorted(len(e.articles) for e in evs) == [1, 2]
    assert regroupement.regrouper([], CFG["regroupement"])[0] == []


def test_pannes_signalees_une_fois():
    etat, s = {}, [EtatSource("a", "A", False, erreur="HTTP 503")]
    assert cli.maj_pannes(etat, s, 2, "2026-01-01") == []
    assert cli.maj_pannes(etat, s, 2, "2026-01-01") == []      # relance le même jour
    assert len(cli.maj_pannes(etat, s, 2, "2026-01-02")) == 1
    assert cli.maj_pannes(etat, s, 2, "2026-01-03") == []
    cli.maj_pannes(etat, [EtatSource("a", "A", True)], 2, "2026-01-04")
    assert etat["pannes"] == {}


def test_titre_hostile_neutralise():
    assert "\\<script\\>" in rapport.md("<script>") and "\\[" in rapport.md("[x](y)")


def test_jeton_jamais_affiche(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "SECRET123")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")

    def boum(*a, **k):
        raise OSError("https://api.telegram.org/botSECRET123/")
    monkeypatch.setattr(notif.urllib.request, "urlopen", boum)
    assert "SECRET" not in notif.telegram("x")


def _projet(tmp_path, base, n):
    shutil.copytree(RACINE / "config", tmp_path / "config")
    (tmp_path / "config/sources.yaml").write_text(yaml.safe_dump({"sources": [
        {"id": f"s{i}", "nom": f"S{i}", "url": f"{base}/{i}", "type": "prive", "zone": "Monde"} for i in range(n)]}))
    r = json.loads(json.dumps(CFG))
    r["gdelt"]["actif"], r["echec"]["articles_min"], r["collecte"]["essais"] = False, 4, 1
    (tmp_path / "config/reglages.yaml").write_text(yaml.safe_dump(r))


def test_bout_en_bout(serveur, tmp_path, monkeypatch):
    def faux(textes, cfg):       # vecteurs simulés : un axe par sujet
        v = np.array([[("séisme" in t.lower()) + 0.0, ("banque" in t.lower()) + 0.0] for t in textes], dtype=np.float32)
        return v, 0.62, ""
    monkeypatch.setattr(regroupement, "vectoriser", faux)
    pages, base = serveur
    for i in range(3):
        pages[f"/{i}"] = rss([(f"Séisme version {i}", f"https://s{i}.test/s", f"récit propre au média {i}", 3),
                              (f"Banque version {i}", f"https://s{i}.test/b", f"analyse du média {i}", 4)])
    _projet(tmp_path, base, 4)                                   # la 4e source est en panne
    assert cli.main(["collecter"], tmp_path) == 0
    d = json.loads((tmp_path / "sortie/evenements.json").read_text(encoding="utf-8"))
    assert [e["niveau"] for e in d["evenements"]] == ["confirmé", "confirmé"]
    assert "3/4" in (tmp_path / "sortie/rapport.md").read_text(encoding="utf-8")
    pages.clear()
    assert cli.main(["collecter"], tmp_path) == 1                     # tout est en panne
    assert "0/4" in (tmp_path / "sortie/echec.txt").read_text(encoding="utf-8")
