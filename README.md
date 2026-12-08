# 🐺 Le Loup-Garou de Thiercelieux

Jeu du Loup-Garou en solo dans le navigateur : **un joueur humain** affronte
**six agents IA** (Mistral), chacun avec sa propre personnalité, dans un village
de 7 habitants. Le tout dans un style médiéval classique (parchemin, bois, or et
cire à sceller), avec les places du village disposées en cercle autour de
l'emblème de **Thiercelieux**.

> La partie est **jouable de bout en bout** : distribution des rôles, nuits,
> débats, votes et conditions de victoire sont gérés par un moteur côté serveur.
> Le front interroge l'API toutes les 1,5 s pour afficher l'état en direct.

## 📁 Structure du projet

```
loup-garou/
├── .env.example            # Modèle du fichier .env (clé Mistral, base, déploiement)
├── requirements.txt        # Dépendances Python
├── requirements-dev.txt    # + outils de développement (Playwright)
├── Dockerfile              # Image de production (gunicorn + WhiteNoise)
├── docker-compose.yml      # Jeu + PostgreSQL en local
├── docker/entrypoint.sh    # Démarrage : migrations, purge RGPD, gunicorn
├── Docs/                   # Cadrage du projet (PDF)
├── loup-garou/             # Projet Django
│   ├── loupgarou/          # Configuration (settings, urls)
│   ├── game/               # App principale
│   │   ├── models.py       #   Game, Player, Message
│   │   ├── engine/         #   Moteur de jeu (règles, tours, state machine, Fog of War)
│   │   ├── ai/             #   Couche IA (personnalités, mémoire, décisions, orchestrateur)
│   │   ├── services/       #   Client Mistral + boucle de jeu (tick)
│   │   ├── presenters.py   #   Données d'affichage du plateau
│   │   ├── views.py        #   Pages + API JSON
│   │   └── tests/          #   Tests unitaires, d'API et navigateur (e2e/)
│   ├── night_time/         # Actions de nuit (NightAction)
│   ├── voting/             # Votes de jour (Vote)
│   ├── AI_log/             # Journal des appels LLM (AICallLog)
│   ├── templates/          # base.html + game/start.html, village.html, privacy.html
│   ├── static/game/        # live.js (polling / actions) + live.css
│   ├── static/vendor/      # Polices et Tailwind servis en local (RGPD)
│   └── manage.py
└── README.md
```

## ⚙️ Prérequis

- **Python 3.12+** (requis par Django 6.1)
- **PostgreSQL** (16 conseillé) — ou seulement **Docker**, qui fournit tout
- Une **clé API Mistral** — facultative, voir le mode hors ligne
- Un navigateur moderne (polices et Tailwind sont servis par le site : aucun appel à Google ni à un CDN)

Dépendances (`requirements.txt`) : `Django 6.1`, `mistralai`, `httpx`, `python-dotenv`,
`psycopg2-binary`, `dj_database_url`, `gunicorn`, `whitenoise`.

> 🔑 **Modèle Mistral** : `ministral-3b-2512` (valeur par défaut) n'est pas
> disponible avec toutes les offres (erreur 403 « not available in your
> subscription tier »). `ministral-8b-latest` fonctionne avec l'offre gratuite,
> mais ses limites de débit (erreurs 429) font vite basculer les IA en repli.

## 🐳 Lancer avec Docker (le plus simple)

```bash
cp .env.example .env
# Dans .env : MISTRAL_API_KEY, MISTRAL_MODEL, une SECRET_KEY et un POSTGRES_PASSWORD
#   python -c "import secrets; print(secrets.token_urlsafe(50))"
docker compose up --build
```

> 🔒 Aucun mot de passe de base n'est fourni par défaut : `POSTGRES_PASSWORD`
> est obligatoire. Si votre volume `pgdata` a été créé avec l'ancien mot de
> passe par défaut (`loupgarou`), mettez `POSTGRES_PASSWORD=loupgarou` dans
> `.env` le temps de changer le mot de passe, ou repartez d'une base vide avec
> `docker compose down -v`.

Puis ouvrir **http://localhost:8000/**. Le conteneur `web` crée la base si
besoin, applique les migrations, purge les parties expirées (RGPD), puis lance
gunicorn. Les données PostgreSQL sont conservées dans le volume `pgdata`
(`docker compose down -v` pour tout effacer). Journaux, dont le bilan de tokens
de chaque partie : `docker compose logs -f web`.

