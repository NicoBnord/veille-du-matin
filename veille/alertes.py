"""Alertes en journée : rares, confirmées par deux sources indépendantes, jamais répétées.

L'IA propose, le code décide : horaires, plafond, sources, fraîcheur et répétitions sont vérifiés ici.
"""
import html
from datetime import datetime, timedelta

from . import fiabilite
from .analyse import T, _META, _donnees, _liste, _nombres, _obj, _sans_codes
from .ia import IA
from .modeles import Evenement

CATEGORIES = ["guerre ou attaque", "crise financière", "catastrophe", "urgence sanitaire",
              "cyberattaque ou panne majeure", "grand changement", "aucune"]
S_CHOIX = _obj(evenements=_liste(_obj(
    id=T, categorie={"type": "string", "enum": CATEGORIES}, nouveaute={"type": "string", "enum": ["nouveau", "aggravation", "déjà connu"]},
    gravite={"type": "integer", "minimum": 0, "maximum": 100}, affaire=T, titre=T, phrase=T, change=T, confirment=_liste(T))))
S_RELECTURE = _obj(exact={"type": "boolean"}, deja_dit={"type": "boolean"}, titre=T, phrase=T, change=T)
C_CHOIX = """Tu décides s'il faut déranger quelqu'un MAINTENANT par une alerte sur son téléphone. C'est rare : la plupart des
jours, rien ne le mérite. Compare chaque événement à « deja_connu » (veille de ce matin et alertes déjà envoyées).
- nouveaute : « nouveau » = événement absent de deja_connu ; « aggravation » = bascule majeure d'une affaire connue (dirigeant
  tué, nouveau pays entré en guerre, détroit fermé, bilan d'une autre échelle, accord de paix signé) ; « déjà connu » = tout le
  reste : suite prévisible, réactions, déclarations, nouvelles frappes du même type, analyses, directs.
- gravite : 95 = bouleversement mondial ; 85 = conséquence internationale immédiate ; 75 = grave mais régional ;
  60 ou moins = ne mérite pas d'alerte. Sport, people, faits divers et annonces d'entreprise : 0.
- affaire : nom court et stable de l'affaire (exemple : « guerre en Iran »), identique à celui de deja_connu si c'est la même.
- titre : 12 mots au plus. phrase : le fait nouveau, précis, en 30 mots au plus, attribué si un seul camp l'affirme.
- change : ce que ça change, en une phrase. confirment : id de TOUS les articles qui rapportent ce fait précis.
Réponds pour chaque id, sans en ajouter."""
C_RELECTURE = """Relis cette alerte avant envoi, à partir des articles et de ce que le lecteur sait déjà. exact = faux si un fait, un
chiffre, un nom ou un lieu n'est pas dans les articles, ou si une affirmation d'un seul camp est présentée comme certaine.
deja_dit = vrai si le lecteur le savait déjà pour l'essentiel. titre, phrase, change : versions à envoyer, corrigées si besoin,
adressées au lecteur, sans commenter les articles."""


def deja_connu(edition: dict | None, alertes: list[dict]) -> dict:
    fiches = (edition or {}).get("fiches", [])
    return {"veille_du_matin": [{"titre": f["titre"], "phrase": f.get("phrase", ""),
                                 "faits": ((f["analyse"] or {}).get("faits_cles") or [])[:8]} for f in fiches],
            "alertes_envoyees": [{k: a[k] for k in ("quand", "affaire", "titre", "phrase")} for a in alertes]}


def permis(maintenant_paris: datetime, du_jour: list[dict], cfg: dict) -> str:
    """Raison de ne rien envoyer, ou chaîne vide."""
    if not cfg["heure_debut"] <= maintenant_paris.hour < cfg["heure_fin"]:
        return "heures de silence"
    if len(du_jour) >= cfg["max_par_jour"]:
        return f"plafond de {cfg['max_par_jour']} alertes atteint"
    return ""


def candidats(evenements: list[Evenement], maintenant: datetime, cfg: dict) -> list[Evenement]:
    """Confirmés par deux sources indépendantes, avec au moins deux articles frais."""
    limite = (maintenant - timedelta(hours=cfg["fraicheur_heures"])).isoformat()
    bons = [e for e in evenements if e.niveau == "confirmé" and sum((a.date or "") >= limite for a in e.articles) >= 2]
    return sorted(bons, key=lambda e: (-len(e.origines), -len(e.articles)))[:cfg["candidats"]]


