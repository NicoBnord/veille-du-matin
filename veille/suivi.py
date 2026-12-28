"""« Depuis hier » : rapproche les événements du jour de ceux des jours précédents."""
from datetime import date


def comparer(fiches: list[dict], memoire: list[dict], jour: str, jours_max: int, vectoriser) -> tuple[list, list]:
    """Complète chaque fiche (suivi, statut, depuis) ; renvoie (nouvelle mémoire, sujets sans nouvelles)."""
    recents = [m for m in memoire if m["vu"] != jour and
               (date.fromisoformat(jour) - date.fromisoformat(m["vu"])).days <= jours_max]
    deja = [m for m in memoire if m["vu"] == jour]            # relance le même jour
    repris = {m["suivi"] for m in deja if m["depuis"] == jour}
    recents += [{**m} for m in deja if m["suivi"] not in repris]
    liens = {}
    if fiches and recents:
        v, seuil, _ = vectoriser([f["titre_source"] for f in fiches] + [m["titre_source"] for m in recents])
        sim = v[:len(fiches)] @ v[len(fiches):].T
        couples = sorted(((float(sim[i, j]), i, j) for i in range(len(fiches)) for j in range(len(recents))
                          if sim[i, j] >= seuil), reverse=True)
        pris = set()
        for _, i, j in couples:
            if i not in liens and j not in pris:
                liens[i] = recents[j]
                pris.add(j)
    nouvelle = []
    for i, f in enumerate(fiches):
        m = liens.get(i)
        f["suivi"], f["depuis"] = (m["suivi"], m["depuis"]) if m else (f["id"], jour)
        fini = bool(f["analyse"] and f["analyse"]["termine"])
        f["statut"] = "terminé" if fini else ("évolution" if m else "nouveau")
        nouvelle.append({"suivi": f["suivi"], "depuis": f["depuis"], "vu": jour, "fini": fini,
                         "titre": f["titre"], "titre_source": f["titre_source"]})
    vus = {n["suivi"] for n in nouvelle}
    absents = [m for m in recents if m["suivi"] not in vus]
    hier = max((m["vu"] for m in absents if m["vu"] != jour), default=None)
    silencieux = [m["titre"] for m in absents if m["vu"] == hier and not m.get("fini")]
    return nouvelle + absents, silencieux
