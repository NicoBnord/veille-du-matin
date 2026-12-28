"""Regroupe les articles qui parlent du même événement, même en langues différentes."""
import hashlib
import re

import numpy as np
from sklearn.cluster import AgglomerativeClustering
from sklearn.feature_extraction.text import TfidfVectorizer

from .modeles import Article, Evenement


def texte(a: Article) -> str:
    extrait = re.sub(r"^\s*\[[^\]]{2,60}\]\s*", "", a.extrait)
    return f"{a.titre}. {extrait[:200]}" if extrait else a.titre


def vectoriser(textes: list[str], cfg: dict) -> tuple[np.ndarray, float, str]:
    """Renvoie (vecteurs normalisés, seuil, avertissement éventuel)."""
    try:
        from fastembed import TextEmbedding
        modele = TextEmbedding(cfg["modele"], cache_dir=".cache/modeles")
        v = np.array(list(modele.embed(textes, batch_size=64)), dtype=np.float32)
        seuil, avis = cfg["seuil"], ""
    except Exception as e:
        v = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True,
                            max_features=30000).fit_transform(textes).toarray().astype(np.float32)
        seuil = cfg["seuil_secours"]
        avis = ("Modèle multilingue indisponible (" + type(e).__name__ + ") : regroupement de secours, "
                "les articles de langues différentes ne sont PAS rapprochés.")
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9), seuil, avis


def regrouper(articles: list[Article], cfg: dict, vecteurs=None, seuil=None):
    """Renvoie (événements, couples douteux, avertissement)."""
    avis = ""
    if len(articles) > cfg["max_articles"]:
        avis = f"{len(articles)} articles, seuls les {cfg['max_articles']} premiers sont analysés. "
        articles = articles[:cfg["max_articles"]]
    if not articles:
        return [], [], avis
    if vecteurs is None:
        vecteurs, seuil, a2 = vectoriser([texte(a) for a in articles], cfg)
        avis += a2
    if len(articles) == 1:
        etiquettes = np.array([0])
    else:
        etiquettes = AgglomerativeClustering(
            n_clusters=None, metric="cosine", linkage="average",
            distance_threshold=1 - seuil).fit_predict(vecteurs)

    evenements, centres = [], []
    for n in range(etiquettes.max() + 1):
        idx = np.flatnonzero(etiquettes == n)
        c = vecteurs[idx].mean(axis=0)
        c /= max(np.linalg.norm(c), 1e-9)
        # Titre : l'article le plus central, en préférant une source de notre liste
        meilleur = max(idx, key=lambda i: (articles[i].type != "inconnu", float(vecteurs[i] @ c)))
        lot = sorted((articles[i] for i in idx), key=lambda a: a.date or "")
        ident = hashlib.sha1(min(a.lien for a in lot).encode()).hexdigest()[:10]
        evenements.append(Evenement(ident, articles[meilleur].titre, lot,
                                    zones=sorted({a.zone for a in lot if a.zone})))
        centres.append(c)

    m = np.array(centres)
    sim = np.triu(m @ m.T, 1)
    ii, jj = np.where((sim >= seuil - cfg["marge_doute"]) & (sim > 0))
    connus = [any(a.type != "inconnu" for a in e.articles) for e in evenements]
    doutes = sorted(((float(sim[i, j]), evenements[i].titre, evenements[j].titre)
                     for i, j in zip(ii, jj) if connus[i] and connus[j]), reverse=True)[:25]
    return evenements, doutes, avis


def _mots(a: Article) -> set[str]:
    m = re.findall(r"\w+", texte(a).lower())
    return {" ".join(m[i:i + 3]) for i in range(len(m) - 2)}


def fusionner_reprises(e: Evenement) -> None:
    """Deux textes presque identiques = une même dépêche, même sans signature d'agence."""
    lots = [(a, _mots(a)) for a in e.articles]
    for i, (a, ma) in enumerate(lots):
        for b, mb in lots[i + 1:]:
            if a.origine != b.origine and min(len(ma), len(mb)) >= 5 \
                    and len(ma & mb) / len(ma | mb) >= 0.6:
                # L'agence, si elle est connue, donne son nom à l'origine commune
                gagnante, perdante = sorted((a.origine, b.origine),
                                            key=lambda o: (not o.startswith("agence:"),
                                                           o.startswith("inconnu:"), o))
                for x in e.articles:
                    if x.origine == perdante:
                        x.origine = gagnante
