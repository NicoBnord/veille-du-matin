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
    theme={"type": "string", "enum": THEMES}, pays=_liste(T), morts={"type": "integer", "minimum": 0})))
S_FUSION = _obj(groupes=_liste(_liste(T)), notes=_liste(_obj(id=T, importance={"type": "integer", "minimum": 0, "maximum": 100})))
S_FICHES = _obj(fiches=_liste(_obj(
    id=T, titre=T, phrase=T, resume=T, pourquoi=T, fait_nouveau={"type": "boolean"}, hors_sujet=_liste(T), faits_cles=_liste(T), article_principal=T,
    termes=_liste(_obj(anglais=T, francais=T)),
    versions=_liste(_obj(camp=T, recit=T, articles=_liste(T))),
    probable=_obj(texte=T, raison=T, confiance={"type": "string", "enum": ["faible", "moyenne", "élevée", "impossible à trancher"]},
                  porte_sur={"type": "string", "enum": ["fait établi", "interprétation ou prévision"]}),
    reactions=_liste(_obj(pays=T, reaction=T, appui=T)),
    chaine=_liste(T),
    entreprises=_liste(_obj(nom=T, effet={"type": "string", "enum": ["positif", "négatif", "incertain"]}, pourquoi=T)),
    scenarios=_liste(_obj(scenario=T, echeance=T, signal=T)),
    termine={"type": "boolean"}, confirment=_liste(T), dementi_par=_liste(T))))
S_DOUBLONS = _obj(groupes=_liste(_liste(T)))
S_SUIVI = _obj(liens=_liste(_obj(avant=T, aujourdhui=T)))
S_VERIF = _obj(verifications=_liste(_obj(
    id=T, fidele={"type": "boolean"}, problemes=_liste(T), resume_corrige=T,
    faits_a_retirer=_liste({"type": "integer"}))))

