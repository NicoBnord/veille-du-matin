"""« Depuis hier » : rapproche les événements du jour de ceux des jours précédents."""
from datetime import date


def _par_titres(fiches, recents, vectoriser) -> dict[int, list[int]]:
    if not fiches or not recents:
        return {}
    v, seuil, _ = vectoriser([f["titre"] for f in fiches] + [m["titre"] for m in recents])
    sim = v[:len(fiches)] @ v[len(fiches):].T
    couples = sorted(((float(sim[i, j]), i, j) for i in range(len(fiches)) for j in range(len(recents))
                      if sim[i, j] >= seuil), reverse=True)
    liens, pris = {}, set()
    for _, i, j in couples:
        if i not in liens and j not in pris:
            liens[i] = [j]
            pris.add(j)
    return liens


def comparer(fiches: list[dict], memoire: list[dict], jour: str, jours_max: int, vectoriser,
             rapprocher=None) -> tuple[list, list]:
    """rapprocher : l'IA relie les sujets ; en cas d'échec, on compare la ressemblance des titres.
    Complète chaque fiche (suivi, statut, depuis) ; renvoie (nouvelle mémoire, sujets sans nouvelles)."""
    recents = [m for m in memoire if m["vu"] != jour and
               (date.fromisoformat(jour) - date.fromisoformat(m["vu"])).days <= jours_max]
    deja = [m for m in memoire if m["vu"] == jour]            # relance le même jour
    repris = {m["suivi"] for m in deja if m["depuis"] == jour}
    recents += [{**m} for m in deja if m["suivi"] not in repris]
    liens = None
    if fiches and recents and rapprocher:
        try:
            liens = rapprocher(fiches, recents)
        except Exception as e:
            print(f"Suivi par l'IA impossible ({type(e).__name__}), comparaison des titres")
    liens = liens or {}
    # Complément par la ressemblance des titres français, pour ce que l'IA n'a pas relié
    pris = {j for l in liens.values() for j in l}
    for i, l in _par_titres(fiches, recents, vectoriser).items():
        if i not in liens and not pris & set(l):
            liens[i] = l
    nouvelle = []
    for i, f in enumerate(fiches):
        lies = [recents[j] for j in liens.get(i, [])]
        m = min(lies, key=lambda x: x["depuis"]) if lies else None
        f["suivi"], f["depuis"] = (m["suivi"], m["depuis"]) if m else (f["id"], jour)
        fini = bool(f["analyse"] and f["analyse"]["termine"])
        f["statut"] = ("terminé" if fini else "évolution") if m else "nouveau"   # on ne « termine » que ce qu'on suivait
        nouvelle.append({"suivi": f["suivi"], "depuis": f["depuis"], "vu": jour, "fini": fini,
                         "titre": f["titre"], "titre_source": f["titre_source"],
                         "importance": f.get("importance", 0)})
    vus = {n["suivi"] for n in nouvelle} | {recents[j]["suivi"] for l in liens.values() for j in l}
    absents = [m for m in recents if m["suivi"] not in vus]
    hier = max((m["vu"] for m in absents if m["vu"] != jour), default=None)
    # Seulement les affaires suivies plusieurs jours ou très importantes : un fait isolé n'a pas de suite à donner
    silencieux = [m["titre"] for m in sorted(absents, key=lambda m: -m.get("importance", 0))
                  if m["vu"] == hier and not m.get("fini") and (m["depuis"] < m["vu"] or m.get("importance", 0) >= 70)][:6]
    return nouvelle + absents, silencieux
