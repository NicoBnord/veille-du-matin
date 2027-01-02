"""Étape 2 avec une fausse IA : aucun appel réel, aucune vraie actualité."""
import json

import numpy as np
import pytest

from test_veille import CFG, _projet, art, rss, serveur  # noqa: F401
from veille import __main__ as cli, analyse, fiabilite, ia as mod_ia, notif, page, pays, regroupement, suivi
from veille.modeles import Evenement


def fiche(id, **k):
    f = {"id": id, "titre": "Séisme <b>fort</b>", "resume": "Un séisme a fait 12 blessés.", "pourquoi": "Port touché.", "phrase": "Séisme <b>fort</b> au Pérou.",
         "fait_nouveau": True, "hors_sujet": [], "faits_cles": [], "article_principal": "",
         "termes": [{"anglais": "earthquake", "francais": "séisme"}],
         "versions": [{"camp": "Autorités", "recit": "12 blessés", "articles": [id + ".A1"]},
                      {"camp": "Inventé", "recit": "x", "articles": ["M9.A9"]}],
         "probable": {"texte": "12 blessés.", "raison": "Sources concordantes.", "confiance": "élevée", "porte_sur": "fait établi"},
         "reactions": [{"pays": "Pérou", "reaction": "Aide", "appui": "Le Pérou a déjà envoyé une aide en 2020"},
                       {"pays": "Chili", "reaction": "?", "appui": " "}],
         "chaine": ["Séisme", "Port fermé"], "entreprises": [{"nom": "PortCo", "effet": "négatif", "pourquoi": "fermeture"}],
         "scenarios": [{"scenario": "Répliques", "echeance": "7 jours", "signal": "Bulletin"}],
         "termine": False, "confirment": [id + ".A1", id + ".A2"], "dementi_par": []}
    return {**f, **k}


class FausseIA:
    appels = 0

    def __init__(self, *a, **k):
        pass

    def demander(self, role, consigne, d, schema):
        if schema is analyse.S_TRI:
            return {"evenements": [{"id": x["id"], "majeur": "Séisme" in x["titre"], "importance": 80,
                                    "theme": "catastrophes", "pays": ["Pérou"], "morts": 0} for x in d]}
        if schema is analyse.S_FUSION:
            return {"groupes": [], "notes": []}
        if schema is analyse.S_FICHES:
            return {"fiches": [fiche(x["id"]) for x in d]}
        if schema is analyse.S_VERIF:
            return {"verifications": [{"id": x["id"], "fidele": False, "problemes": ["chiffre absent"],
                                       "resume_corrige": "Un séisme a fait 99 blessés.", "faits_a_retirer": [1]} for x in d]}
        raise mod_ia.IAIndisponible("fin")


def test_redaction_controlee():
    e = fiabilite.classer(Evenement("x", "T", [art("a", titre="Quake, 12 hurt"), art("b", titre="Sismo: 12 heridos")]))
    r = analyse.rediger(FausseIA(), [(e, {"importance": 1, "theme": "autre", "pays": []})], {}, CFG["analyse"], [])[0]
    assert [v["camp"] for v in r["analyse"]["versions"]] == ["Autorités"]     # version sans article supprimée
    assert [x["pays"] for x in r["analyse"]["reactions"]] == ["Pérou"]
    assert r["controle"] == "corrigé à la relecture" and "99" in r["problemes"][-1]
    assert r["niveau"] == "confirmé"


def test_dementi_par_media_etat_refuse():
    class X(FausseIA):
        def demander(self, role, c, d, s):
            return {"fiches": [fiche("M1", dementi_par=["M1.A1"])]} if s is analyse.S_FICHES else super().demander(role, c, d, s)
    for type_, attendu in (("etat", "probable"), ("prive", "démenti")):
        e = fiabilite.classer(Evenement("x", "T", [art("a", type_)]))
        assert analyse.rediger(X(), [(e, {"importance": 1, "theme": "autre", "pays": []})], {}, CFG["analyse"], [])[0]["niveau"] == attendu


