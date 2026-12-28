"""Structures de données partagées."""
from dataclasses import dataclass, field


@dataclass
class Article:
    source_id: str
    source_nom: str
    type: str
    titre: str
    lien: str
    extrait: str = ""
    date: str | None = None          # ISO 8601 UTC, None si le flux n'en donne pas
    langue: str = ""
    zone: str = ""
    etat: str = ""                   # pays propriétaire pour un média d'État
    groupe: str = ""
    preuve_directe: bool = False
    origine: str = ""                # d'où vient vraiment l'info (agence, journal repris…)


@dataclass
class EtatSource:
    id: str
    nom: str
    ok: bool
    recents: int = 0
    total: int = 0
    dernier: str | None = None
    erreur: str = ""


@dataclass
class Evenement:
    id: str
    titre: str
    articles: list[Article]
    niveau: str = ""
    raison: str = ""
    origines: list[str] = field(default_factory=list)
    dementi_signale: bool = False
    zones: list[str] = field(default_factory=list)
