"""Lecture des flux RSS et de GDELT. Le texte reçu est une donnée, jamais une consigne."""
import calendar
import html
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

import feedparser
import requests

from .modeles import Article, EtatSource

GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"


def nettoyer(texte: str, limite: int = 0) -> str:
    texte = re.sub(r"(?is)<(script|style).*?</\1>", " ", texte or "")
    texte = html.unescape(re.sub(r"<[^>]+>", " ", texte))
    texte = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\u200b-\u200f\u202a-\u202e]", " ", texte)).strip()
    if limite and len(texte) > limite:
        texte = texte[:limite].rsplit(" ", 1)[0] + "…"
    return texte


def lien_propre(url: str) -> str:
    """Retire les paramètres de suivi ; n'accepte que http(s)."""
    try:
        p = urlsplit((url or "").strip())
    except ValueError:
        return ""
    if p.scheme not in ("http", "https") or not p.netloc:
        return ""
    q = [(k, v) for k, v in parse_qsl(p.query) if not re.match(r"(?i)utm_|fbclid|gclid|maca$|at_", k)]
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(q), ""))


def telecharger(url: str, cfg: dict, params: dict | None = None, attente: int = 2) -> bytes:
    limite = int(cfg["taille_max_mo"] * 1024 * 1024)
    for essai in range(cfg["essais"]):
        try:
            with requests.get(url, params=params, timeout=cfg["delai_secondes"], stream=True,
                              headers={"User-Agent": cfg["agent"], "Accept": "*/*"}) as r:
                if r.status_code != 200:
                    raise RuntimeError(f"HTTP {r.status_code}")
                corps = bytearray()
                for bloc in r.iter_content(65536):
                    corps += bloc
                    if len(corps) > limite:
                        raise RuntimeError("flux trop volumineux")
                return bytes(corps)
        except (requests.RequestException, RuntimeError) as e:
            if essai + 1 == cfg["essais"]:
                raise RuntimeError(str(e) if isinstance(e, RuntimeError) else type(e).__name__) from e
            time.sleep(attente * (essai + 1))
    raise RuntimeError("aucun essai")


def _date(entree) -> datetime | None:
    t = entree.get("published_parsed") or entree.get("updated_parsed")
    return datetime.fromtimestamp(calendar.timegm(t), timezone.utc) if t else None


def lire_source(src: dict, cfg: dict, maintenant: datetime) -> tuple[list[Article], EtatSource]:
    etat = EtatSource(src["id"], src["nom"], False)
    try:
        flux = feedparser.parse(telecharger(src["url"], cfg))
    except Exception as e:  # une source en panne ne doit jamais arrêter la veille
        etat.erreur = str(e)[:150]
        return [], etat
    etat.total = len(flux.entries)
    if not flux.entries:
        etat.erreur = "réponse sans article (page web, blocage ou flux vide)"
        return [], etat

    debut = maintenant - timedelta(hours=cfg["fenetre_heures"])
    articles, dates, vus = [], [], set()
    for e in flux.entries:
        titre, lien = nettoyer(e.get("title", ""), 300), lien_propre(e.get("link", ""))
        if not titre or not lien or lien in vus:
            continue
        vus.add(lien)
        d = _date(e)
        if d:
            if d > maintenant + timedelta(hours=3):
                continue                      # date impossible : on ignore
            dates.append(d)
            if d < debut:
                continue
        brut = nettoyer(e.get("summary", ""))
        a = Article(src["id"], src["nom"], src["type"], titre, lien,
                    nettoyer(brut, cfg["extrait_max_caracteres"]), d.isoformat() if d else None,
                    src.get("langue", ""), src.get("zone", ""), src.get("etat", ""),
                    src.get("groupe", src["id"]), src.get("preuve_directe", False))
        a.origine = trouver_origine(a, f"{e.get('author', '')} {brut}")
        articles.append(a)

    if not dates:
        etat.erreur = "aucune date dans le flux : fraîcheur invérifiable"
        return [], etat
    etat.dernier = max(dates).isoformat()
    if (maintenant - max(dates)).days >= src.get("age_max_jours", 3):
        etat.erreur = f"flux figé, dernier article du {max(dates):%d/%m/%Y}"
        return [], etat
    etat.ok, etat.recents = True, len(articles)
    return articles, etat