def test_article_voisin_ne_confirme_pas():
    class X(FausseIA):
        def demander(self, role, c, d, s):
            return {"fiches": [fiche("M1", confirment=["M1.A1"])]} if s is analyse.S_FICHES else super().demander(role, c, d, s)
    e = fiabilite.classer(Evenement("x", "T", [art("a"), art("b")]))
    assert e.niveau == "confirmé"
    assert analyse.rediger(X(), [(e, {"importance": 1, "theme": "autre", "pays": []})], {}, CFG["analyse"], [])[0]["niveau"] == "probable"


def test_fusion_reclasse():
    class X(FausseIA):
        def demander(self, role, c, d, s):
            return {"groupes": [["E1", "E2", "E77"]], "notes": [{"id": "E1", "importance": 80}, {"id": "E88", "importance": 1}]} if s is analyse.S_FUSION else super().demander(role, c, d, s)
    evs = [fiabilite.classer(Evenement(i, f"Séisme {i}", [art(i, titre=f"Séisme {i}")])) for i in "ab"]
    m = analyse.choisir_majeurs(X(), evs, CFG["analyse"], [])
    assert len(m) == 1 and m[0][0].niveau == "confirmé"


def test_lot_coupe_en_deux():
    class X:
        def demander(self, role, c, lot, s):
            if len(lot) > 1:
                raise mod_ia.IAErreur("trop gros")
            if lot[0]["id"] == "c":
                raise mod_ia.IAErreur("bloqué")
            return {"r": [{"id": lot[0]["id"]}]}
    err = []
    assert set(analyse._par_lots(X(), "x", "", [[{"id": i} for i in "abc"]], {}, "r", err)) == {"a", "b"}
    assert len(err) == 1


class Rep:
    def __init__(self, code, corps):
        self.status_code, self.text = code, corps if isinstance(corps, str) else json.dumps(corps)

    def json(self):
        return json.loads(self.text)


def test_client_gemini(monkeypatch):
    monkeypatch.setattr(mod_ia.time, "sleep", lambda s: None)
    ok = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"groupes": [], "notes": []}'}]}}]}
    file = [Rep(429, "GenerateRequestsPerDayPerProject"), Rep(503, ""), Rep(200, ok)]
    vus = []

    def post(url, **k):
        vus.append((url, k["json"]["generationConfig"]))
        return file.pop(0)
    monkeypatch.setattr(mod_ia.requests, "post", post)
    cfg = {**CFG["ia"], "fort": ["m1", "m2"]}
    client = mod_ia.IA("k", cfg)
    assert client.demander("fort", "", [], analyse.S_FUSION) == {"groupes": [], "notes": []}
    assert "m1" in client.epuises and "/m2:" in vus[-1][0] and "responseJsonSchema" in vus[-1][1]
    file[:] = [Rep(200, {"candidates": [{"content": {"parts": [{"text": '{"faux": 1}'}]}}]})]
    with pytest.raises(mod_ia.IAErreur):
        client.demander("fort", "", [], analyse.S_FUSION)
    with pytest.raises(mod_ia.IAIndisponible):
        mod_ia.IA("", cfg).demander("fort", "", [], {})


def test_depuis_hier():
    def vec(textes):
        v = np.array([[t.startswith("A"), t.startswith("B"), t.startswith("C")] for t in textes], dtype=float)
        return v, 0.6, ""
    f = lambda t, fini=False: {"id": t, "titre": t, "titre_source": t, "analyse": {"termine": fini}}
    j1 = [f("A1"), f("B1")]
    mem, sil = suivi.comparer(j1, [], "2026-01-01", 4, vec)
    assert {x["statut"] for x in j1} == {"nouveau"} and sil == []
    j2 = [f("A2"), f("C1")]
    mem2, sil = suivi.comparer(j2, mem, "2026-01-02", 4, vec)
    assert [(x["statut"], x["depuis"]) for x in j2] == [("évolution", "2026-01-01"), ("nouveau", "2026-01-02")]
    assert sil == []                                           # B1 : fait isolé d'un jour
    j2b = [f("A2"), f("C1")]                                   # relance le même jour : mêmes statuts
    suivi.comparer(j2b, mem2, "2026-01-02", 4, vec)
    assert [x["statut"] for x in j2b] == ["évolution", "nouveau"]
    j3 = [f("A3", True)]
    suivi.comparer(j3, mem2, "2026-01-03", 4, vec)
    assert j3[0]["statut"] == "terminé"


