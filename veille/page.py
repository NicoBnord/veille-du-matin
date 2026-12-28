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
    blocs = [f"<b>Veille du {date_fr(e['date'])}</b>\n{len(e['fiches'])} événements majeurs"]
    blocs += [f"⚠️ {x(a[:300])}" for a in e["avis"][:4]]
    for f in e["fiches"]:
        texte = f["analyse"]["pourquoi"] if f["analyse"] else "Analyse indisponible."
        blocs.append(f"<b><a href=\"{x(f['sources'][0]['lien'])}\">{x(f['titre'][:250])}</a></b>\n"
                     f"<i>{f['statut']} · {f['niveau']}</i>\n{x(texte[:500])}")
    if e["silencieux"]:
        blocs.append("<b>Sans nouvelles depuis hier</b>\n" + "\n".join(f"– {x(t[:200])}" for t in e["silencieux"][:8]))
    if url:
        blocs.append(f"<a href=\"{x(url)}\">Lire les analyses complètes</a>")
    res = [""]
    for b in blocs:
        if len(res[-1]) + len(b) + 2 > limite:
            res.append("")
        res[-1] += ("\n\n" if res[-1] else "") + b
    return res
