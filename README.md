# Veille du matin

Étapes 1 et 2 sur 4 : collecte, doublons, fiabilité, analyse par IA, fiches pays, « depuis hier »,
page web, e-mail et Telegram. Départs prévus à 3 h 41, 4 h 37 et 5 h 33 (Paris) : le premier qui réussit suffit.

## Installer sur GitHub

1. Crée un dépôt **public** vide nommé `veille-du-matin`, sans README (Actions et Pages y sont gratuits).
2. Dans le dossier décompressé :
   ```
   git init -b main
   git add .
   git commit -m "Étapes 1 et 2"
   git remote add origin https://github.com/TON_COMPTE/veille-du-matin.git
   git push -u origin main
   ```
3. Dans **Settings > Secrets and variables > Actions**, ajoute les secrets d'au moins un canal :

   | Canal | Secrets |
   |---|---|
   | Telegram | `TELEGRAM_BOT_TOKEN` (donné par @BotFather), `TELEGRAM_CHAT_ID` |
   | IA (obligatoire) | `GEMINI_API_KEY`, créée dans Google AI Studio, **sans activer la facturation** |
   | E-mail | `SMTP_HOST`, `SMTP_PORT` (465 ou 587), `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_TO` |

   Pour le `CHAT_ID` : ajoute d'abord le jeton, écris un message à ton bot, puis lance l'action
   `trouver-chat-id` : le bot te répond avec ton numéro.
   Pour l'e-mail, beaucoup de fournisseurs exigent un « mot de passe d'application ».
4. Page web : **Settings > Pages > Source : GitHub Actions**, puis, dans **Secrets and variables > Actions > Variables**,
   crée `URL_PAGE` avec `https://TON_COMPTE.github.io/veille-du-matin/`. Sans cette variable, la page n'est pas publiée.

## Tester, dans cet ordre

Onglet **Actions > Veille du matin > Run workflow**, puis choisis :

1. `tester-messages` : tu dois recevoir « ✅ Veille du matin : test ».
2. `tester-sources` : ouvre l'étape « Lancer » pour voir quelles sources répondent.
3. `calibrer` : affiche le seuil de regroupement conseillé. Reporte-le dans `config/reglages.yaml` (`seuil`).
4. `collecter` : le rapport s'affiche en bas de la page de l'exécution. Vérifie les regroupements.
5. `essai` : veille complète affichée dans le journal, sans envoi ni enregistrement.
   `tri` : essai rapide qui liste les sujets majeurs retenus, sans fiches ni envoi.
6. `pays` : crée les 12 fiches pays.
7. `veille` : analyse, page et envoi. Le lien du message peut montrer l'édition précédente pendant une ou deux minutes.

Pour vérifier le message d'échec : mets `articles_min: 99999` dans `config/reglages.yaml`,
lance `collecter`, puis remets `40`.

## Lancer sur ton ordinateur (Python 3.13)

```
python -m venv .venv
.venv\Scripts\activate          # Windows
source .venv/bin/activate       # Mac et Linux
pip install -r requirements.txt
python -m pytest -q
python -m veille tester-sources
python -m veille calibrer
python -m veille collecter      # résultat dans sortie/rapport.md
python -m veille veille         # demande les variables GEMINI_API_KEY, TELEGRAM_..., SMTP_...
```

## Organisation

```
config/sources.yaml       sources, étiquettes, sources écartées et raisons
config/reglages.yaml      seuils, quotas, requêtes GDELT
config/pays.yaml          pays suivis, pages et indicateurs utilisés
config/paires_test.yaml   exemples (inventés) pour régler le regroupement
veille/collecte.py        lecture des flux, origine réelle des dépêches
veille/regroupement.py    embeddings multilingues, événements
veille/fiabilite.py       confirmé, probable, rumeur
veille/rapport.py         rapport technique de la collecte
veille/ia.py              appels à Gemini, quotas, modèle suivant
veille/analyse.py         tri, fusion, fiches, relecture
veille/suivi.py           nouveau, évolution, terminé
veille/pays.py            fiches pays sourcées
veille/page.py, gabarits/ page web, e-mail, Telegram
donnees/                  une édition par jour (nos résumés et les liens)
pays/                     fiches pays produites
veille/notif.py           Telegram et e-mail
etat/etat.json            pannes des sources, dernier succès
tests/                    tests sans Internet
.github/workflows/        lancement automatique et tests
```

veille/alertes.py décide des alertes en journée ; son automatisation est `.github/workflows/alertes.yml`.

À venir :
`veille/previsions.py`, `archives/` (étape 3) ; `veille/signaux/` (étape 4).

## Règles de fiabilité

- **Confirmé** : deux origines indépendantes, dont une au moins hors média d'État ; ou l'annonce officielle de l'organisme lui-même.
- **Probable** : une seule origine, ou seulement des médias d'État.
- **Rumeur** : réseaux sociaux seulement (ajoutés plus tard).
- **À vérifier** : vu par GDELT mais par aucune source étiquetée. GDELT ne confirme jamais rien.
- **Démenti** : une source indépendante, hors média d'État, réfute l'information. « X dément » est la version d'un camp, pas une preuve.
- Une dépêche reprise par plusieurs médias compte pour une source, si l'agence est citée dans le flux ou si les textes se ressemblent beaucoup.

## Garde-fous de l'IA

- L'IA ne crée aucun lien et ne peut pas relever un niveau de fiabilité ; seul le code le calcule.
- Une version attribuée à un camp sans article réel est supprimée. Une réaction sans appui aussi.
- Une seconde demande relit chaque résumé ; le code signale aussi tout chiffre absent des extraits.
- Un fait de fiche pays n'est gardé que si l'extrait cité existe mot pour mot dans la page Wikipédia.
- L'analyse repose sur les titres et extraits des flux, pas sur les articles complets.

## Alertes en journée

Contrôle toutes les heures de 7 h à 22 h. Une alerte part seulement si l'événement est nouveau ou s'aggrave nettement, s'il est
confirmé par deux sources indépendantes et s'il passe une relecture. Trois par jour au plus ; la barre monte à chaque envoi.
Réglages : section `alertes` de `config/reglages.yaml`. Pour tester : Actions > Alertes > Run workflow > `essai` (rien n'est envoyé).
Pour les couper : Actions > Alertes > « … » > Disable workflow.
