"""Tri des événements majeurs, fusion des doublons, fiches, second passage de vérification."""
import re

from . import fiabilite
from .ia import IA, IAErreur, IAIndisponible
from .modeles import Evenement

THEMES = ["géopolitique", "conflits", "macroéconomie", "marchés", "tech et IA", "énergie",
          "agriculture", "matières premières", "santé", "catastrophes", "autre"]


def _obj(**p):
    return {"type": "object", "properties": p, "required": list(p)}


def _liste(x, **k):
    return {"type": "array", "items": x, **k}


T = {"type": "string"}
S_TRI = _obj(evenements=_liste(_obj(
    id=T, majeur={"type": "boolean"}, importance={"type": "integer", "minimum": 0, "maximum": 100},
    theme={"type": "string", "enum": THEMES}, pays=_liste(T))))
S_FUSION = _obj(groupes=_liste(_liste(T)), notes=_liste(_obj(id=T, importance={"type": "integer", "minimum": 0, "maximum": 100})))
S_FICHES = _obj(fiches=_liste(_obj(
    id=T, titre=T, resume=T, pourquoi=T,
    termes=_liste(_obj(anglais=T, francais=T)),
    versions=_liste(_obj(camp=T, recit=T, articles=_liste(T))),
    probable=_obj(texte=T, raison=T, confiance={"type": "string", "enum": ["faible", "moyenne", "élevée", "impossible à trancher"]}),
    reactions=_liste(_obj(pays=T, reaction=T, appui=T)),
    chaine=_liste(T),
    entreprises=_liste(_obj(nom=T, effet={"type": "string", "enum": ["positif", "négatif", "incertain"]}, pourquoi=T)),
    scenarios=_liste(_obj(scenario=T, echeance=T, signal=T)),
    termine={"type": "boolean"}, confirment=_liste(T), dementi_par=_liste(T))))
S_VERIF = _obj(verifications=_liste(_obj(
    id=T, fidele={"type": "boolean"}, problemes=_liste(T), resume_corrige=T)))

C_TRI = """Trie ces événements. « majeur » = un fait nouveau qui compte au-delà de sa ville : conflit, décision d'un État,
élection, sanction, économie, énergie, catastrophe avec de nombreuses victimes, épidémie, vraie avancée scientifique ou
technique. Une journée normale compte 15 à 40 événements majeurs dans le monde, toutes régions confondues ; ce n'est pas
un quota. Pas majeur : sport, faits divers, people, opinions, analyses de fond, portraits, bilans de l'année, simples
appels ou déclarations, annonce d'une entreprise sans effet sur son secteur.
importance : 90 = bouleversement mondial ; 75 = conséquence internationale ; 60 = conséquence nationale forte ;
sous 60 = pas majeur. « pays » : noms français des pays directement concernés. Réponds pour chaque id, sans en ajouter."""
C_FUSION = """Voici tous les sujets retenus aujourd'hui.
groupes : réunis les id qui racontent le même événement OU ses suites immédiates (réactions, déclarations, bilans,
manifestations liées). Exemple : une frappe, sa condamnation par d'autres pays et sa justification à l'ONU forment un
seul groupe. Deux faits distincts dans un même conflit restent séparés. Mets en premier l'id du fait principal.
notes : une note d'importance pour CHAQUE id, en les comparant entre eux. Utilise toute l'échelle :
90 = bouleversement mondial ; 75 = conséquence internationale ; 60 = conséquence nationale forte ; 45 = secondaire ;
moins de 40 = nouvelle locale, opinion, article de fond, promotion d'un État ou d'une entreprise.
Une guerre ou une catastrophe meurtrière en Afrique compte autant qu'en Europe."""
C_FICHES = """Écris une fiche par événement, uniquement d'après ses articles.
- titre : court, factuel. resume : 2 à 4 phrases compréhensibles sans connaissance préalable. pourquoi : 1 à 2 phrases.
- termes : mots anglais utiles de l'actualité, avec leur traduction (3 au plus).
- versions : ce que dit chaque camp, avec les id des articles qui le montrent. N'attribue rien à un camp sans article.
  Si un média d'État parle de son propre pays ou de son adversaire, signale-le ; sinon, n'en dis rien. Un seul récit disponible = une seule version.
- probable : version la plus probable et la raison. Si rien ne permet de trancher, confiance = « impossible à trancher ».
- reactions : réactions PROBABLES des pays concernés (hypothèses). « appui » : fait des fiches pays ou des articles sur
  lequel tu t'appuies ; pas de fait, pas de réaction. Jamais de cliché national.
- chaine : étapes de cause à effet, de l'événement au quotidien ou aux marchés. Vide si trop spéculatif.
- entreprises : celles nommées dans les articles ou dont le lien est direct et évident. Effet « incertain » dans le doute.
- scenarios : 0 à 3, avec une échéance et un signal concret à surveiller. Aucun pourcentage. Aucun conseil d'achat ou de vente.
- termine : vrai seulement si un article dit que l'événement est fini.
- confirment : id des articles qui rapportent bien le fait central du titre, et pas seulement un sujet voisin.
- dementi_par : id des articles qui réfutent l'information par une preuve ou une source indépendante. Le simple
  démenti d'une partie accusée ne compte pas : il va dans versions."""