def test_fait_pays_sans_preuve_rejete():
    vide = {r: [] for r in pays.RUBRIQUES}
    brut = {**vide, "allies": [{"fait": "Vrai", "page": 1, "extrait": "member of the Example Pact"},
                               {"fait": "Inventé", "page": 1, "extrait": "sworn enemy of everyone since forever"},
                               {"fait": "Mauvaise page", "page": 7, "extrait": "member of the Example Pact"}]}
    r = pays.filtrer(brut, [{"texte": "It is a member of the “Example Pact”, since 1990."}])
    assert [x["fait"] for x in r["allies"]] == ["Vrai"]


@pytest.mark.parametrize("avec_ia", [True, False])
def test_veille_complete(serveur, tmp_path, monkeypatch, avec_ia):  # noqa: F811
    monkeypatch.setattr(regroupement, "vectoriser", lambda t, c: (
        np.array([[float("éisme" in x), float("anque" in x)] for x in t]), 0.62, ""))
    monkeypatch.setattr(cli.time, "sleep", lambda s: None)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    if avec_ia:
        monkeypatch.setattr(cli, "IA", FausseIA)
    monkeypatch.setattr(cli, "cmd_pays", lambda *a: 0)
    envois = []
    monkeypatch.setattr(notif, "email", lambda *a: envois.append(a) or "envoyé")
    monkeypatch.setattr(notif, "telegram", lambda *a: envois.append(a) or "non configuré")
    monkeypatch.setattr(notif, "telegram_fichier", lambda *a: "non configuré")
    pages, base = serveur
    for i in range(3):
        pages[f"/{i}"] = rss([(f"Séisme version {i}", f"https://s{i}.test/s", f"récit du média {i}", 3),
                              (f"Banque version {i}", f"https://s{i}.test/b", f"analyse du média {i}", 4)])
    _projet(tmp_path, base, 3)
    assert cli.main(["veille"], tmp_path) == 0
    html = (tmp_path / "site/index.html").read_text(encoding="utf-8")
    if avec_ia:
        assert "Séisme &lt;b&gt;fort" in html and "Banque version" not in html
        assert "Séisme &lt;b&gt;fort" in envois[0][2] and "&lt;b&gt;fort" in envois[1][0]
    else:
        assert "IA est indisponible" in html and "Banque version" in html
    n = len(envois)
    assert cli.main(["veille", "--si-pas-fait"], tmp_path) == 0 and len(envois) == n   # pas de double envoi


def test_telegram_decoupe():
    f = {"titre": "T" * 200, "statut": "nouveau", "niveau": "probable", "theme": "autre", "phrase": "p" * 300,
         "analyse": {"pourquoi": "q"},
         "sources": [{"lien": "https://x.test/?a=1&b=2"}]}
    m = page.messages_telegram({"date": "2026-01-01", "fiches": [f] * 40, "avis": [], "silencieux": []}, "https://p.test")
    assert len(m) > 1 and all(len(x) <= 4096 for x in m) and sum(x.count("p" * 300) for x in m) == 5
    assert sum(x.count("T" * 200) for x in m) == 40 and "L'ESSENTIEL" in m[0]


def test_chat_id_envoye_mais_jamais_affiche(monkeypatch, capsys):
    import io
    maj = {"result": [{"message": {"chat": {"id": 987654, "type": "private"}}}, {"message": {"chat": {"id": -5, "type": "group"}}}]}
    envoyes = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "x")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "")
    monkeypatch.setattr(notif.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(json.dumps(maj).encode()))
    monkeypatch.setattr(notif, "telegram", lambda t, h=False: envoyes.append(t) or "envoyé")
    assert notif.donner_chat_id() == 0 and len(envoyes) == 1 and "987654" in envoyes[0]
    assert "987654" not in capsys.readouterr().out