L'image tourne avec `DEBUG=0` : le menu « Rôle (mode DEBUG) » n'y apparaît pas.

> ℹ️ Il faut **Docker Compose v2.24+** (`docker compose version`). Avec Docker,
> les variables `DB_*` du `.env` sont ignorées : `docker-compose.yml` fournit
> `DATABASE_URL` vers le service `db`. Sans clé Mistral, ajouter
> `AI_BACKEND=fake` dans `.env` (voir le mode hors ligne).

### Commandes Docker utiles

| Commande | Description |
|---|---|
| `docker compose up --build -d` | Construit l'image et lance le jeu en arrière-plan |
| `docker compose ps` | État des conteneurs `web` et `db` |
| `docker compose logs -f web` | Journaux du jeu (gunicorn, IA, bilan de tokens) |
| `docker compose exec web python manage.py createsuperuser` | Crée un compte admin (`/admin/`) |
| `docker compose exec web python manage.py <commande>` | Toute commande `manage.py` dans le conteneur |
| `docker compose down` | Arrête les conteneurs (les données sont conservées) |
| `docker compose down -v` | Arrête et **efface la base** (volume `pgdata`) |

Après un `git pull` ou une modification du code, relancer
`docker compose up --build` : l'image est reconstruite et les nouvelles
migrations sont appliquées au démarrage.