C_TRI = """Trie ces événements. « majeur » = un fait nouveau qui compte au-delà de sa ville : conflit, décision d'un État,
élection, sanction, économie, énergie, catastrophe avec de nombreuses victimes, épidémie, vraie avancée scientifique ou
technique. Une journée normale compte 15 à 40 événements majeurs dans le monde, toutes régions confondues ; ce n'est pas
un quota. Pas majeur : sport, faits divers, people, opinions, analyses de fond, portraits, bilans de l'année, simples
appels ou déclarations, annonce d'une entreprise sans effet sur son secteur.
importance : 90 = bouleversement mondial ; 75 = conséquence internationale ; 60 = conséquence nationale forte ;
sous 60 = pas majeur. « pays » : noms français des pays directement concernés.
morts : morts causés par un événement unique et récent, selon le titre ou l'extrait. 0 si rien n'est dit, ou si le chiffre est
un cumul (total d'une guerre, bilan annuel, statistique). Réponds pour chaque id, sans en ajouter."""
C_FUSION = """Voici tous les sujets retenus aujourd'hui.
groupes : réunis les id qui racontent le même événement OU ses suites immédiates (réactions, déclarations, bilans,
manifestations liées). Exemple : une frappe, sa condamnation par d'autres pays et sa justification à l'ONU forment un
seul groupe. Deux faits distincts dans un même conflit restent séparés. Mets en premier l'id du fait principal.
notes : une note d'importance pour CHAQUE id, en les comparant entre eux. Utilise toute l'échelle :
90 = bouleversement mondial ; 75 = conséquence internationale ; 60 = conséquence nationale forte ; 45 = secondaire ;
moins de 40 = nouvelle locale, opinion, article de fond, promotion d'un État ou d'une entreprise.
Une guerre ou une catastrophe meurtrière en Afrique compte autant qu'en Europe."""
C_FICHES = """Écris une fiche par événement, uniquement d'après ses articles.
- Les articles sont classés du plus récent au plus ancien ; certains n'ont qu'un titre. Lis TOUS les titres. Le fait nouveau le
  plus lourd de conséquences (rupture de relations, riposte, accord, bilan qui monte) doit être dans le titre ou le début du résumé.
- hors_sujet : id des articles qui parlent d'autre chose. Une page « en direct » ou une revue de presse mêle plusieurs
  sujets : n'en garde que ce qui concerne le titre. Ne mélange jamais deux événements dans une fiche.
- fait_nouveau : faux si les articles ne sont qu'une analyse, une tribune, un bilan annuel, une statistique cumulée, un rapport ou un conseil général, ou une prévision.
  Vrai si une épidémie, une guerre ou une catastrophe EN COURS franchit un seuil ou s'aggrave (exemple : 7 000 morts d'Ebola).
- faits_cles : faits précis et distincts qui complètent le résumé, un par ligne, du plus important au moins important.
  Jusqu'à 8 si l'événement a beaucoup d'articles (cibles, dirigeants tués ou visés, bilans, ripostes, pays touchés, énergie,
  transports, marchés, diplomatie, suite annoncée) ; vide si le résumé dit tout. Attribue ce qui n'est affirmé que par un camp.
- pourquoi : la CONSÉQUENCE pour le monde, une région, l'économie ou la vie des gens (« ce que ça change »). Jamais la cause
  ni la justification de l'événement, et jamais une répétition du résumé.
- article_principal : id de l'article qui annonce le plus directement le fait du titre, si possible en français ou en anglais.
- phrase : LE fait du jour en une phrase de 25 mots au plus, lisible seule.
- titre : court, factuel. resume : 2 à 4 phrases compréhensibles sans connaissance préalable. pourquoi : 1 à 2 phrases.
- termes : mots anglais utiles de l'actualité, avec leur traduction (3 au plus).
- versions : ce que dit chaque camp, avec les id des articles qui le montrent. N'attribue rien à un camp sans article.
  Si un média d'État parle de son propre pays ou de son adversaire, signale-le ; sinon, n'en dis rien. Un seul récit disponible = une seule version.
- probable : version la plus probable et la raison. Si rien ne permet de trancher, confiance = « impossible à trancher ».
  porte_sur : « fait établi » seulement si tu décris ce qui s'est déjà passé. N'écris pas une prévision ici : elle va dans scenarios.
- reactions : réactions PROBABLES des pays concernés (hypothèses). « appui » : le fait précis, écrit en une phrase,
  tiré des fiches pays ou des articles ; jamais un id ni un simple nom de pays. Il doit expliquer
  directement CETTE réaction (pas un rappel historique sans lien). Pas de fait, pas de réaction. Ne présente pas comme
  réaction probable ce qui a déjà eu lieu. Jamais de cliché national.
- chaine : étapes de cause à effet, de l'événement au quotidien ou aux marchés. Vide si trop spéculatif.
- entreprises : celles nommées dans les articles ou dont le lien est direct et évident. Effet « incertain » dans le doute.
- scenarios : 0 à 3, avec une échéance et un signal concret à surveiller. Aucun pourcentage. Aucun conseil d'achat ou de vente.
- termine : vrai seulement si l'AFFAIRE entière est close (procès jugé, trêve expirée, crue finie). Une mort ou une attaque
  dans un conflit en cours n'est jamais « terminé ».
- confirment : id de TOUS les articles qui rapportent bien le fait central du titre, et pas seulement un sujet voisin.
- dementi_par : id des articles qui réfutent l'information par une preuve ou une source indépendante. Le simple
  démenti d'une partie accusée ne compte pas : il va dans versions."""
C_VERIF = """Tu es le second relecteur. Compare chaque fiche à ses articles, phrase par phrase. fidele = faux si un fait,
chiffre, nom, lieu ou lien de cause du résumé ou des versions n'est pas dans les articles, ou si une incertitude
a disparu. Lis aussi tous les titres : si un fait majeur et récent y figure et manque
dans le résumé, c'est un problème. Liste les problèmes. Un titre d'article est une preuve suffisante.
resume_corrige : le résumé à publier, corrigé et fidèle (recopie-le s'il est bon). Il s'adresse au lecteur et parle de
l'événement : n'y commente jamais les articles, les extraits ou ta relecture.
faits_a_retirer : numéros (1, 2, 3…) des faits_cles qu'aucun article ne soutient."""
C_DOUBLONS = """Voici les fiches de la veille du jour. Réunis les id qui racontent le même fait sous deux titres différents
(exemple : « Yamal ralentit ses exportations » et « Ralentissement du GNL de Yamal »). Deux faits distincts d'un même conflit
ne sont pas des doublons. Ne renvoie que les groupes d'au moins deux id ; liste vide s'il n'y en a pas."""
C_SUIVI = """Relie les sujets d'aujourd'hui à ceux des jours précédents quand ils concernent la même affaire en cours :
même conflit entre les mêmes acteurs, même élection, même loi, même catastrophe. Un sujet d'aujourd'hui peut prolonger
plusieurs sujets passés. Deux affaires différentes dans un même pays ne sont pas liées. Donne une ligne pour CHAQUE id de « avant » :
l'id du sujet d'aujourd'hui qui le prolonge, ou « aucun »."""