def test_modele_surcharge_est_reessaye(monkeypatch):
    monkeypatch.setattr(mod_ia.time, "sleep", lambda s: None)
    ok = {"candidates": [{"content": {"parts": [{"text": '{"groupes": [], "notes": []}'}]}}]}
    file, vus = [Rep(503, "")] * 7 + [Rep(200, ok)], []
    monkeypatch.setattr(mod_ia.requests, "post", lambda url, **k: vus.append(url) or file.pop(0))
    client = mod_ia.IA("k", {**CFG["ia"], "leger": ["m1", "m2"]})
    client.demander("leger", "", [], analyse.S_FUSION)
    assert len(vus) == 8 and not client.epuises and {"/m1:" in v for v in vus} == {True, False}


def test_note_comparee_et_medias_etat():
    class X(FausseIA):
        def demander(self, role, c, d, s):
            if s is analyse.S_FUSION:
                return {"groupes": [], "notes": [{"id": x["id"], "importance": 65} for x in d]}
            return super().demander(role, c, d, s)
    evs = [fiabilite.classer(Evenement("t", "Séisme tass", [art("t", "etat", origine="etat:Russie")])),
           fiabilite.classer(Evenement("a", "Séisme a", [art("a")]))]
    m = analyse.choisir_majeurs(X(), evs, CFG["analyse"], [])
    assert [e.titre for e, _ in m] == ["Séisme a"]


def test_fichier_autonome_telegram(monkeypatch):
    import io
    e = {"date": "2026-01-01", "fiches": [], "avis": [], "silencieux": [], "sources_ok": 1, "sources_total": 1}
    nom, corps, legende = page.fichier(e)
    assert nom == "veille-2026-01-01.html" and b"<script" not in corps and b"<nav" not in corps
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "x")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    vus = []
    monkeypatch.setattr(notif.urllib.request, "urlopen", lambda r, **k: vus.append(r) or io.BytesIO(b"{}"))
    assert notif.telegram_fichier(nom, corps, legende) == "envoyé" and corps in vus[0].data


def _un(X, *arts, **t):
    e = fiabilite.classer(Evenement("x", "T", list(arts)))
    return analyse.rediger(X(), [(e, {"importance": 1, "theme": "autre", "pays": [], "morts": 0, **t})], {}, CFG["analyse"], [])


def _avec(**k):
    class X(FausseIA):
        def demander(self, role, c, d, s):
            return {"fiches": [fiche("M1", **k)]} if s is analyse.S_FICHES else super().demander(role, c, d, s)
    return X


def test_article_recent_toujours_transmis():
    vieux = [art("folha", titre=f"Vieux {i}", date=f"2026-01-01T0{i % 10}:00:00+00:00", extrait="x") for i in range(30)]
    neuf = art("folha", titre="Rupture des relations", date="2026-01-02T00:00:00+00:00", extrait="y")
    d, idx = analyse._donnees(Evenement("x", "T", vieux + [neuf]), "M1", 12)
    assert d["articles"][0]["titre"] == "Rupture des relations" and "extrait" in d["articles"][0]
    assert len(d["articles"]) == 31 and sum("extrait" in a for a in d["articles"]) == 12


def test_appuis_lisibles_et_confiance_plafonnee():
    r = [{"pays": "Chine", "reaction": "r", "appui": "M1.A1"}, {"pays": "Russie", "reaction": "r", "appui": "Russie"}]
    f = _un(_avec(reactions=r), art("a", titre="Pékin condamne la frappe"))[0]
    assert [x["appui"] for x in f["analyse"]["reactions"]] == ["a : « Pékin condamne la frappe »"]
    assert f["analyse"]["probable"]["confiance"] == "moyenne"             # une seule source
    trois = [art(i, titre=f"Titre {i}") for i in "abc"]
    ok = _un(_avec(confirment=["M1.A1", "M1.A2", "M1.A3"]), *trois)[0]
    assert ok["analyse"]["probable"]["confiance"] == "élevée" and ok["raison"] == "3 sources indépendantes"


