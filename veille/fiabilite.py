"""Niveaux du cahier : confirmé, probable, rumeur (+ « à vérifier » pour GDELT seul).

« Démenti » n'est PAS attribué ici : « L'Iran dément… » est la version d'un camp,
pas la preuve que l'info est fausse. On pose un signal ; l'IA tranchera à l'étape 2.
"""
import re

from .modeles import Evenement
from .regroupement import fusionner_reprises

_DEMENTI = re.compile(
    r"\b(den(?:y|ies|ied)|refut\w+|debunk\w+|dément\w*|démenti\w*|infox|desmient\w+|"
    r"desment\w+|niega|nega)\b", re.I)


def classer(e: Evenement) -> Evenement:
    fusionner_reprises(e)
    etiquetes = [a for a in e.articles if a.type not in ("inconnu", "reseau")]
    e.origines = sorted({a.origine for a in etiquetes})
    # Un même média ne compte qu'une fois, même s'il publie une dépêche et un article maison.
    # Un agrégateur compte au plus pour deux : ses « journaux » sont parfois des communiqués.
    medias = {a.source_id for a in etiquetes}
    plafond = len(medias) + any(a.type == "agregateur" for a in etiquetes)
    e.origines = e.origines[:plafond] if all(not o.startswith("etat:") for o in e.origines) else \
        sorted(e.origines, key=lambda o: o.startswith("etat:"))[:plafond]
    hors_etat = [o for o in e.origines if not o.startswith("etat:")]
    e.dementi_signale = any(_DEMENTI.search(a.titre) for a in e.articles)

    if any(a.preuve_directe for a in etiquetes):
        nom = next(a.source_nom for a in etiquetes if a.preuve_directe)
        e.niveau, e.raison = "confirmé", f"annonce officielle : {nom}"
    elif len(e.origines) >= 2 and hors_etat:
        e.niveau, e.raison = "confirmé", f"{len(e.origines)} sources indépendantes"
    elif len(e.origines) >= 2:
        e.niveau, e.raison = "probable", "uniquement des médias d'État"
    elif e.origines:
        n = len(etiquetes)
        e.niveau = "probable"
        e.raison = (f"{n} articles mais une seule origine ({e.origines[0].split(':', 1)[1]})"
                    if n > 1 else "une seule source")
    elif any(a.type == "reseau" for a in e.articles):
        e.niveau, e.raison = "rumeur", "réseaux sociaux seulement"
    else:
        e.niveau, e.raison = "à vérifier", "vu par GDELT, absent de nos sources"
    return e


def trier(evenements: list[Evenement]) -> list[Evenement]:
    """Ordre provisoire par couverture. L'importance réelle sera jugée à l'étape 2."""
    return sorted(evenements, key=lambda e: (-len(e.origines), -len(e.zones), -len(e.articles), e.titre))
