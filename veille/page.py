"""Page web, e-mail et message Telegram. Tout texte externe est échappé automatiquement."""
import html
from datetime import date
from pathlib import Path

import jinja2

from .pays import RUBRIQUES
from .rapport import ETIQUETTES

ENV = jinja2.Environment(loader=jinja2.FileSystemLoader(Path(__file__).parent / "gabarits"), autoescape=True,
                         trim_blocks=True, lstrip_blocks=True)
_JOURS = "lundi mardi mercredi jeudi vendredi samedi dimanche".split()
_MOIS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()


def date_fr(j: str) -> str:
    d = date.fromisoformat(j)
    return f"{_JOURS[d.weekday()]} {'1er' if d.day == 1 else d.day} {_MOIS[d.month - 1]} {d.year}"


ENV.filters["date_fr"] = date_fr
ENV.filters["type_source"] = lambda s: ETIQUETTES.get(s["type"], "?") + (f" ({s['etat']})" if s.get("etat") else "")


def accroche(f: dict) -> str:
    """Le fait du jour en une phrase."""
    return f.get("phrase") or (f["analyse"]["pourquoi"] if f["analyse"] else "Analyse indisponible.")


def ranger(fiches: list[dict], nb: int = 5) -> tuple[list[dict], list[tuple[str, list[dict]]]]:
    """Les sujets les plus importants, puis le reste par thème."""
    themes = {}
    for f in fiches[nb:]:
        themes.setdefault(f["theme"], []).append(f)
    return fiches[:nb], sorted(themes.items(), key=lambda t: (t[0] == "autre", -len(t[1])))


ENV.globals.update(ranger=ranger, accroche=accroche)


def generer(dossier: Path, editions: list[dict], fiches_pays: list[dict]) -> None:
    """editions : de la plus récente à la plus ancienne."""
    (dossier / "jours").mkdir(parents=True, exist_ok=True)
    jours, t = [e["date"] for e in editions], ENV.get_template("jour.html")
    for i, e in enumerate(editions):
        (dossier / "jours" / f"{e['date']}.html").write_text(t.render(e=e, jours=jours, racine="../"), encoding="utf-8")
        if i == 0:
            (dossier / "index.html").write_text(t.render(e=e, jours=jours, racine=""), encoding="utf-8")
    (dossier / "pays.html").write_text(ENV.get_template("pays.html").render(
        pays=sorted(fiches_pays, key=lambda f: f["nom"]), rubriques=RUBRIQUES, racine=""), encoding="utf-8")


def fichier(e: dict) -> tuple[str, bytes, str]:
    """La page du jour en un seul fichier autonome, pour Telegram."""
    corps = ENV.get_template("jour.html").render(e=e, jours=[], racine="", autonome=True)
    return f"veille-{e['date']}.html", corps.encode(), "Analyses complètes : ouvre ce fichier."


def courriel(e: dict, url: str) -> tuple[str, str, str]:
    n = len(e["fiches"])
    sujet = f"Veille du {date_fr(e['date'])} : {n} événement{'s' if n > 1 else ''} majeur{'s' if n > 1 else ''}"
    lignes = [sujet, url, ""]
    for f in e["fiches"]:
        a = f["analyse"]
        lignes += [f"■ {f['titre']} [{f['statut']}, {f['niveau']}]", a["resume"] if a else "Analyse indisponible.",
                   f["sources"][0]["lien"], ""]
    return sujet, "\n".join(lignes), ENV.get_template("email.html").render(e=e, url=url)


def messages_telegram(e: dict, url: str, limite: int = 3900) -> list[str]:
    x = html.escape
    lien = lambda f: f"<a href=\"{x(f['sources'][0]['lien'])}\">{x(f['titre'][:200])}</a>"
    etat = lambda f: f"{f['statut']} · {f['niveau']}"
    une, themes = ranger(e["fiches"])
    blocs = [f"<b>Veille du {date_fr(e['date'])}</b>\n{len(e['fiches'])} événements majeurs"]
    if une:
        blocs.append("<b>L'ESSENTIEL</b>")
        for i, f in enumerate(une, 1):
            # Les points clés du sujet n°1, et de tout autre événement hors norme
            cles = (f["analyse"] or {}).get("faits_cles", [])[:5] if i == 1 or f.get("nb_articles", 0) > 40 else []
            blocs.append(f"{i}. <b>{lien(f)}</b>\n{x(accroche(f)[:350])}\n"
                         + "".join(f"   – {x(c[:220])}\n" for c in cles) + f"<i>{etat(f)}</i>")
    faible = lambda f: f["niveau"] == "probable" and f.get("importance", 100) < 58
    bref = [f for _, fiches in themes for f in fiches if faible(f)]
    themes = [(t, reste) for t, fiches in themes if (reste := [f for f in fiches if not faible(f)])]
    if bref:
        themes.append(("En bref, une seule source", bref))
    for t, fiches in themes:
        lignes = [f"• {lien(f)} <i>({etat(f)})</i>" for f in fiches]
        blocs.append(f"<b>{x(t.upper())}</b>\n" + lignes[0])
        blocs += lignes[1:]
    if e["silencieux"]:
        blocs.append("<b>SANS NOUVELLES DEPUIS HIER</b>\n" + "\n".join(f"– {x(t[:200])}" for t in e["silencieux"][:8]))
    if e["avis"]:
        blocs.append("⚠️ " + x(" ".join(e["avis"])[:600]))
    if url:
        blocs.append(f"<a href=\"{x(url)}\">Lire les analyses complètes</a>")
    res = [""]
    for b in blocs:
        if len(res[-1]) + len(b) + 2 > limite:
            res.append("")
        res[-1] += ("\n\n" if res[-1] and not b.startswith("•") else "\n" if res[-1] else "") + b
    return res
