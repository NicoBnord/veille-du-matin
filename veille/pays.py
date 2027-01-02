"""Fiches pays : faits tirés de Wikipédia (avec extrait contrôlé) et chiffres de la Banque mondiale."""
import json
import re
import time
from datetime import date
from pathlib import Path
from urllib.parse import quote

from .analyse import T, _liste, _obj, anglais
from .collecte import telecharger
from .ia import IA, IAErreur

RUBRIQUES = {"besoins_vitaux": "Besoins vitaux", "dependances": "Dépendances", "allies": "Alliés et partenaires",
             "rivaux": "Rivaux", "priorites": "Priorités du pouvoir", "contraintes": "Contraintes intérieures",
             "lignes_rouges": "Lignes rouges", "reactions_passees": "Réactions passées"}
VERSION = 2            # à augmenter pour refaire toutes les fiches
_FAIT = _obj(fait=T, page={"type": "integer"}, extrait=T)
SCHEMA = _obj(**{r: _liste(_FAIT, maxItems=5) for r in RUBRIQUES})
CONSIGNE = """Remplis la fiche du pays uniquement d'après les pages fournies : 3 à 5 faits par rubrique quand les pages le permettent.
Préfère les faits récents à l'histoire ancienne. Chaque fait : une phrase courte en FRANÇAIS
correct, avec tous les accents et les nombres en chiffres,
« page » = numéro de la page, « extrait » = 5 à 14 mots RECOPIÉS EXACTEMENT de cette page (en anglais) qui le prouvent.
Donne les dates quand la page les donne. Rubrique vide si la page ne dit rien. Jamais de trait de caractère national."""


def _normal(t: str) -> str:
    return re.sub(r"\W+", " ", t.lower()).strip()


def filtrer(brut: dict, pages: list[dict]) -> dict:
    """Garde seulement les faits dont l'extrait existe mot pour mot dans la page citée."""
    textes = [_normal(p["texte"]) for p in pages]
    res = {}
    for r in RUBRIQUES:
        res[r] = [{"fait": f["fait"], "source": f["page"]} for f in brut[r]
                  if 1 <= f["page"] <= len(pages) and len(_normal(f["extrait"]).split()) >= 4
                  and _normal(f["extrait"]) in textes[f["page"] - 1]]
    return res


def _wikipedia(titre: str, cfg_c: dict, limite: int) -> dict | None:
    time.sleep(3)                               # Wikipédia limite les appels rapprochés
    r = json.loads(telecharger("https://en.wikipedia.org/w/api.php", {**cfg_c, "essais": 4}, {
        "action": "query", "prop": "extracts|info", "explaintext": 1, "redirects": 1,
        "titles": titre, "format": "json", "formatversion": 2}, attente=20))
    p = r["query"]["pages"][0]
    if p.get("missing") or not p.get("extract"):
        return None
    return {"titre": p["title"], "texte": p["extract"][:limite],
            "lien": f"https://en.wikipedia.org/w/index.php?title={quote(p['title'].replace(' ', '_'))}&oldid={p['lastrevid']}"}


def _indicateur(code_pays: str, ind: str, cfg_c: dict) -> dict | None:
    r = json.loads(telecharger(f"https://api.worldbank.org/v2/country/{code_pays}/indicator/{ind}", cfg_c,
                               {"format": "json", "mrnev": 1}))
    if len(r) < 2 or not r[1]:
        return None
    return {"valeur": r[1][0]["value"], "annee": r[1][0]["date"],
            "lien": f"https://data.worldbank.org/indicator/{ind}?locations={code_pays}"}


def mettre_a_jour(ia: IA, conf: dict, reglages: dict, dossier: Path, jour: str, maximum: int) -> list[str]:
    """Refait les fiches absentes ou trop vieilles. Renvoie les messages d'erreur."""
    dossier.mkdir(exist_ok=True)
    cfg, erreurs, a_faire = reglages["pays"], [], []
    for p in conf["pays"]:
        f = dossier / f"{p['code']}.json"
        maj = json.loads(f.read_text(encoding="utf-8"))["date"] if f.exists() else "2000-01-01"
        if f.exists() and json.loads(f.read_text(encoding="utf-8")).get("version", 1) < VERSION:
            maj = "2000-01-01"
        if (date.fromisoformat(jour) - date.fromisoformat(maj)).days >= cfg["jours_validite"]:
            a_faire.append((maj, p, f))
    for _, p, f in sorted(a_faire, key=lambda x: x[0])[:maximum]:
        try:
            pages = [w for t in conf["pages"]
                     if (w := _wikipedia(t.format(en=p["en"]), reglages["collecte"], cfg["caracteres_par_page"]))]
            if not pages:
                raise IAErreur("aucune page trouvée")
            chiffres = []
            for ind, nom in conf["indicateurs"].items():
                try:
                    if x := _indicateur(p["code"], ind, reglages["collecte"]):
                        chiffres.append({"nom": nom, **x})
                except Exception:
                    erreurs.append(f"{p['nom']} : indicateur {ind} indisponible")
            for essai in range(3):
                brut = ia.demander("leger", CONSIGNE, {"pays": p["nom"], "pages": [
                    {"page": i, "titre": w["titre"], "texte": w["texte"]} for i, w in enumerate(pages, 1)]}, SCHEMA)
                tous = [x["fait"] for r in brut.values() for x in r]
                if tous and not any(anglais(x) for x in tous) and sum(bool(re.search("[éèêàçôîù]", x)) for x in tous) > len(tous) / 2:
                    break
            else:
                raise IAErreur("fiche mal écrite (anglais ou sans accents)")
            faits = filtrer(brut, pages)
            print(f"{p['nom']} : {sum(map(len, faits.values()))} faits prouvés sur {sum(map(len, brut.values()))} proposés")
            if sum(map(len, faits.values())) < 5:
                raise IAErreur("trop peu de faits prouvés, ancienne fiche conservée")
            f.write_text(json.dumps({"code": p["code"], "nom": p["nom"], "version": VERSION, "date": jour, "faits": faits, "chiffres": chiffres,
                                     "pages": [{"titre": w["titre"], "lien": w["lien"]} for w in pages]},
                                    ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception as e:      # une fiche ratée ne bloque pas les autres
            erreurs.append(f"Fiche {p['nom']} : {type(e).__name__} {str(e)[:120]}")
    return erreurs


def lire(dossier: Path) -> list[dict]:
    return [json.loads(f.read_text(encoding="utf-8")) for f in sorted(dossier.glob("*.json"))]


def pour_ia(fiches: list[dict]) -> dict:
    """Version courte : 3 faits par rubrique."""
    return {f["nom"]: {RUBRIQUES[r]: [x["fait"] for x in f["faits"][r][:3]] for r in RUBRIQUES if f["faits"][r]}
            for f in fiches}