**En production** (serveur persistant, région UE) : même image, avec
`ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS=https://votre-domaine`, `SECURE_COOKIES=1`
et `BEHIND_HTTPS_PROXY=1` derrière un proxy HTTPS (Render, Railway, Fly.io…),
plus `PRIVACY_CONTACT` et `PRIVACY_HOSTING` pour la page Confidentialité.
Gardez **un seul worker** gunicorn (réglage de l'image) : l'orchestrateur des
IA coordonne ses tâches en mémoire. Les hébergeurs *serverless* (Vercel…)
coupent les threads des IA : ils ne conviennent pas.

## 🚀 Installation (première fois)

Depuis la racine du dépôt :

```bash
# 1. Créer et activer l'environnement virtuel
python3 -m venv .venv
source .venv/bin/activate

# 2. Installer les dépendances
pip install -r requirements.txt

# 3. Configurer la clé Mistral et la base
cp .env.example .env
# puis éditer .env : MISTRAL_API_KEY, et DB_USER / DB_PASSWORD / DB_HOST /
# DB_PORT / DB_NAME (ou DATABASE_URL) pour votre PostgreSQL.
# Gardez DEBUG=1 en local : sans lui, le site démarre en mode production
# (SECRET_KEY obligatoire, hôtes limités à localhost).

# 4. Créer la base de données (créée automatiquement si elle n'existe pas)
cd loup-garou
python manage.py migrate
```

`migrate` crée la base PostgreSQL si elle manque (il faut le droit `CREATEDB`),
puis applique les migrations. Pour un essai rapide sans PostgreSQL :
`DATABASE_URL=sqlite:///db.sqlite3 python manage.py migrate`.

Le fichier `.env` (à la racine du dépôt, ignoré par git) est chargé
automatiquement au démarrage par `settings.py`. Les variables déjà définies
dans l'environnement restent prioritaires. Toutes sont décrites dans
`.env.example` ; les principales :

| Variable | Description |
|---|---|
| `MISTRAL_API_KEY` | Clé API Mistral (obligatoire pour des IA « vivantes ») |
| `MISTRAL_MODEL` | Modèle utilisé (défaut : `ministral-3b-2512`, voir l'encadré plus haut) |
| `DATABASE_URL` | Base complète (`postgresql://…`) ; sinon `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`, `DB_NAME` (pas de mot de passe par défaut ; `DB_PASSWORD` obligatoire avec `DEBUG=0`) |
| `SECRET_KEY`, `DEBUG` | Clé secrète (obligatoire hors mode debug, clés `django-insecure-…` refusées avec `DEBUG=0`) et mode debug : **désactivé par défaut**, seul `DEBUG=1` l'active |
| `ALLOWED_HOSTS` | Hôtes acceptés (défaut : `localhost,127.0.0.1`) ; en ligne, le domaine du site |
| `CSRF_TRUSTED_ORIGINS`, `SECURE_COOKIES`, `BEHIND_HTTPS_PROXY` | Mise en ligne derrière HTTPS |
| `AI_MAX_TOKENS_PER_GAME` | Plafond de tokens Mistral par partie (défaut 300 000, `0` = sans limite) |
| `GAME_RETENTION_DAYS` | Conservation des parties en jours (défaut 30, RGPD) |
| `PRIVACY_CONTROLLER`, `PRIVACY_CONTACT`, `PRIVACY_HOSTING` | Mentions de la page Confidentialité |

> ⚠️ **Clé compromise** : l'ancienne `SECRET_KEY` (`django-insecure-wg61x…`) est
> restée dans l'historique git (commits `78d3f34` → `7d6b737`). Elle est
> publique : ne la réutilisez jamais. Avec `DEBUG=0`, toute clé
> `django-insecure-…` est refusée au démarrage.

### Après un `git pull`

Les dépendances ou les modèles ont pu changer : avant de relancer le serveur,

```bash
source .venv/bin/activate
pip install -r requirements.txt     # depuis la racine du dépôt
cd loup-garou
python manage.py migrate
```

## ▶️ Lancer une partie

```bash
# 1. Activer l'environnement virtuel (à refaire à chaque session)
source .venv/bin/activate

# 2. Entrer dans le projet Django
cd loup-garou

# 3. (Optionnel) Créer un superutilisateur pour l'admin
python manage.py createsuperuser

# 4. Démarrer le serveur de développement
python manage.py runserver --noreload
```

`--noreload` évite que le rechargement automatique ne coupe les threads des IA
en pleine partie.

Puis ouvrir **http://127.0.0.1:8000/** : saisir son nom sur l'écran de départ
et cliquer sur **« Entrer dans le village »**. Le rôle est tiré au hasard.
Une partie est liée à la session du navigateur (pas de compte nécessaire) ;
le bouton **« ↻ Nouvelle partie »** (avec avertissement si une partie est en
cours) ramène à l'écran de départ. La page **Confidentialité** (`/confidentialite`)
permet d'effacer ses données.

> 💡 En mode `DEBUG`, l'écran de départ propose un menu **« Rôle (mode DEBUG) »**
> pour forcer son rôle (loup, voyante, sorcière, villageois) et tester chaque
> interface nocturne.

### Mode hors ligne / sans IA

| Variable | Effet |
|---|---|
| `AI_BACKEND=fake` | N'appelle pas Mistral : les IA jouent avec leur repli procédural (phrases de secours de leur personnalité). Pratique sans clé API. |
| `AI_ORCHESTRATOR=0` | Désactive complètement les IA (elles n'agissent plus ; les phases avancent au timer). |

```bash
AI_BACKEND=fake python manage.py runserver
```

## 🛠️ Commandes utiles

| Commande | Description |
|---|---|
| `python manage.py runserver --noreload` | Lance le serveur de développement |
| `python manage.py migrate` | Crée la base si besoin et applique les migrations |
| `python manage.py makemigrations` | Génère les migrations après modification des modèles |
| `python manage.py createsuperuser` | Crée un compte admin (`/admin/`) |
| `python manage.py check` | Vérifie la configuration du projet |
| `python manage.py test` | Lance les tests (sans réseau, l'orchestrateur IA est désactivé par défaut) |
| `python manage.py test --exclude-tag e2e` | Les tests sans ceux du navigateur |
| `python manage.py try_agents` | Fait parler les 6 IA et teste 3 injections avec la vraie clé (partie jetable) |
| `python manage.py purge_games [--days N] [--dry-run]` | Efface les parties expirées (aussi fait à chaque nouvelle partie) |

L'admin Django (`/admin/`) permet d'inspecter les parties, joueurs, messages,
actions de nuit, votes et journaux d'appels IA (colonnes « Tokens IA » et
« Replis IA » dans la liste des parties).

### Tests navigateur (Playwright)

`game/tests/e2e/` pilote un vrai Chromium sur le plateau (chat, indicateur de
frappe, vote, registre des scrutins, voyante, loup, sorcière). Sans Playwright,
ces tests sont ignorés.

```bash
pip install -r requirements-dev.txt
playwright install chromium
cd loup-garou && python manage.py test game.tests.e2e
```

## 🩺 Dépannage

| Erreur | Cause et solution |
|---|---|
| `ModuleNotFoundError: No module named 'whitenoise'` (ou un autre module) | Dépendance ajoutée à `requirements.txt` mais pas installée : `pip install -r requirements.txt` dans le venv |
| `ProgrammingError: column … does not exist` | Migrations non appliquées : `python manage.py migrate` |
| `required variable SECRET_KEY is missing a value` (Docker) | Définir `SECRET_KEY` dans `.env` (commande de génération dans `.env.example`) |
| Erreur 403 / 429 de Mistral, IA qui répètent leurs phrases de secours | Modèle indisponible avec votre offre ou limite de débit : changer `MISTRAL_MODEL` (voir l'encadré « Modèle Mistral ») |
| Port 8000 déjà utilisé | Arrêter l'autre serveur (`runserver` ou `docker compose down`) |

## 🔌 API JSON (utilisée par `static/game/live.js`)

| Méthode | Route | Description |
|---|---|---|
| `GET` | `/` | Écran de départ, ou plateau si une partie est en cours |
| `POST` | `/partie/nouvelle` | Crée une partie (`name`, `role` en DEBUG) |
| `POST` | `/partie/quitter` | Quitte la partie en cours |
| `GET` | `/api/partie/etat?since=<id>` | État vu par l'humain + messages après `since`, IA en train d'écrire (`typing`) ; fait aussi avancer la partie |
| `POST` | `/api/partie/message` | `{"text": "...", "channel": "PUBLIC" \| "WOLVES"}` |
| `POST` | `/api/partie/vote` | `{"target_id": <id>}` ou `null` pour un vote blanc |
| `POST` | `/api/partie/debat/passer` | Clôt le débat et passe au vote |
| `POST` | `/api/partie/nuit` | `{"action": "seer" \| "wolf", "target_id": <id>}` ou `{"action": "witch", "heal": true, "kill_target_id": <id>}` |

Toutes les actions sont validées par l'arbitre du moteur (`game.engine.actions`) :
une action illégale renvoie une erreur 400 avec un message explicite.

## 🤖 Agents IA

### Les 6 personnalités (`game/ai/personas.py`)

Le Stratège · La Mauvaise Joueuse · Le Cynique · La Paranoïaque · La Diplomate · L'Impulsif

Chaque personnalité fournit un caractère injecté dans le prompt système, une
température de génération et des phrases de secours dans son ton.

### Ce que font les IA

- **Débat (2 min)** : prises de parole spontanées, et **réponse à chaque message
  du joueur** (les joueurs qu'il nomme répondent en premier), toute la journée.
- **Indicateur de frappe** : « Margaux écrit… » pendant qu'une IA rédige.
- **Repli** : si Mistral échoue (clé, délai, quota, réponse invalide), l'IA joue
  une action légale avec une phrase de secours de sa personnalité ; la partie
  ne se bloque jamais.
- **Garde-fous** : texte des joueurs échappé et balisé (anti-injection), un loup
  ne peut pas se dévoiler en public, plafond de tokens par partie.

Réglages (`loupgarou/settings.py`) : `AI_DEBATE_MAX_MESSAGES` (16 messages
spontanés par débat), `AI_DEBATE_GAP` (5 s de silence entre deux salves),
`AI_PACING` (pause entre deux répliques), `AI_MAX_CONCURRENT_CALLS` (2 appels
Mistral simultanés).

## 🧩 Fichiers principaux

| Fichier | Rôle |
|---|---|
| `loup-garou/templates/base.html` | Thème médiéval (parchemin, bois, or, cire) |
| `loup-garou/templates/game/start.html` | Écran de départ (nouvelle partie) |
| `loup-garou/templates/game/village.html` | Plateau, chat, interfaces de nuit et modales |
| `loup-garou/static/game/live.js` | Polling de l'API et envoi des actions du joueur |
| `loup-garou/game/views.py` | Pages et API JSON |
| `loup-garou/game/presenters.py` | Données d'affichage construites depuis la vue autorisée |
| `loup-garou/game/engine/` | Règles, création de partie, actions, résolution, state machine |
| `loup-garou/game/ai/` | Personnalités, prompts, mémoire, décisions, orchestrateur |
| `loup-garou/game/services/` | Client Mistral et boucle de jeu |
