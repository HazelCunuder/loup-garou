# Audit du projet de Lohan, Hazel et Baptiste

## Secrets

### 1. Ancienne clé secrète Django dans l'historique Git
Ajoutée le 3 nov. (`78d3f34`), retirée le 7 déc. (`7d6b737`). Plus utilisée → risque faible, mais elle reste lisible.
- `loup-garou/loupgarou/settings.py` : `SECRET_KEY = 'django-insecure-…'`
- Démo : `git show 78d3f34:loup-garou/loupgarou/settings.py | grep SECRET_KEY`

### 2. Mots de passe BDD par défaut (`postgres` / `loupgarou`)
Dangereux s'ils partent tels quels en production.
- `loup-garou/loupgarou/settings.py`, l. 129
- `docker-compose.yml` : `${POSTGRES_PASSWORD:-loupgarou}`
- `.env.example` : `POSTGRES_PASSWORD=loupgarou`


## 🔴 CRITIQUE 

### 3. Dépenses Mistral sans plafond global

**Constat :**

Chaque partie peut consommer jusqu’à 300 000 tokens. Cependant, le dépôt ne montre aucune limite globale permettant de contrôler les dépenses liées à l’IA.

**Fichiers concernés :**

- `loup-garou/game/views.py`, ligne 91 : `new_game_view` → aucune limite de création de parties.
- `loup-garou/loupgarou/settings.py` : `AI_MAX_TOKENS_PER_GAME` → plafond défini par partie, mais pas de plafond global.
- `loup-garou/game/ai/decisions.py` : `over_budget` → contrôle uniquement le budget de la partie en cours.

**Recommandations :**

- Limiter le nombre de parties créées par session.
- Réduire le plafond de tokens par partie.
- Ajouter un budget global quotidien pour bloquer les appels IA lorsqu’il est atteint.

---

## 🟠 MOYEN


### 4. DEBUG activé par défaut
Sans `.env` : mode DEBUG + tous les domaines acceptés → pages d'erreur détaillées et menu de triche (choix du rôle) en production.
- `loup-garou/loupgarou/settings.py`, l. 40 : `DEBUG = os.getenv('DEBUG', '1')`
- `loup-garou/loupgarou/settings.py`, l. 55 : `os.getenv('ALLOWED_HOSTS', '*')`
- Preuve : `SEC01ConfigurationFailOpen`


### 5. Purge des anciennes parties

**Constat :**

La purge s’exécute au démarrage de l’application et lors de la création d’une nouvelle partie. En revanche, elle n’est pas programmée à intervalles réguliers.

**Fichiers concernés :**

- `loup-garou/game/views.py`, lignes 90–99 : purge lors de la création d’une nouvelle partie.
- `docker/entrypoint.sh`, lignes 7–10 : purge au démarrage du conteneur.
- `loup-garou/game/management/commands/purge_games.py`, lignes 7–8 : commande prévue pour être lancée manuellement ou par une tâche planifiée.

**Recommandation :**

- Programmer l’exécution automatique de `purge_games` une fois par jour.

---

### 6. Tokens gaspillés

**Constat :**

À chaque appel à Mistral, le jeu renvoie les mêmes règles générales et les mêmes informations de personnalité.

**Fichiers concernés :**

- `loup-garou/game/services/mistral_client.py`, ligne 30 : `SYSTEM_PROMPT`.
- `loup-garou/game/ai/prompts.py`, ligne 37 : `RULES`.
- `loup-garou/game/ai/personas.py` : `prompt_block`.

**Conséquence :**

Cela augmente le nombre de tokens envoyés à chaque appel et donc le coût d’utilisation de l’IA.

**Recommandations :**

- Mesurer le nombre de tokens envoyés à chaque appel.
- Raccourcir les règles répétées sans supprimer les consignes de sécurité.
- Optimiser les prompts pour réduire les coûts.

---

## 🟡 FAIBLE


### 7. Double clic sur « Voter » → erreur 500
- `loup-garou/game/engine/actions.py`, l. 24 et 88-98 : pas de verrou sur la vérification « déjà voté »
- Preuve : `FUN03RaceOnVoteGives500`

---

## 8. Transparence de l’IA et AI Act

**Résultat de la revue :**

Aucun constat de non-conformité n’a été confirmé concernant les informations visibles par les joueurs.

**Élément vérifié :**

L’écran initial informe les joueurs avant le lancement de la partie avec le message :

> « Vous jouez contre des intelligences artificielles »

Il précise également que les autres habitants et leurs actions sont générés par l’IA.

---