C_VERIF = """Tu es le second relecteur. Compare chaque fiche à ses articles, phrase par phrase. fidele = faux si un fait,
chiffre, nom, lieu ou lien de cause du résumé ou des versions n'est pas dans les articles, ou si une incertitude
a disparu. Liste les problèmes. resume_corrige : résumé corrigé, fidèle aux articles (recopie le résumé s'il est bon)."""


def _donnees(e: Evenement, code: str, n: int) -> tuple[dict, dict]:
    """Choisit des articles variés (une origine d'abord) et leur donne un id court."""
    vus, premiers, reste = set(), [], []
    for a in e.articles:
        (reste if a.origine in vus else premiers).append(a)
        vus.add(a.origine)
    choisis = sorted(premiers, key=lambda a: a.type == "inconnu")[:n]
    choisis += reste[:n - len(choisis)]
    index = {f"{code}.A{i}": a for i, a in enumerate(choisis, 1)}
    return {"id": code, "niveau": e.niveau, "articles": [
        {"id": k, "source": a.source_nom, "type": a.type, "etat": a.etat, "date": a.date,
         "titre": a.titre, "extrait": a.extrait} for k, a in index.items()]}, index


def _par_lots(ia, role, consigne, lots, schema, cle, erreurs):
    """Envoie chaque lot ; un lot refusé est coupé en deux. Renvoie {id: réponse}."""
    res, file = {}, list(lots)
    while file:
        lot = file.pop(0)
        try:
            attendus = {x["id"] for x in lot}
            for r in ia.demander(role, consigne, lot, schema)[cle]:
                if r["id"] in attendus:
                    res.setdefault(r["id"], r)
        except IAErreur as e:
            if len(lot) > 1:
                file[:0] = [lot[:len(lot) // 2], lot[len(lot) // 2:]]
            else:
                erreurs.append(f"{lot[0]['id']} : {e}")
        except IAIndisponible as e:
            erreurs.append(f"IA indisponible : {e}")
            break
    return res


def _lots(x, n):
    return [x[i:i + n] for i in range(0, len(x), n)]


def candidats(evenements, n):
    return [e for e in evenements
            if e.niveau != "à vérifier" or len({a.groupe for a in e.articles}) >= 3][:n]


def choisir_majeurs(ia: IA, evenements, cfg, erreurs):
    codes = {f"E{i}": e for i, e in enumerate(candidats(evenements, cfg["max_candidats"]), 1)}
    lignes = [{"id": k, "titre": e.titre, "niveau": e.niveau, "sources": len(e.origines),
               "zones": e.zones, "extrait": e.articles[0].extrait[:200]} for k, e in codes.items()]
    tri = _par_lots(ia, "leger", C_TRI, _lots(lignes, cfg["lot_tri"]), S_TRI, "evenements", erreurs)
    oublies = [x for x in lignes if x["id"] not in tri]
    if tri and oublies:
        tri |= _par_lots(ia, "leger", C_TRI, _lots(oublies, 30), S_TRI, "evenements", erreurs)
    if len(tri) < len(codes):
        erreurs.append(f"{len(codes) - len(tri)} événements n'ont pas pu être triés")
    # Un sujet suivi par 4 sources indépendantes est retenu même si l'IA hésite (sauf note très basse)
    majeurs = {k: (codes[k], t) for k, t in tri.items()
               if (t["majeur"] and t["importance"] >= cfg["importance_min"])
               or (len(codes[k].origines) >= 4 and t["importance"] >= 40)}
    for k, e in codes.items():                 # non trié mais très couvert : on ne le perd pas
        if tri and k not in tri and len(e.origines) >= 3:
            majeurs[k] = (e, {"importance": 60, "theme": "autre", "pays": []})
    print(f"Tri : {len(codes)} candidats, {len(majeurs)} retenus")

    if len(majeurs) > 1:
        try:
            r = ia.demander("fort", C_FUSION, [
                {"id": k, "sources": len(e.origines), "titres": [a.titre for a in e.articles[:4]],
                 "extrait": e.articles[0].extrait[:200]} for k, (e, _) in majeurs.items()], S_FUSION)
            for g in r["groupes"]:
                g = [k for k in dict.fromkeys(g) if k in majeurs]
                if len(g) < 2:
                    continue
                e, t = majeurs[g[0]]
                for k in g[1:]:
                    e2, t2 = majeurs.pop(k)
                    e.articles += e2.articles
                    e.zones = sorted({*e.zones, *e2.zones})
                    t["pays"] = list(dict.fromkeys(t["pays"] + t2["pays"]))
                    t["importance"] = max(t["importance"], t2["importance"])
                fiabilite.classer(e)
            notes = {n["id"]: n["importance"] for n in r["notes"]}
            for k in list(majeurs):
                e, t = majeurs[k]
                t["importance"] = notes.get(k, t["importance"])
                propagande = bool(e.origines) and all(o.startswith("etat:") for o in e.origines)
                seuil = 40 if len(e.origines) >= 4 else cfg["importance_min_etat"] if propagande else cfg["importance_min"]
                if t["importance"] < seuil:
                    print(f"Écarté à la comparaison ({t['importance']}) : {majeurs.pop(k)[0].titre[:110]}")
            print(f"Après fusion : {len(majeurs)} sujets")
        except (IAErreur, IAIndisponible) as x:
            erreurs.append(f"fusion des doublons ignorée : {x}")
    return sorted(majeurs.values(), key=lambda x: -x[1]["importance"])


def _nombres(texte: str) -> set[str]:
    texte = re.sub(r"(?<=\d)[\s\u00a0\u202f.,](?=\d{3}\b)", "", texte)
    return {n.replace(",", ".") for n in re.findall(r"\d+(?:[.,]\d+)?", texte)}


def rediger(ia: IA, majeurs, fiches_pays: dict, cfg, erreurs) -> list[dict]:
    entrees, index = [], {}
    for i, (e, t) in enumerate(majeurs, 1):
        d, idx = _donnees(e, f"M{i}", cfg["articles_par_fiche"])
        d["fiches_pays"] = {p: fiches_pays[p] for p in t["pays"][:4] if p in fiches_pays}
        entrees.append(d)
        index[f"M{i}"] = idx
    fiches = _par_lots(ia, "fort", C_FICHES, _lots(entrees, cfg["lot_fiches"]), S_FICHES, "fiches", erreurs)
    a_verifier = [{"id": d["id"], "articles": d["articles"],
                   "fiche": {k: fiches[d["id"]][k] for k in ("titre", "resume", "pourquoi", "versions")}}
                  for d in entrees if d["id"] in fiches]
    verifs = _par_lots(ia, "leger", C_VERIF, _lots(a_verifier, cfg["lot_fiches"]), S_VERIF, "verifications", erreurs)

    sortie = []
    for i, (e, t) in enumerate(majeurs, 1):
        code = f"M{i}"
        idx, f, v = index[code], fiches.get(code), verifs.get(code)
        r = {"id": e.id, "titre_source": e.titre, "titre": e.titre, "niveau": e.niveau, "raison": e.raison,
             "importance": t["importance"], "theme": t["theme"], "pays": t["pays"], "zones": e.zones,
             "analyse": None, "controle": "analyse indisponible", "problemes": [],
             "sources": [{"nom": a.source_nom, "type": a.type, "etat": a.etat, "titre": a.titre, "lien": a.lien}
                         for a in e.articles[:15]]}
        if f:
            f = {k: x for k, x in f.items() if k != "id"}
            r["titre"] = f.pop("titre")
            # Une version sans article réel derrière elle est supprimée
            for ver in f["versions"]:
                ver["sources"] = [{"nom": idx[a].source_nom, "lien": idx[a].lien} for a in ver.pop("articles") if a in idx]
            f["versions"] = [x for x in f["versions"] if x["sources"]]
            f["reactions"] = [x for x in f["reactions"] if x["appui"].strip()]
            # Un article voisin ne confirme rien : le niveau est recalculé, il ne peut que baisser
            appuis = [idx[a] for a in f.pop("confirment") if a in idx]
            if r["niveau"] == "confirmé":
                c = fiabilite.classer(Evenement(e.id, e.titre, appuis)) if appuis else None
                if c is None or c.niveau != "confirmé":
                    r["niveau"] = "probable"
                    r["raison"] = c.raison if c and c.niveau == "probable" else "aucun article ne confirme clairement le fait"
                else:
                    r["raison"] = c.raison if "annonce" in c.raison else "au moins " + c.raison
            contre = [idx[a] for a in f.pop("dementi_par") if a in idx and idx[a].type not in ("inconnu", "reseau", "etat")]
            if contre:
                r["niveau"], r["raison"] = "démenti", "réfuté par " + ", ".join(sorted({a.source_nom for a in contre}))
            if v is None:
                r["controle"] = "non relu"
            elif v["fidele"]:
                r["controle"] = "relu, fidèle aux articles"
            else:
                r["controle"], r["problemes"] = "corrigé à la relecture", v["problemes"][:5]
                f["resume"] = v["resume_corrige"].strip() or f["resume"]
            connus = _nombres(" ".join(f"{a.titre} {a.extrait}" for a in idx.values()))
            absents = sorted(_nombres(f["resume"]) - connus)
            if absents:
                r["problemes"].append("Chiffre non retrouvé tel quel dans les extraits : " + ", ".join(absents))
            r["analyse"] = f
        sortie.append(r)
    return sortie
