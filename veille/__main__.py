"""Commandes : veille | alertes | tri | collecter | pays | page | tester-sources | calibrer"""
import argparse
import json
import os
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from . import alertes, analyse, collecte, fiabilite, notif, page, pays, rapport, regroupement, suivi
from .ia import IA, IAErreur, IAIndisponible

RACINE = Path(__file__).resolve().parent.parent
PARIS = ZoneInfo("Europe/Paris")


class VeilleEnEchec(Exception):
    pass


def charger(nom: str, racine: Path):
    return yaml.safe_load((racine / "config" / nom).read_text(encoding="utf-8"))


def maj_pannes(etat: dict, etats, jours_alerte: int, jour: str) -> list[str]:
    """Compte les jours de panne et renvoie les sources à signaler aujourd'hui."""
    pannes, a_signaler = etat.setdefault("pannes", {}), []
    for s in etats:
        if s.ok:
            pannes.pop(s.id, None)
            continue
        p = pannes.setdefault(s.id, {"jours": 0, "dernier_jour": ""})
        if p["dernier_jour"] != jour:
            p.update(jours=p["jours"] + 1, dernier_jour=jour)
            if p["jours"] == jours_alerte:
                a_signaler.append(s.nom)
    return a_signaler


def cmd_tester(racine: Path) -> int:
    reglages, sources = charger("reglages.yaml", racine), charger("sources.yaml", racine)["sources"]
    reglages["gdelt"] = {**reglages["gdelt"], "requetes": reglages["gdelt"]["requetes"][:1]}
    _, etats, gdelt = collecte.collecter(sources, reglages, datetime.now(timezone.utc))
    for s in etats + ([gdelt] if gdelt else []):
        print(f"{'OK   ' if s.ok else 'PANNE'} {s.nom:26} {s.recents:4} récents / {s.total:4}  {s.erreur}")
    print(f"\n{sum(s.ok for s in etats)}/{len(etats)} sources en marche")
    return 0


def cmd_calibrer(racine: Path) -> int:
    cfg, paires = charger("reglages.yaml", racine)["regroupement"], charger("paires_test.yaml", racine)["paires"]
    v, actuel, avis = regroupement.vectoriser([p[k] for p in paires for k in ("a", "b")], cfg)
    if avis:
        print(avis)
        return 1
    scores = [(float(v[2 * i] @ v[2 * i + 1]), p) for i, p in enumerate(paires)]
    for s, p in sorted(scores, key=lambda x: -x[0]):
        print(f"{s:.2f} {'même     ' if p['meme'] else 'différent'} {p['a']}  |  {p['b']}")
    essais = [(sum((s >= t / 100) == p["meme"] for s, p in scores), t / 100) for t in range(30, 95)]
    mieux = max(n for n, _ in essais)
    bons = [t for n, t in essais if n == mieux]
    juste = sum((s >= actuel) == p["meme"] for s, p in scores)
    print(f"\nSeuil actuel {actuel} : {juste}/{len(paires)} justes")
    print(f"Seuil conseillé {bons[len(bons) // 2]:.2f} : {mieux}/{len(paires)} justes (config/reglages.yaml)")
    return 0


