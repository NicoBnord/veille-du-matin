"""Rapport lisible (Markdown) et données complètes (JSON)."""
import json
import re
from dataclasses import asdict
from pathlib import Path

ETIQUETTES = {"etat": "média d'État", "public": "média public", "prive": "privé", "exil": "en exil",
              "institution": "institution", "agregateur": "agrégateur", "reseau": "réseau social",
              "inconnu": "non étiqueté"}


def md(t: str) -> str:
    """Neutralise le Markdown et le HTML contenus dans les titres."""
    return re.sub(r"([\\`*_\[\]<>|#])", r"\\\1", t)


def _lien(u: str) -> str:
    return u.replace("(", "%28").replace(")", "%29").replace(" ", "%20")


def ecrire(dossier: Path, date: str, evenements, etats, gdelt, ecartees, doutes, avis: list[str]):
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / "evenements.json").write_text(json.dumps({
        "date": date, "avis": avis, "evenements": [asdict(e) for e in evenements],
        "sources": [asdict(e) for e in etats + ([gdelt] if gdelt else [])]},
        ensure_ascii=False, indent=1), encoding="utf-8")

    suivis = [e for e in evenements if e.niveau != "à vérifier"]
    gd = [e for e in evenements if e.niveau == "à vérifier"]
    compte = {n: sum(e.niveau == n for e in suivis) for n in ("confirmé", "probable", "rumeur")}
    ok = sum(e.ok for e in etats)
    L = [f"# Collecte du {date}", "",
         f"**{len(suivis)} événements** : {compte['confirmé']} confirmés, {compte['probable']} probables, "
         f"{compte['rumeur']} rumeurs. Sources : **{ok}/{len(etats)}** en marche.", ""]
    L += [f"> ⚠️ {a}\n" for a in avis]
    L += ["## Événements", ""]
    for e in suivis:
        signe = " · ⚠️ un démenti est mentionné" if e.dementi_signale else ""
        L.append(f"### {md(e.titre)}")
        L.append(f"**{e.niveau}** ({md(e.raison)}){signe}\n")
        for a in e.articles[:12]:
            L.append(f"- {md(a.source_nom)} ({ETIQUETTES[a.type]}) : [{md(a.titre)}]({_lien(a.lien)})")
        if len(e.articles) > 12:
            L.append(f"- … et {len(e.articles) - 12} autres articles")
        L.append("")
    L += ["## Vus par GDELT, absents de nos sources", "",
          "Aide à repérer les oublis. Seuls les sujets repris par 3 sites ou plus sont listés.", ""]
    gros = [e for e in gd if len({a.groupe for a in e.articles}) >= 3]
    L += [f"- {md(e.titre)} ({len(e.articles)} articles) [lien]({_lien(e.articles[0].lien)})"
          for e in sorted(gros, key=lambda e: -len(e.articles))[:40]] or ["Rien."]
    L += ["", "## Regroupements à vérifier", "",
          "Couples restés séparés de justesse. S'il s'agit du même événement, le seuil est trop haut.", ""]
    L += [f"- {s:.2f} : {md(a)} ↔ {md(b)}" for s, a, b in doutes] or ["Aucun."]
    L += ["", "## État des sources", "", "| Source | État | Récents | Dernier article | Détail |", "|---|---|---|---|---|"]
    for s in etats + ([gdelt] if gdelt else []):
        L.append(f"| {md(s.nom)} | {'✅' if s.ok else '❌'} | {s.recents} | {(s.dernier or '')[:16]} | {md(s.erreur)} |")
    L += ["", "**Écartées** : " + " ; ".join(f"{s['nom']} ({s['raison']})" for s in ecartees)]
    (dossier / "rapport.md").write_text("\n".join(L) + "\n", encoding="utf-8")
