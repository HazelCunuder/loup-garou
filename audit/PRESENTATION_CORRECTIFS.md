# Présentation des correctifs

Pour chaque point : **le souci → le correctif dans le code**. Le code se montre sur GitHub (lien du commit).

Dépôt : https://github.com/UmbertoEmonds/audit-loup-garou

> **Lexique DEBUG** (la variable répond à la question « debug activé ? »)
>
> | Valeur | Mode | Choix du rôle |
> |---|---|---|
> | `DEBUG=1` | **debug** (développement) | ✅ visible |
> | `DEBUG=0` | **production** | ❌ caché |
> | absent | **production** (depuis le correctif) | ❌ caché |
>
> Moyen mnémotechnique : **1 = oui, debug allumé** · **0 = non, debug éteint**.

---

## 4. 🟠 DEBUG activé par défaut (la démo)

### Le souci
Sans configuration, le site démarrait en **DEBUG=1** : pages d'erreur détaillées, et surtout **le joueur pouvait choisir son rôle** (triche).

### Le correctif — [commit 1e2dae1](https://github.com/UmbertoEmonds/audit-loup-garou/commit/1e2dae1)
`loup-garou/loupgarou/settings.py`
```python
# AVANT : debug activé si on ne dit rien
DEBUG = os.getenv('DEBUG', '1') != '0'

# APRÈS : debug désactivé si on ne dit rien
DEBUG = os.getenv('DEBUG', '0') == '1'
```

Le choix du rôle n'apparaît qu'en DEBUG (`loup-garou/game/views.py`, l. 63) :
```python
"debug_roles": list(ROLE_BY_KEY) if settings.DEBUG else [],
```

### La démo (depuis la racine du projet, navigation privée)

**Sans DEBUG → pas de choix du rôle**
```bash
docker compose up -d
```
http://localhost:8000 → aucun menu « Rôle ».

**Avec DEBUG=1, ajouté au lancement → choix du rôle**
```bash
DEBUG=1 docker compose up -d
```
http://localhost:8000 (rafraîchir) → menu **« Rôle (mode DEBUG) »**.

**Retour en production**
```bash
docker compose up -d
```

> **À dire :** le mode debug n'est plus activé par défaut. Il faut l'ajouter explicitement au lancement du serveur.

---

## 1. 🟡 Ancienne clé Django dans l'historique Git

### Le souci
La clé `django-insecure-…` reste lisible dans l'historique :
```bash
git show 78d3f34:loup-garou/loupgarou/settings.py | grep SECRET_KEY
```

### Le correctif — [commit ec71d89](https://github.com/UmbertoEmonds/audit-loup-garou/commit/ec71d89)
`loup-garou/loupgarou/settings.py` : en production, une clé `django-insecure-…` est refusée au démarrage.
```python
if not DEBUG and SECRET_KEY.startswith('django-insecure-'):
    raise ImproperlyConfigured("SECRET_KEY « django-insecure-… » refusée avec DEBUG=0 …")
```

> **À dire :** on ne réécrit pas l'historique (le dépôt est forké). On déclare la clé compromise et on interdit de s'en servir.

---

## 2. 🟡 Mots de passe BDD par défaut

### Le souci
Mot de passe `postgres` / `loupgarou` par défaut dans `settings.py`, `docker-compose.yml` et `.env.example`.

### Le correctif — [commit c4366fa](https://github.com/UmbertoEmonds/audit-loup-garou/commit/c4366fa)
`docker-compose.yml` : plus de valeur par défaut, le mot de passe est obligatoire dans `.env`.
```yaml
# AVANT
POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-loupgarou}
# APRÈS
POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?Définissez POSTGRES_PASSWORD dans .env}
```
`settings.py` : en production, pas de démarrage sans mot de passe. `.env.example` : valeur vide.

---

## Questions probables

| Question | Réponse |
|---|---|
| `DEBUG=0` par défaut gêne les développeurs ? | Non : il suffit d'ajouter `DEBUG=1` au lancement. |
| Et les autres points de l'audit ? | Fatima les présente : voir `CORRECTIFS2.md`. |