def test_hors_sujet_retire_et_fond_ecarte():
    f = _un(_avec(hors_sujet=["M1.A3"]), *[art(i, titre=f"Titre {i}") for i in "abc"])[0]
    assert len(f["sources"]) == 2
    assert _un(_avec(fait_nouveau=False), art("a")) == []
    assert _un(_avec(fait_nouveau=False), art("a"), morts=52) == []           # bilan annuel


def test_evenement_meurtrier_garde():
    class X(FausseIA):
        def demander(self, role, c, d, s):
            if s is analyse.S_TRI:
                return {"evenements": [{"id": x["id"], "majeur": False, "importance": 45, "theme": "catastrophes",
                                        "pays": [], "morts": 21 if "Bousculade" in x["titre"] else 2} for x in d]}
            if s is analyse.S_FUSION:
                return {"groupes": [], "notes": [{"id": x["id"], "importance": 45} for x in d]}
    evs = [fiabilite.classer(Evenement(t, t, [art("a", titre=t)])) for t in ("Bousculade A", "Bousculade B", "Accident")]
    assert [e.titre for e, _ in analyse.choisir_majeurs(X(), evs, CFG["analyse"], [])] == ["Bousculade A", "Bousculade B"]


def test_suivi_par_ia_plusieurs_liens():
    f = [{"id": "x", "titre": "Cuba rompt", "phrase": "", "titre_source": "x", "analyse": {"termine": False}}]
    mem = [{"suivi": s, "depuis": d, "vu": "2026-01-01", "fini": False, "titre": s, "titre_source": s}
           for s, d in (("frappe", "2025-12-30"), ("condamnations", "2026-01-01"), ("autre", "2026-01-01"))]

    class X:
        def demander(self, *a):
            return {"liens": [{"avant": h, "aujourdhui": f} for h, f in (("H0", "F0"), ("H1", "F0"), ("H9", "F0"), ("H2", "aucun"))]}
    m, sil = suivi.comparer(f, mem, "2026-01-02", 4, lambda t: (np.eye(len(t)), .6, ""), lambda a, b: analyse.rapprocher(X(), a, b))
    assert (f[0]["statut"], f[0]["depuis"]) == ("évolution", "2025-12-30") and sil == []   # « autre » : fait isolé
    assert {x["suivi"] for x in m} == {"frappe", "autre"}


def test_lien_principal_rapporte_le_fait():
    v = [{"camp": "A", "recit": "r", "articles": ["M1.A2"]}]
    f = _un(_avec(versions=v, confirment=["M1.A2"]), *[art(i, titre=f"Titre {i}") for i in "abc"])[0]
    assert f["sources"][0]["nom"] == "b" and len(f["sources"]) == 3


def test_note_recalculee_sur_les_vraies_sources():
    """Le cas Woolworths : beaucoup d'articles voisins, deux sources seulement pour le fait."""
    X = _avec(confirment=["M1.A1", "M1.A2"], hors_sujet=["M1.A3", "M1.A4", "M1.A5"])
    f = _un(X, *[art(i, titre=f"Titre {i}") for i in "abcde"], importance=82, base=67)[0]
    assert f["importance"] == 72 and len(f["sources"]) == 2


def test_doublons_fusionnes():
    class X:
        def demander(self, *a):
            return {"groupes": [["F0", "F1"], ["F2"], ["F9", "F2"]]}
    fs = [{"titre": t, "phrase": "", "importance": i, "nb_articles": 1, "sources": [{"nom": n, "lien": n} for n in s]}
          for t, i, s in (("Yamal A", 55, "a"), ("Yamal B", 58, "bc"), ("Autre", 60, "d"))]
    r = analyse._dedoublonner(X(), fs)
    assert [x["titre"] for x in r] == ["Yamal B", "Autre"] and len(r[0]["sources"]) == 3