def choisir(ia: IA, cands: list[Evenement], connu: dict, alertes: list[dict], du_jour: list[dict],
            maintenant: datetime, cfg: dict) -> dict | None:
    """L'alerte à envoyer, ou None."""
    index, entrees = {}, []
    for i, e in enumerate(cands, 1):
        d, index[f"M{i}"] = _donnees(e, f"M{i}", 8)
        entrees.append(d)
    if not entrees:
        return None
    rep = ia.demander("leger", C_CHOIX, {"deja_connu": connu, "evenements": entrees}, S_CHOIX)["evenements"]
    barre = cfg["gravite_min"][min(len(du_jour), len(cfg["gravite_min"]) - 1)]
    for r in sorted(rep, key=lambda r: -r["gravite"]):
        idx = index.get(r["id"])
        print(f"{r['gravite']:3} {r['nouveaute']:11} {r['categorie']:22} {r['titre'][:90]}")
        if idx is None or r["nouveaute"] == "déjà connu" or r["categorie"] == "aucune" or r["gravite"] < barre:
            continue
        appuis = [idx[a] for a in dict.fromkeys(r["confirment"]) if a in idx]
        if not appuis:
            continue
        c = fiabilite.classer(Evenement(r["id"], r["titre"], appuis))
        limite = (maintenant - timedelta(hours=cfg["fraicheur_heures"])).isoformat()
        if c.niveau != "confirmé" or max(a.date or "" for a in appuis) < limite:
            print("    refusée : pas assez de sources indépendantes ou trop ancien")
            continue
        recente = [a for a in alertes if a["affaire"].lower() == r["affaire"].lower() and
                   maintenant - datetime.fromisoformat(a["quand"]) < timedelta(hours=cfg["ecart_heures"])]
        if recente and r["gravite"] < cfg["gravite_sans_delai"]:
            print("    refusée : alerte récente sur la même affaire")
            continue
        d = next(x for x in entrees if x["id"] == r["id"])
        v = ia.demander("fort", C_RELECTURE, {"deja_connu": connu, "articles": d["articles"],
                                              "alerte": {k: r[k] for k in ("titre", "phrase", "change")}}, S_RELECTURE)
        v = _sans_codes(v, idx)
        connus = _nombres(" ".join(f"{a.titre} {a.extrait}" for a in idx.values()))
        inconnus = _nombres(f"{v['titre']} {v['phrase']}") - connus
        if v["deja_dit"] or not v["exact"] and v["phrase"].strip() == r["phrase"].strip() or inconnus or _META.search(v["phrase"]):
            print(f"    refusée à la relecture (déjà dit : {v['deja_dit']}, exact : {v['exact']}, chiffres inconnus : {inconnus or 'aucun'})")
            continue
        sources = {}
        for a in sorted(appuis, key=lambda a: {"fr": 0, "en": 1}.get(a.langue, 2)):
            sources.setdefault(a.source_nom, a.lien)
        return {"quand": maintenant.isoformat(timespec="seconds"), "affaire": r["affaire"], "categorie": r["categorie"],
                "nouveaute": r["nouveaute"], "gravite": r["gravite"], "titre": v["titre"], "phrase": v["phrase"],
                "change": v["change"], "sources": [{"nom": n, "lien": u} for n, u in list(sources.items())[:5]],
                "nb_sources": len(c.origines)}
    return None


def message(a: dict, numero: int, maximum: int) -> str:
    x = html.escape
    liens = ", ".join(f"<a href=\"{x(s['lien'])}\">{x(s['nom'])}</a>" for s in a["sources"])
    return (f"🔴 <b>ALERTE : {x(a['titre'][:200])}</b>\n\n{x(a['phrase'][:500])}\n\n<b>Ce que ça change.</b> {x(a['change'][:400])}\n\n"
            f"<i>Confirmé par {a['nb_sources']} sources indépendantes</i> : {liens}\n<i>Alerte {numero} sur {maximum} au plus aujourd'hui</i>")