TITRES_MAX = 45
GROS = 40            # au-delà, l'événement est traité seul, avec plus d'articles


def _donnees(e: Evenement, code: str, n: int) -> tuple[dict, dict]:
    """Les n premiers articles (récents, d'origines variées) avec extrait, les autres avec leur titre seul."""
    recents = sorted(e.articles, key=lambda a: a.date or "", reverse=True)
    vus, premiers, reste = set(), [], []
    for a in recents:
        (reste if a.origine in vus or a.type == "inconnu" else premiers).append(a)
        vus.add(a.origine)
    # Moitié pour la variété des sources, le reste pour les nouvelles les plus fraîches
    variete = premiers[:max(n - 4, n // 2)]
    detail = variete + [a for a in recents if a not in variete][:n - len(variete)]
    detail.sort(key=lambda a: a.date or "", reverse=True)
    tous = detail + [a for a in recents if a not in detail][:(130 if len(e.articles) > GROS else TITRES_MAX) - len(detail)]
    index = {f"{code}.A{i}": a for i, a in enumerate(tous, 1)}
    return {"id": code, "niveau": e.niveau, "articles": [
        {"id": k, "source": a.source_nom, "type": a.type, "etat": a.etat, "date": a.date, "titre": a.titre,
         **({"extrait": a.extrait} if i < len(detail) else {})} for i, (k, a) in enumerate(index.items())]}, index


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


def _lots_par_taille(x, n):
    """Un très gros événement passe seul : sinon il écrase les autres, ou l'inverse."""
    gros = [[d] for d in x if len(d["articles"]) > GROS]
    return gros + _lots([d for d in x if len(d["articles"]) <= GROS], n)


_META = re.compile(r"\b(l'article|les articles|cet article|un article|l'extrait|les extraits|le résumé|texte fourni|"
                   r"sans plus de détails|ne fournit|n'est pas précisé dans)\b", re.I)
_ANGLAIS = re.compile(r"\b(the|of|and|with|its|from|which|has been|are)\b")


def anglais(texte: str) -> bool:
    return len(_ANGLAIS.findall(texte)) >= 2


def candidats(evenements, n):
    return [e for e in evenements
            if e.niveau != "à vérifier" or len({a.groupe for a in e.articles}) >= 3][:n]


def _importance(base: float, nb_origines: int) -> int:
    return min(100, round(base + min(15, 5 * max(0, nb_origines - 1))))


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
               or (len(codes[k].origines) >= 4 and t["importance"] >= 40)
               or t["morts"] >= cfg["morts_min"]}
    for k, e in codes.items():                 # non trié mais très couvert : on ne le perd pas
        if tri and k not in tri and len(e.origines) >= 3:
            majeurs[k] = (e, {"importance": 60, "theme": "autre", "pays": [], "morts": 0})
    for k, e in codes.items():                 # pour comprendre un oubli après coup
        if k not in majeurs and len(e.origines) >= 2:
            print(f"Non retenu au tri ({tri.get(k, {}).get('importance', '?')}, {len(e.origines)} sources) : {e.titre[:110]}")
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
                    t["morts"] = max(t["morts"], t2["morts"])
                fiabilite.classer(e)
            notes, repeches = {n["id"]: n["importance"] for n in r["notes"]}, []
            for k in list(majeurs):
                e, t = majeurs[k]
                # Moyenne des deux avis de l'IA, plus un bonus si beaucoup de sources indépendantes en parlent
                t["base"] = (notes.get(k, t["importance"]) + t["importance"]) / 2
                t["importance"] = _importance(t["base"], len(e.origines))
                propagande = bool(e.origines) and all(o.startswith("etat:") for o in e.origines)
                seuil = 40 if len(e.origines) >= 4 else cfg["importance_min_etat"] if propagande else cfg["importance_min"]
                if t["morts"] >= cfg["morts_min"]:      # événement très meurtrier : toujours gardé
                    t["importance"] = max(t["importance"], cfg["importance_min"])
                elif t["importance"] < seuil:
                    repeches.append((t["importance"], k, majeurs.pop(k), propagande))
            # Certains modèles notent trop sévèrement : on complète avec les meilleurs écartés
            for note, k, x, propagande in sorted(repeches, key=lambda y: -y[0]):
                if len(majeurs) < cfg["sujets_plancher"] and note >= cfg["importance_plancher"] and not propagande:
                    majeurs[k] = x
                    x[1]["repeche"] = True
                else:
                    print(f"Écarté à la comparaison ({note}) : {x[0].titre[:110]}")
            print(f"Après fusion : {len(majeurs)} sujets")
        except (IAErreur, IAIndisponible) as x:
            erreurs.append(f"fusion des doublons ignorée : {x}")
    return sorted(majeurs.values(), key=lambda x: -x[1]["importance"])


def _nombres(texte: str) -> set[str]:
    texte = re.sub(r"(?<=\d)[\s\u00a0\u202f.,](?=\d{3}\b)", "", texte)
    return {n.replace(",", ".") for n in re.findall(r"\d+(?:[.,]\d+)?", texte)}


_CODE = re.compile(r"\bM\d+\.A\d+\b")


def _sans_codes(x, idx):
    """Remplace partout un code d'article (M1.A4) par le nom du média."""
    if isinstance(x, str):
        return _CODE.sub(lambda m: idx[m.group()].source_nom if m.group() in idx else "un article", x)
    if isinstance(x, list):
        return [_sans_codes(y, idx) for y in x]
    if isinstance(x, dict):
        return {k: _sans_codes(v, idx) for k, v in x.items()}
    return x


def _appui(texte: str, idx) -> str:
    """Un appui réduit à un code devient le titre de l'article ; un appui vide de sens est rejeté."""
    codes = [c for c in _CODE.findall(texte) if c in idx]
    reste = re.sub(r"[\W_]+", " ", _CODE.sub("", texte)).strip()
    if len(reste.split()) >= 5:
        return "" if anglais(texte) else texte.strip()
    return f"{idx[codes[0]].source_nom} : « {idx[codes[0]].titre} »" if codes else ""


def _confiance(probable: dict, niveau: str, nb_origines: int) -> str:
    """Plafond fixé par des règles, pas par l'IA."""
    c = probable["confiance"]
    if c == "élevée" and (niveau != "confirmé" or nb_origines < 3 or probable["porte_sur"] != "fait établi"):
        return "moyenne"
    return c


def _composer(e: Evenement, t: dict, idx: dict, f: dict | None, v: dict | None) -> dict:
    r = {"id": e.id, "titre_source": e.titre, "titre": e.titre, "phrase": "", "niveau": e.niveau, "raison": e.raison,
         "importance": t["importance"], "theme": t["theme"], "pays": t["pays"], "zones": e.zones,
         "analyse": None, "controle": "analyse indisponible", "problemes": [], "nb_articles": len(e.articles)}
    ecartes, rang = set(), {}
    if f:
        f = {k: x for k, x in f.items() if k not in ("id", "fait_nouveau")}
        principal = f.pop("article_principal")
        r["titre"], r["phrase"] = _sans_codes(f.pop("titre"), idx), _sans_codes(f.pop("phrase"), idx)
        confirment = [a for a in f.pop("confirment") if a in idx]
        cites = [a for ver in f["versions"] for a in ver["articles"] if a in idx]
        # Les articles qui confirment ET sont cités passent devant : le premier sert de lien principal
        # À égalité, un lien en français puis en anglais ; l'article désigné par l'IA passe en tête s'il confirme le fait
        rang = {a: ((a not in confirment) + (a not in cites), {"fr": 0, "en": 1}.get(idx[a].langue, 2)) for a in idx}
        if principal in confirment:
            rang[principal] = (-1, 0)
        ecartes = {a for a in f.pop("hors_sujet") if a in idx} - set(confirment) - set(cites)
        # Une version sans article réel derrière elle est supprimée
        for ver in f["versions"]:
            uniques = {idx[a].source_nom: idx[a].lien for a in ver.pop("articles") if a in idx}
            ver["sources"] = [{"nom": n, "lien": u} for n, u in uniques.items()]
        f["versions"] = [x for x in f["versions"] if x["sources"]]
        for x in f["reactions"]:
            x["appui"] = _appui(x["appui"], idx)
        f["reactions"] = [x for x in f["reactions"] if x["appui"]]
        # Niveau recompté sur les articles qui rapportent le fait ou sont cités ; il ne peut que baisser
        appuis = [idx[a] for a in dict.fromkeys(confirment + cites)]
        c = fiabilite.classer(Evenement(e.id, e.titre, appuis)) if appuis else None
        nb = len(c.origines) if c else 0
        # Des articles voisins ont pu gonfler la note : on la recalcule sur les sources qui rapportent le fait
        if "base" in t:
            r["importance"] = min(r["importance"], _importance(t["base"], nb))
        if r["niveau"] == "confirmé":
            if c and c.niveau == "confirmé":
                r["raison"] = c.raison
            else:
                r["niveau"] = "probable"
                r["raison"] = c.raison if c and c.niveau == "probable" else "aucun article ne confirme clairement le fait"
        contre = [idx[a] for a in f.pop("dementi_par") if a in idx and idx[a].type not in ("inconnu", "reseau", "etat")]
        if contre:
            r["niveau"], r["raison"] = "démenti", "réfuté par " + ", ".join(sorted({a.source_nom for a in contre}))
        f["probable"]["confiance"] = _confiance(f["probable"], r["niveau"], nb)
        if v is None:
            r["controle"] = "non relu"
        elif v["fidele"]:
            r["controle"] = "relu, fidèle aux articles"
        else:
            r["controle"], r["problemes"] = "corrigé à la relecture", _sans_codes(v["problemes"][:5], idx)
            corrige = v["resume_corrige"].strip()
            if corrige and not _META.search(corrige):
                f["resume"] = corrige
            elif corrige:                      # la relecture a commenté au lieu de corriger
                r["controle"] = "relu, réserves signalées"
        if v:
            f["faits_cles"] = [x for i, x in enumerate(f["faits_cles"], 1) if i not in v["faits_a_retirer"]]
        connus = _nombres(" ".join(f"{a.titre} {a.extrait} {(a.date or '')[:4]}" for a in idx.values()))
        f["faits_cles"] = [x for x in f["faits_cles"] if not _nombres(x) - connus][:8]   # chiffre introuvable : fait retiré
        absents = sorted(_nombres(f"{f['resume']} {r['phrase']}") - connus)
        if absents:
            r["problemes"].append("Chiffre non retrouvé tel quel dans les extraits : " + ", ".join(absents))
        r["analyse"] = _sans_codes(f, idx)
    r["sources"] = [{"nom": a.source_nom, "type": a.type, "etat": a.etat, "titre": a.titre, "lien": a.lien}
                    for k, a in sorted(idx.items(), key=lambda x: rang.get(x[0], (2, 2))) if k not in ecartes][:15]
    return r


def rediger(ia: IA, majeurs, fiches_pays: dict, cfg, erreurs) -> list[dict]:
    entrees, index = [], {}
    for i, (e, t) in enumerate(majeurs, 1):
        d, idx = _donnees(e, f"M{i}", cfg["articles_par_fiche"] * (3 if len(e.articles) > GROS else 1))
        d["fiches_pays"] = {p: fiches_pays[p] for p in t["pays"][:4] if p in fiches_pays}
        entrees.append(d)
        index[f"M{i}"] = idx
    fiches = _par_lots(ia, "fort", C_FICHES, _lots_par_taille(entrees, cfg["lot_fiches"]), S_FICHES, "fiches", erreurs)
    manquent = [d for d in entrees if d["id"] not in fiches]
    if fiches and manquent:                    # seconde chance, une par une
        fiches |= _par_lots(ia, "leger", C_FICHES, _lots(manquent, 1), S_FICHES, "fiches", erreurs)
    a_verifier = [{"id": d["id"], "articles": d["articles"],
                   "fiche": {k: fiches[d["id"]][k] for k in ("titre", "phrase", "resume", "pourquoi", "faits_cles", "versions")}}
                  for d in entrees if d["id"] in fiches]
    verifs = _par_lots(ia, "leger", C_VERIF, _lots_par_taille(a_verifier, cfg["lot_fiches"]), S_VERIF, "verifications", erreurs)

    sortie = []
    for i, (e, t) in enumerate(majeurs, 1):
        code = f"M{i}"
        f = fiches.get(code)
        fond = f is not None and not f["fait_nouveau"]
        if fiches and len(e.origines) < 4 and (fond or (f is None and t.get("morts", 0) < cfg["morts_min"])):
            print(f"Écarté ({'pas de fait nouveau' if f else 'analyse impossible'}) : {e.titre[:110]}")
            continue
        r = _composer(e, t, index[code], f, verifs.get(code))
        if "base" in t and r["importance"] < cfg["importance_plancher" if t.get("repeche") else "importance_min"] and t.get("morts", 0) < cfg["morts_min"]:
            print(f"Écarté après recompte des sources ({r['importance']}) : {r['titre'][:110]}")
            continue
        sortie.append(r)
    return sorted(_dedoublonner(ia, sortie), key=lambda r: -r["importance"])


def _dedoublonner(ia: IA, fiches: list[dict]) -> list[dict]:
    """Dernier filet : deux fiches sur le même fait n'en font plus qu'une."""
    if len(fiches) < 2:
        return fiches
    try:
        groupes = ia.demander("leger", C_DOUBLONS, [
            {"id": f"F{i}", "titre": f["titre"], "phrase": f["phrase"]} for i, f in enumerate(fiches)], S_DOUBLONS)["groupes"]
    except (IAErreur, IAIndisponible) as x:
        print(f"Recherche des doublons impossible : {x}")
        return fiches
    noms, retirees = {f"F{i}": f for i, f in enumerate(fiches)}, set()
    for g in groupes:
        g = [n for n in dict.fromkeys(g) if n in noms and n not in retirees]
        if not 2 <= len(g) <= 3:               # un « doublon » de quatre fiches est une erreur de l'IA
            continue
        g.sort(key=lambda n: (-len({s["nom"] for s in noms[n]["sources"]}), -noms[n]["importance"]))
        garde = noms[g[0]]
        for n in g[1:]:
            print(f"Doublon : {noms[n]['titre'][:80]} -> {garde['titre'][:80]}")
            liens = {s["lien"] for s in garde["sources"]}
            garde["sources"] += [s for s in noms[n]["sources"] if s["lien"] not in liens]
            garde["nb_articles"] += noms[n]["nb_articles"]
            garde["importance"] = max(garde["importance"], noms[n]["importance"])
            retirees.add(n)
    return [f for n, f in noms.items() if n not in retirees]


def rapprocher(ia: IA, fiches: list[dict], anciens: list[dict]) -> dict[int, list[int]]:
    """Quels sujets passés chaque fiche prolonge-t-elle ? {n° fiche: [n° anciens]}"""
    r = ia.demander("leger", C_SUIVI, {
        "aujourdhui": [{"id": f"F{i}", "titre": f["titre"], "resume": f["phrase"]} for i, f in enumerate(fiches)],
        "avant": [{"id": f"H{j}", "titre": m["titre"]} for j, m in enumerate(anciens)]}, S_SUIVI)
    liens, pris = {}, set()
    for x in r["liens"]:
        f, h = re.fullmatch(r"F(\d+)", x["aujourdhui"]), re.fullmatch(r"H(\d+)", x["avant"])
        if f and h and int(f[1]) < len(fiches) and int(h[1]) < len(anciens) and int(h[1]) not in pris:
            pris.add(int(h[1]))
            liens.setdefault(int(f[1]), []).append(int(h[1]))
    print(f"Suivi : {len(anciens)} sujets passés, {len(pris)} reliés par l'IA")
    return liens
