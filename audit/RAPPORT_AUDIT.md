# Audit du projet de Lohan, Hazel et Baptiste

Dépôt audité : `HazelCunuder/loup-garou`, branche `develop`, commit `e2f4bf6` (8 déc. 2026).

Preuves reproductibles : [`audit/preuves/test_preuves.py`](preuves/test_preuves.py). Chaque test **passe tant que le défaut existe**.

```bash
cd loup-garou
PYTHONPATH=../audit DATABASE_URL=sqlite:///audit.sqlite3 python manage.py test preuves -v 2
```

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

---

## 🔴 CRITIQUE

### 3. Dépense Mistral sans plafond
Création de parties illimitée (100 en 1 s) et 300 000 tokens de budget par partie → facture illimitée.
- `loup-garou/game/views.py`, l. 91 : `new_game_view` → aucune limite de création
- `loup-garou/loupgarou/settings.py` : `AI_MAX_TOKENS_PER_GAME` → plafond par partie, pas global
- `loup-garou/game/ai/decisions.py` : `over_budget` → ne compte que la partie en cours
- Preuve : `COST01UnlimitedGames`

---

## 🟠 MOYEN

### 4. DEBUG activé par défaut
Sans `.env` : mode DEBUG + tous les domaines acceptés → pages d'erreur détaillées et menu de triche (choix du rôle) en production.
- `loup-garou/loupgarou/settings.py`, l. 40 : `DEBUG = os.getenv('DEBUG', '1')`
- `loup-garou/loupgarou/settings.py`, l. 55 : `os.getenv('ALLOWED_HOSTS', '*')`
- Preuve : `SEC01ConfigurationFailOpen`

### 5. Ne tient pas la charge
2 appels IA à la fois pour tout le serveur → au-delà d'environ 10 joueurs, les IA n'ont plus le temps de jouer avant la fin des timers.
- `loup-garou/game/ai/orchestrator.py`, l. 58-74 : `BoundedSemaphore(2)` partagé par toutes les parties
- `Dockerfile` : `--workers 1` (état des IA en mémoire)
- Preuve : `PERF03GlobalCallSemaphore`

### 6. Un joueur mort peut clore le débat
- `loup-garou/game/engine/actions.py`, l. 219 : `skip_debate` ne vérifie pas `is_alive`
- `loup-garou/static/game/live.js`, l. 323 : bouton toujours affiché pour un mort
- Preuve : `FUN01DeadHumanCanSkipDebate`

### 7. RGPD : mentions incomplètes
Aucun contact pour exercer ses droits, pas de mentions légales.
- `loup-garou/loupgarou/settings.py` : `PRIVACY_CONTACT` vide par défaut
- `/mentions-legales` → 404
- Preuve : `RGPD01IncompleteNotice`

### 8. Tokens gaspillés
72 % de chaque appel IA est un texte fixe répété (≈ 860 tokens sur ≈ 1 200).
- `loup-garou/game/services/mistral_client.py`, l. 30 : `SYSTEM_PROMPT`
- `loup-garou/game/ai/prompts.py`, l. 37 : `RULES`
- `loup-garou/game/ai/personas.py` : `prompt_block`
- Preuve : `PERF02PromptTokens`

---

## 🟡 FAIBLE

### 9. Fuite d'info : la phase sorcière disparaît quand elle n'a plus de potion
- `loup-garou/game/engine/state_machine.py`, l. 36-52 : `is_phase_playable`
- Preuve : `FUN02SkippedWitchPhaseLeaksPotions`

### 10. Double clic sur « Voter » → erreur 500
- `loup-garou/game/engine/actions.py`, l. 24 et 88-98 : pas de verrou sur la vérification « déjà voté »
- Preuve : `FUN03RaceOnVoteGives500`

### 11. Cookie de session stocké en clair en base
Quiconque lit la base peut usurper un joueur.
- `loup-garou/game/models.py`, l. 55 : `session_key`
- `loup-garou/game/admin.py`, l. 31 : visible et cherchable dans l'admin
- Preuve : `SEC02SessionKeyStoredInClear`

### 12. Sécurité HTTP incomplète (`check --deploy` échoue)
- `loup-garou/loupgarou/settings.py`, l. 247 : `MAILERS` → erreur ; HSTS, redirection HTTPS et CSP absents ; `/admin/` sans limite de tentatives
- Démo : `DEBUG=0 SECRET_KEY=… python manage.py check --deploy` → code de sortie 1

### 13. Suppression à 30 jours non garantie
Ne se lance qu'à la création d'une partie ou au redémarrage.
- `loup-garou/game/views.py`, l. 97 : `purge_expired_games()`
- `docker/entrypoint.sh` : `purge_games`

### 14. 400 Ko de JavaScript pour générer le CSS à chaque chargement
- `loup-garou/templates/base.html`, l. 11 : `tailwind-play.js`
- Preuve : `PERF04PageWeight`

### 15. Dette de code et de documentation
- `loup-garou/game/services/mistral_client.py`, l. 255 : `get_game_response` → code mort
- `README.md` : section « Structure » inexacte
- `requirements.txt` : `psycopg2-binary` et `dj_database_url` sans version fixée
