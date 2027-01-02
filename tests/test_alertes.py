"""Alertes avec une fausse IA : aucun envoi réel, aucune vraie actualité."""
import json
from datetime import datetime, timedelta, timezone

from test_veille import CFG, _projet, art, rss, serveur  # noqa: F401
from veille import __main__ as cli, alertes, collecte, notif, regroupement
from veille.modeles import Evenement
from veille import fiabilite

A = CFG["alertes"]
MIDI = datetime(2027, 1, 5, 11, 0, tzinfo=timezone.utc)           # 12 h à Paris


def ev(nom="Coup", sources="ab", age=1, **k):
    d = (MIDI - timedelta(hours=age)).isoformat()
    return fiabilite.classer(Evenement(nom, nom, [art(s, titre=f"{nom} {s}", date=d, **k) for s in sources]))


class IA:
    def __init__(self, gravite=90, nouveaute="nouveau", phrase="Un fait.", relue=None, confirment=None, **r):
        self.c = dict(categorie="guerre ou attaque", nouveaute=nouveaute, gravite=gravite, affaire="Affaire X",
                      titre="Titre", phrase=phrase, change="Ceci.")
        self.confirment, self.r = confirment, {"exact": True, "deja_dit": False, "titre": "Titre", "phrase": relue or phrase, "change": "Ceci.", **r}

    def demander(self, role, consigne, d, schema):
        if schema is alertes.S_CHOIX:
            return {"evenements": [{"id": e["id"], **self.c, "confirment": self.confirment or [a["id"] for a in e["articles"]]}
                                   for e in d["evenements"]]}
        return self.r


def choisir(ia, evs=None, envoyees=(), du_jour=()):
    return alertes.choisir(ia, evs or [ev()], {}, list(envoyees), list(du_jour), MIDI, A)


def test_alerte_valide():
    a = choisir(IA())
    assert a and a["nb_sources"] == 2
    assert "&lt;b&gt;" in alertes.message({**a, "titre": "<b>x"}, 1, 3)


def test_refus():
    assert choisir(IA(gravite=79)) is None
    assert choisir(IA(nouveaute="déjà connu", gravite=99)) is None
    assert choisir(IA(confirment=["M1.A1"])) is None                 # une seule source
    assert choisir(IA(deja_dit=True)) is None
    assert choisir(IA(phrase="Il y a 555 morts.")) is None           # chiffre introuvable
    assert choisir(IA(exact=False)) is None                          # inexact et non corrigé
    assert choisir(IA(exact=False, relue="Un fait corrigé."))["phrase"] == "Un fait corrigé."


def test_barre_monte_et_pas_de_repetition():
    envoi = {"quand": (MIDI - timedelta(hours=1)).isoformat(), "affaire": "affaire x", "titre": "t", "phrase": "p"}
    assert choisir(IA(gravite=82), du_jour=[envoi]) is None
    assert choisir(IA(gravite=88), envoyees=[envoi], du_jour=[envoi]) is None      # même affaire il y a 1 h
    assert choisir(IA(gravite=96), envoyees=[envoi], du_jour=[envoi])


def test_horaires_et_plafond():
    h = lambda n: MIDI.replace(hour=n)
    assert alertes.permis(h(6), [], A) and alertes.permis(h(22), [], A) and not alertes.permis(h(7), [], A)
    assert "plafond" in alertes.permis(h(12), [{}] * 3, A)


def test_candidats_confirmes_et_frais():
    assert len(alertes.candidats([ev(), ev(age=5), ev(sources="a")], MIDI, A)) == 1


def test_bout_en_bout(serveur, tmp_path, monkeypatch):  # noqa: F811
    import numpy as np
    monkeypatch.setattr(regroupement, "vectoriser", lambda t, c: (np.ones((len(t), 1)), 0.6, ""))
    monkeypatch.setattr(collecte.time, "sleep", lambda s: None)
    envois = []
    monkeypatch.setattr(notif, "telegram", lambda *a: envois.append(a[0]) or "envoyé")
    monkeypatch.setattr(cli, "IA", lambda *a: IA())
    pages, base = serveur
    for i in range(3):
        pages[f"/{i}"] = rss([(f"Coup d'État version {i}", f"https://s{i}.test/c", f"récit du média {i}", 1)])
    _projet(tmp_path, base, 3)
    reg = cli.yaml.safe_load((tmp_path / "config/reglages.yaml").read_text())
    reg["alertes"].update(heure_debut=0, heure_fin=24, ecart_heures=0, gravite_min=[80, 80, 80])
    (tmp_path / "config/reglages.yaml").write_text(cli.yaml.safe_dump(reg))
    assert cli.main(["alertes", "--essai"], tmp_path) == 0 and envois == []
    for _ in range(5):
        assert cli.main(["alertes"], tmp_path) == 0
    assert len(envois) == 3 and "3 sur 3" in envois[-1]                             # jamais plus de trois
    assert len(json.loads((tmp_path / "etat/alertes.json").read_text())["envoyees"]) == 3