# --- Origine réelle : une dépêche reprise par dix médias reste UNE source -----
_AGENCES = {
    "agence:Reuters": r"\bReuters\b",
    "agence:AFP": r"\bAFP\b|Agence France-Presse",
    "agence:AP": r"\(AP\)|\bAssociated Press\b",
    "agence:Xinhua": r"\(Xinhua\)|\bXinhua\s*[-–—]",
    "agence:TASS": r"/TASS/|\(TASS\)",
    "agence:EFE": r"\(EFE\)",
}


def trouver_origine(a: Article, contexte: str) -> str:
    if a.source_id == "tass":
        return "etat:Russie"
    for nom, motif in _AGENCES.items():
        if re.search(motif, contexte):
            return nom
    if a.type == "agregateur":
        m = re.match(r"\s*\[([^\]]{2,60})\]", a.extrait)
        return f"journal:{m.group(1).strip()}" if m else f"source:{a.source_id}"
    if a.type == "etat" and a.etat:
        return f"etat:{a.etat}"               # deux médias du même État = une source
    return f"source:{a.groupe or a.source_id}"


def lire_gdelt(cfg_g: dict, cfg: dict, maintenant: datetime) -> tuple[list[Article], EtatSource]:
    """GDELT sert à repérer ce que nos sources ratent ; il ne confirme jamais rien."""
    etat, articles, erreurs, vus = EtatSource("gdelt", "GDELT", False), [], [], set()
    for i, r in enumerate(cfg_g["requetes"]):
        if i:
            time.sleep(cfg_g["pause_secondes"])
        try:
            corps = telecharger(GDELT, {**cfg, "essais": 1}, {
                "query": r["q"], "mode": "artlist", "format": "json", "sort": "hybridrel",
                "timespan": "24h", "maxrecords": cfg_g["max_par_requete"]})
            lot = json.loads(corps, strict=False).get("articles", [])
        except Exception as e:
            erreurs.append(f"{r['theme']} : {str(e)[:60]}")
            if len(erreurs) == 2 and not articles:
                erreurs.append("abandon")       # GDELT refuse : inutile d'insister
                break
            continue
        for x in lot:
            lien, titre = lien_propre(x.get("url", "")), nettoyer(x.get("title", ""), 300)
            if not lien or not titre or lien in vus:
                continue
            vus.add(lien)
            try:
                d = datetime.strptime(x["seendate"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            except (KeyError, ValueError):
                continue
            dom = x.get("domain", "?")
            articles.append(Article("gdelt", dom, "inconnu", titre, lien, "", d.isoformat(),
                                    x.get("language", ""), "", "", dom, False, f"inconnu:{dom}"))
    etat.ok, etat.total, etat.recents = bool(articles), len(articles), len(articles)
    etat.dernier = max((a.date for a in articles), default=None)
    etat.erreur = " ; ".join(erreurs)[:300]
    return articles, etat


def collecter(sources: list[dict], reglages: dict, maintenant: datetime):
    cfg = reglages["collecte"]
    actives = [s for s in sources if s.get("statut", "actif") == "actif"]
    with ThreadPoolExecutor(cfg["parallelisme"]) as ex:
        resultats = list(ex.map(lambda s: lire_source(s, cfg, maintenant), actives))
    articles = [a for lot, _ in resultats for a in lot]
    etats = [e for _, e in resultats]
    gdelt = None
    if reglages["gdelt"]["actif"]:
        lot, gdelt = lire_gdelt(reglages["gdelt"], cfg, maintenant)
        connus = {a.lien for a in articles}
        articles += [a for a in lot if a.lien not in connus]
    return articles, etats, gdelt
