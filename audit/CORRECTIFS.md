# Audit du projet de Lohan, Hazel et Baptiste — Correctifs

Suivi des points corrigés. Numérotation et constats : voir [`RAPPORT_AUDIT.md`](RAPPORT_AUDIT.md).

| # | Point | Criticité | Branche | Commit |
|---|---|---|---|---|
| 1 | Ancienne clé Django dans l'historique | 🟡 Faible | `fix/01-secret-key-compromise` | `ec71d89` |
| 2 | Mots de passe BDD par défaut | 🟡 Faible | `fix/02-db-default-passwords` | `c4366fa`, `7bb8611` |
| 4 | DEBUG activé par défaut | 🟠 Moyen | `fix/04-debug-safe-defaults` | `1e2dae1` |
| 10 | Double clic sur « Voter » → erreur 500 | 🟡 Faible | `fix/10-concurrent-vote-500` | `7890d5c` |

---

## Secrets

### 1. 🟡 FAIBLE — Ancienne clé secrète Django dans l'historique Git
Ajoutée le 3 nov. (`78d3f34`), retirée le 7 déc. (`7d6b737`). Plus utilisée → risque faible, mais elle reste lisible.
- `loup-garou/loupgarou/settings.py` : `SECRET_KEY = 'django-insecure-…'`
- Démo : `git show 78d3f34:loup-garou/loupgarou/settings.py | grep SECRET_KEY`

-> Correctif : une clé commençant par `django-insecure-` est refusée au démarrage du serveur en mode production (`DEBUG=0`).

### 2. 🟡 FAIBLE — Mots de passe BDD par défaut (`postgres` / `loupgarou`)
Dangereux s'ils partent tels quels en production.
- `loup-garou/loupgarou/settings.py`, l. 129
- `docker-compose.yml` : `${POSTGRES_PASSWORD:-loupgarou}`
- `.env.example` : `POSTGRES_PASSWORD=loupgarou`

-> Correctif : le mot de passe `loupgarou` est retiré de `.env.example`. Le mot de passe est désormais exigé dans le `.env` via `DATABASE_URL`, `DB_PASSWORD` et `POSTGRES_PASSWORD`.

---

## 🟠 MOYEN

### 4. 🟠 MOYEN — DEBUG activé par défaut
Sans `.env` : mode DEBUG + tous les domaines acceptés → pages d'erreur détaillées et menu de triche (choix du rôle) en production.
- `loup-garou/loupgarou/settings.py`, l. 40 : `DEBUG = os.getenv('DEBUG', '1')`
- `loup-garou/loupgarou/settings.py`, l. 55 : `os.getenv('ALLOWED_HOSTS', '*')`

-> Correctif : `DEBUG = os.getenv('DEBUG', '1') != '0'` est remplacé par une valeur par défaut à `'0'`.
-> `ALLOWED_HOSTS` n'accepte par défaut que `localhost` et `127.0.0.1`.
-> Le mode DEBUG doit être indiqué explicitement au démarrage du serveur (`DEBUG=1 python manage.py runserver`).

---

## 🟡 FAIBLE

### 10. 🟡 FAIBLE — Double clic sur « Voter » → erreur 500
- `loup-garou/game/engine/actions.py`, l. 24 et 88-98 : pas de verrou sur la vérification « déjà voté »

-> Correctif : dans `actions.py`, nouvelle méthode `_only_once()`. Un double clic sur « Voter » (ou sur une autre action) renvoie maintenant une erreur 400 claire au lieu d'une erreur 500 : le joueur est verrouillé pendant son action, et un doublon refusé par la base devient un message d'erreur propre.