def test_section_en_bref():
    f = lambda n, i: {"titre": n, "statut": "nouveau", "niveau": "probable", "theme": "énergie", "phrase": "p", "importance": i,
                      "analyse": None, "sources": [{"lien": "https://x.test"}]}
    m = "".join(page.messages_telegram({"date": "2026-01-01", "fiches": [f(f"Une{i}", 90) for i in range(5)] + [f("Gros", 60), f("Petit", 55)],
                                        "avis": [], "silencieux": []}, ""))
    assert m.index("Gros") < m.index("EN BREF") < m.index("Petit")


def test_faits_cles_controles():
    """Le fait n°1 est rejeté à la relecture, le n°3 contient un chiffre introuvable."""
    f = _un(_avec(faits_cles=["Faux", "Un dirigeant visé", "Il y a 777 morts"]), art("a", titre="Quake"))[0]
    assert f["analyse"]["faits_cles"] == ["Un dirigeant visé"]


def test_relecture_qui_commente_est_refusee():
    class X(FausseIA):
        def demander(self, role, c, d, s):
            r = super().demander(role, c, d, s)
            if s is analyse.S_VERIF:
                r["verifications"][0]["resume_corrige"] = "Un article d'Infobae mentionne une attaque, sans plus de détails."
            return r
    f = _un(X, art("a", titre="12 hurt"))[0]
    assert f["analyse"]["resume"] == "Un séisme a fait 12 blessés." and "réserves" in f["controle"]


def test_un_media_compte_une_fois():
    n = lambda *a: fiabilite.classer(Evenement("x", "t", list(a)))
    assert n(art("scmp", titre="Un"), art("scmp", titre="Deux", origine="agence:AFP")).niveau == "probable"
    aa = [art("allafrica", "agregateur", titre=f"Titre {i}", origine=f"journal:{i}") for i in range(6)]
    assert len(n(*aa).origines) == 2 and len(n(*aa, art("rfi"), art("guardian")).origines) == 4


def test_gros_evenement_seul_et_lien_principal():
    gros, petits = {"articles": [0] * 90}, [{"articles": [0]}] * 7
    assert [len(x) for x in analyse._lots_par_taille(petits + [gros], 5)] == [1, 5, 2]
    a = [art("folha", titre="Um", langue="pt"), art("cnbc", titre="One", langue="en"), art("rfi", titre="Un", langue="fr")]
    v = lambda: [{"camp": "A", "recit": "r", "articles": ["M1.A1", "M1.A2", "M1.A3"]}]
    noms = lambda **k: [x["nom"] for x in _un(_avec(versions=v(), confirment=["M1.A1", "M1.A2", "M1.A3"], **k), *a)[0]["sources"]]
    assert noms() == ["rfi", "cnbc", "folha"] and noms(article_principal="M1.A2")[0] == "cnbc"


def test_appui_anglais_rejete():
    r = [{"pays": "Israël", "reaction": "r", "appui": "Israel's relations with Iran are influenced by the conflict and its program"}]
    assert _un(_avec(reactions=r), art("a"))[0]["analyse"]["reactions"] == []


def test_plancher_de_sujets():
    class X(FausseIA):
        def demander(self, role, c, d, s):
            if s is analyse.S_FUSION:
                return {"groupes": [], "notes": [{"id": x["id"], "importance": 20} for x in d]}      # note sévère : (80+20)/2
            return super().demander(role, c, d, s)
    evs = lambda: [fiabilite.classer(Evenement(str(i), f"Séisme {i}", [art(f"m{i}", titre=f"Séisme {i}")])) for i in range(6)]
    n = lambda **k: len(analyse.choisir_majeurs(X(), evs(), {**CFG["analyse"], **k}, []))
    assert (n(sujets_plancher=4), n(sujets_plancher=0), n(importance_plancher=51)) == (4, 0, 0)