def lire_etat(racine: Path) -> dict:
    f = racine / "etat" / "etat.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def ecrire_etat(racine: Path, etat: dict) -> None:
    (racine / "etat").mkdir(exist_ok=True)
    (racine / "etat" / "etat.json").write_text(json.dumps(etat, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def faire_collecte(racine: Path, reglages: dict, etat: dict, maintenant: datetime, jour: str):
    sources, sortie = charger("sources.yaml", racine)["sources"], racine / "sortie"
    articles, etats, gdelt = collecte.collecter(sources, reglages, maintenant)
    evenements, doutes, avis = regroupement.regrouper(articles, reglages["regroupement"])
    evenements = fiabilite.trier([fiabilite.classer(e) for e in evenements])

    lim = reglages["echec"]
    avis = [avis] if avis else []
    f_alertes = racine / "etat" / "alertes.json"
    if f_alertes.exists():
        hier = (datetime.fromisoformat(jour) - timedelta(days=1)).date().isoformat()
        if json.loads(f_alertes.read_text(encoding="utf-8")).get("dernier_controle", "") < hier:
            avis.append("Les alertes en journée n'ont pas fonctionné hier.")
    en_panne = maj_pannes(etat, etats + ([gdelt] if gdelt else []), lim["jours_panne_avant_alerte"], jour)
    if en_panne:
        avis.append("Sources muettes depuis plusieurs jours : " + ", ".join(en_panne) + ".")
    ecartees = [s for s in sources if s.get("statut") == "ecarte"]
    rapport.ecrire(sortie, jour, evenements, etats, gdelt, ecartees, doutes, avis)

    n_ok, n_art = sum(s.ok for s in etats), sum(a.type != "inconnu" for a in articles)
    ecrire_etat(racine, etat)
    print(f"{n_art} articles, {len(evenements)} événements, {n_ok}/{len(etats)} sources. Rapport : {sortie / 'rapport.md'}")
    if n_ok < lim["part_min_sources_ok"] * len(etats) or n_art < lim["articles_min"]:
        raise VeilleEnEchec(f"{n_ok}/{len(etats)} sources en marche, {n_art} articles.\nEn panne : "
                            + "; ".join(f"{s.nom} ({s.erreur})" for s in etats if not s.ok))
    return evenements, etats, avis


def cmd_page(racine: Path) -> int:
    editions = [json.loads(f.read_text(encoding="utf-8"))
                for f in sorted((racine / "donnees").glob("*.json"), reverse=True)]
    page.generer(racine / "site", editions, pays.lire(racine / "pays"))
    print(f"Page créée : {racine / 'site'} ({len(editions)} éditions)")
    return 0


def cmd_renvoyer(racine: Path) -> int:
    """Renvoie sur Telegram le fichier de la dernière édition, sans nouvelle analyse."""
    dernier = max((racine / "donnees").glob("*.json"))
    r = notif.telegram_fichier(*page.fichier(json.loads(dernier.read_text(encoding="utf-8"))))
    print("Fichier Telegram :", r)
    return 0 if r == "envoyé" else 1


def cmd_pays(racine: Path, maximum: int, ia: IA | None = None) -> int:
    reglages = charger("reglages.yaml", racine)
    ia = ia or IA(os.getenv("GEMINI_API_KEY", ""), reglages["ia"])
    jour = datetime.now(PARIS).date().isoformat()
    erreurs = pays.mettre_a_jour(ia, charger("pays.yaml", racine), reglages, racine / "pays", jour, maximum)
    print("\n".join(erreurs) or "Fiches pays à jour.")
    return 0


def cmd_alertes(racine: Path, essai: bool = False, maintenant: datetime | None = None) -> int:
    maintenant = maintenant or datetime.now(timezone.utc)
    paris, reglages = maintenant.astimezone(PARIS), charger("reglages.yaml", racine)
    cfg, f = reglages["alertes"], racine / "etat" / "alertes.json"
    etat = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"envoyees": []}
    debut = (maintenant - timedelta(days=cfg["jours_memoire"])).isoformat()
    envoyees = [a for a in etat["envoyees"] if a["quand"] >= debut]
    jour = paris.date().isoformat()
    du_jour = [a for a in envoyees if datetime.fromisoformat(a["quand"]).astimezone(PARIS).date().isoformat() == jour]
    if (non := alertes.permis(paris, du_jour, cfg)) and not essai:
        print(f"Pas de contrôle : {non}.")
        return 0

    reglages["collecte"]["fenetre_heures"], reglages["gdelt"]["actif"] = cfg["fenetre_heures"], False
    articles, etats, _ = collecte.collecter(charger("sources.yaml", racine)["sources"], reglages, maintenant)
    evenements, _, _ = regroupement.regrouper(articles, reglages["regroupement"])
    cands = alertes.candidats([fiabilite.classer(e) for e in evenements], maintenant, cfg)
    print(f"{len(articles)} articles récents, {sum(s.ok for s in etats)}/{len(etats)} sources, {len(cands)} événements à examiner")
    editions = sorted((racine / "donnees").glob("*.json"))
    edition = json.loads(editions[-1].read_text(encoding="utf-8")) if editions else None
    ia = IA(os.getenv("GEMINI_API_KEY", ""), {**reglages["ia"], **cfg["ia"]})
    try:
        a = alertes.choisir(ia, cands, alertes.deja_connu(edition, envoyees), envoyees, du_jour, maintenant, cfg)
    except (IAErreur, IAIndisponible) as e:
        print(f"Contrôle impossible, prochain essai dans une heure : {e}")
        return 0
    if a:
        texte = alertes.message(a, len(du_jour) + 1, cfg["max_par_jour"])
        if essai:
            print("ALERTE (non envoyée) :\n" + texte)
            return 0
        r = notif.telegram(texte, True)
        print("Alerte :", a["titre"], "| Telegram :", r)
        if r != "envoyé":
            return 1
        envoyees.append(a)
    else:
        print("Rien qui mérite une alerte.")
    nouveau = {"dernier_controle": jour, "envoyees": envoyees}
    if not essai and (a or etat.get("dernier_controle") != jour):
        f.parent.mkdir(exist_ok=True)
        f.write_text(json.dumps(nouveau, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


def cmd_tri(racine: Path) -> int:
    """Essai rapide : collecte, tri et fusion, sans fiches ni envoi."""
    maintenant, reglages, erreurs = datetime.now(timezone.utc), charger("reglages.yaml", racine), []
    evenements, _, _ = faire_collecte(racine, reglages, lire_etat(racine), maintenant,
                                      maintenant.astimezone(PARIS).date().isoformat())
    ia = IA(os.getenv("GEMINI_API_KEY", ""), reglages["ia"])
    for e, t in analyse.choisir_majeurs(ia, evenements, reglages["analyse"], erreurs):
        print(f"MAJEUR {t['importance']} | {len(e.origines)} src | {len(e.articles)} art | {e.titre[:120]}")
    print("\n".join(erreurs))
    return 0


def cmd_veille(racine: Path, si_pas_fait: bool, essai: bool = False) -> int:
    maintenant = datetime.now(timezone.utc)
    jour = maintenant.astimezone(PARIS).date().isoformat()
    etat = lire_etat(racine)
    if si_pas_fait and etat.get("dernier_envoi") == jour:
        print("Veille déjà envoyée aujourd'hui, rien à faire.")
        return 0
    reglages = charger("reglages.yaml", racine)
    evenements, etats, avis = faire_collecte(racine, reglages, etat, maintenant, jour)

    ia, erreurs, cfg = IA(os.getenv("GEMINI_API_KEY", ""), reglages["ia"]), [], reglages["analyse"]
    majeurs = analyse.choisir_majeurs(ia, evenements, cfg, erreurs)
    if not majeurs and any("IA indisponible" in x for x in erreurs):
        # Sans IA : les événements les plus couverts, sans analyse, plutôt que rien
        avis.append("L'IA est indisponible : voici les 25 événements les plus couverts, sans tri ni analyse.")
        fiches = analyse.rediger(ia, [(e, {"importance": 0, "theme": "autre", "pays": [], "morts": 0})
                                      for e in analyse.candidats(evenements, 25)], {}, cfg, [])
    else:
        fiches = analyse.rediger(ia, majeurs, pays.pour_ia(pays.lire(racine / "pays")), cfg, erreurs)
    if erreurs:
        print("Détail des erreurs de l'IA :", *erreurs, sep="\n  ")
    sans = sum(f["analyse"] is None for f in fiches)
    if sans and len(fiches) > sans:
        avis.append(f"{sans} sujet{'s' if sans > 1 else ''} sans analyse : l'IA était surchargée.")
    memoire, silencieux = suivi.comparer(fiches, etat.get("evenements", []), jour, reglages["suivi"]["jours"],
                                         lambda t: regroupement.vectoriser(t, reglages["regroupement"]),
                                         lambda f, a: analyse.rapprocher(ia, f, a))
    if essai:                                  # rien n'est envoyé ni enregistré
        for f in fiches:
            print(f"FICHE {f['importance']} | {f['theme']} | {f['statut']} depuis {f['depuis']} | {f['niveau']} ({f['raison']})"
                  f" | {f['titre']} | {f['phrase']}")
        for f in [f for f in fiches if f["analyse"]][:6]:
            print(f"DETAIL {f['titre']} | SOURCE {f['sources'][0]['titre']} | RESUME {f['analyse']['resume']}"
                  f" | POURQUOI {f['analyse']['pourquoi']} | CLES {' // '.join(f['analyse']['faits_cles'])}"
                  f" | REACTIONS {' // '.join(x['pays'] + ' : ' + x['reaction'] + ' <- ' + x['appui'] for x in f['analyse']['reactions'])}")
        print("SANS NOUVELLES :", " ; ".join(silencieux), "\nAVIS :", " ".join(avis))
        return 0
    etat["evenements"] = memoire
    edition = {"date": jour, "avis": avis, "fiches": fiches, "silencieux": silencieux,
               "sources_ok": sum(s.ok for s in etats), "sources_total": len(etats)}
    (racine / "donnees").mkdir(exist_ok=True)
    (racine / "donnees" / f"{jour}.json").write_text(json.dumps(edition, ensure_ascii=False, indent=1), encoding="utf-8")
    cmd_page(racine)

    url = os.getenv("URL_PAGE", "")
    sujet, texte, corps = page.courriel(edition, url)
    resultats = [notif.email(sujet, texte, corps)]
    for i, m in enumerate(page.messages_telegram(edition, url)):
        if i:
            time.sleep(1.5)
        resultats.append(notif.telegram(m, True))
    resultats.append(notif.telegram_fichier(*page.fichier(edition)))
    print("\n".join(avis))
    print(f"{len(fiches)} fiches, {ia.appels} appels à l'IA. E-mail : {resultats[0]} | Telegram : {', '.join(resultats[1:])}")
    if "envoyé" in resultats:
        etat["dernier_envoi"] = jour
    ecrire_etat(racine, etat)
    if "envoyé" not in resultats or any(r.startswith("ERREUR") for r in resultats):
        raise VeilleEnEchec(f"La veille est prête mais l'envoi a échoué. E-mail : {resultats[0]}. "
                            f"Telegram : {', '.join(resultats[1:])}.")
    # Après l'envoi, pour ne pas le retarder
    cmd_pays(racine, reglages["pays"]["max_par_jour"], ia)
    return 0


def main(argv=None, racine: Path = RACINE) -> int:
    p = argparse.ArgumentParser(prog="python -m veille", description=__doc__)
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("tester-sources")
    s.add_parser("calibrer")
    s.add_parser("collecter")
    s.add_parser("page")
    s.add_parser("pays")
    s.add_parser("tri")
    s.add_parser("renvoyer-fichier")
    s.add_parser("essai")
    al = s.add_parser("alertes")
    al.add_argument("--essai", action="store_true", help="afficher la décision sans rien envoyer")
    c = s.add_parser("veille")
    c.add_argument("--si-pas-fait", action="store_true", help="ne rien faire si la veille du jour est déjà partie")
    a = p.parse_args(argv)
    (racine / "sortie").mkdir(exist_ok=True)
    (racine / "sortie" / "echec.txt").unlink(missing_ok=True)
    try:
        if a.cmd == "tester-sources":
            return cmd_tester(racine)
        if a.cmd == "calibrer":
            return cmd_calibrer(racine)
        if a.cmd == "page":
            return cmd_page(racine)
        if a.cmd == "pays":
            return cmd_pays(racine, 99)
        if a.cmd == "renvoyer-fichier":
            return cmd_renvoyer(racine)
        if a.cmd == "alertes":
            return cmd_alertes(racine, a.essai)
        if a.cmd == "tri":
            return cmd_tri(racine)
        if a.cmd == "essai":
            return cmd_veille(racine, False, True)
        if a.cmd == "veille":
            return cmd_veille(racine, a.si_pas_fait)
        maintenant = datetime.now(timezone.utc)
        faire_collecte(racine, charger("reglages.yaml", racine), lire_etat(racine), maintenant,
                       maintenant.astimezone(PARIS).date().isoformat())
        return 0
    except Exception as e:
        texte = str(e) if isinstance(e, VeilleEnEchec) else f"Erreur du programme : {type(e).__name__} : {e}"
        (racine / "sortie" / "echec.txt").write_text(texte, encoding="utf-8")
        print(texte, file=sys.stderr) if isinstance(e, VeilleEnEchec) else traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
