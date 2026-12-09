# 📋 Résumé des modifications pour la limitation des tokens Mistral

## 🎯 Objectif
Implémenter un système de **limitation des tokens** pour éviter les coûts imprévisibles liés à l'utilisation de l'API Mistral. Ce système inclut :
- Une limite **par session** (pour éviter les abus par navigateur).
- Une limite **par IP/jour** (pour éviter les abus par utilisateur).
- Un **budget global/jour** (pour éviter les dépassements de coût).
- Une limite de **parties simultanées par session** (pour éviter les sessions concurrentes).

---

## 📌 Modifications effectuées

### 1️⃣ **Configuration des limites (`loupgarou/settings.py`)**
Ajout des constantes pour définir les limites de tokens :
```python
# Limites de tokens Mistral
AI_MAX_TOKENS_PER_SESSION = 50000       # 50k tokens/session
AI_MAX_TOKENS_PER_IP_DAILY = 10_000_000 # 10M tokens/IP/jour
AI_MAX_TOKENS_PER_DAY = 100_000_000     # 100M tokens/jour (budget global)
AI_MAX_CONCURRENT_GAMES_PER_SESSION = 1  # 1 partie simultanée max
```

---

### 2️⃣ **Middleware pour appliquer les limites (`loupgarou/middleware.py`)**
- **Vérification des limites** avant chaque requête liée aux parties (`/game/`, `/partie/`).
- **Exclusion des routes critiques** pour permettre :
  - L'abandon d'une partie (`/partie/quitter`).
  - Le rafraîchissement de l'état de la partie (`/api/partie/etat`).
  - L'envoi de messages (`/api/partie/message`).
  - Les votes (`/api/partie/vote`).
  - Les actions de nuit (`/api/partie/nuit`).
  - L'affichage des compteurs (`/debug/tokens/`).
- **Blocage des requêtes** si une limite est dépassée (code HTTP `429 Too Many Requests`).
- **Stockage de l'IP dans le cache** pour le suivi (`session:{session_id}:ip`).

**Limites vérifiées dans le middleware :**
- Nombre de parties simultanées par session (`AI_MAX_CONCURRENT_GAMES_PER_SESSION`).
- Tokens utilisés par session (`AI_MAX_TOKENS_PER_SESSION`).
- Tokens utilisés par IP/jour (`AI_MAX_TOKENS_PER_IP_DAILY`).
- Budget global/jour (`AI_MAX_TOKENS_PER_DAY`).

---

### 3️⃣ **Mise à jour des compteurs (`game/services/mistral_client.py`)**
- **Incrémentation des compteurs** après chaque appel réussi à l'API Mistral (`status == CallStatus.OK`).
- **Récupération de l'IP** depuis le cache si non fournie (`session:{session_id}:ip`).
- **Mise à jour des compteurs suivants** :
  - `session:{session_id}:tokens` (tokens par session).
  - `ip:{ip}:{date}:tokens` (tokens par IP/jour).
  - `global:{date}:tokens` (budget global/jour).

---

### 4️⃣ **Affichage des compteurs (`game/views.py`)**
- **Route `/debug/tokens/`** pour afficher les compteurs en JSON.
- **Données affichées** :
  ```json
  {
    "session": {
      "id": "...",
      "tokens_used": 1234,
      "games_count": 1,
      "active_games": [],
      "tokens_limit": 50000,
      "games_limit": 1
    },
    "ip": {
      "address": "192.168.1.1",
      "daily_tokens_used": 5000,
      "daily_limit": 10000000
    },
    "global": {
      "daily_tokens_used": 50000,
      "daily_limit": 100000000
    }
  }
  ```

---

### 5️⃣ **Passage de l'IP dans les appels (`game/ai/decisions.py` et `game/services/mistral_client.py`)**
- **Ajout du paramètre `ip`** dans les fonctions :
  - `decide()` dans `decisions.py`.
  - `get_game_response()` et `get_agent_response()` dans `mistral_client.py`.
- **Récupération de l'IP** depuis le cache si non fournie (`session:{session_id}:ip`).

---

### 6️⃣ **Configuration de Redis (`docker-compose.yml` et `settings.py`)**
- **Ajout d'un service Redis** dans `docker-compose.yml` pour persister les compteurs entre les redémarrages.
- **Configuration de `CACHES`** dans `settings.py` pour utiliser Redis.
- **Configuration de `SESSION_ENGINE`** pour utiliser Redis comme backend de session.
- **Ajout des dépendances** `redis` et `django-redis` dans `requirements.txt`.

---

### 7️⃣ **Logs de debug (`settings.py`, `mistral_client.py`, `middleware.py`)**
- **Activation des logs de debug** pour les modules :
  - `game.ai.decisions`
  - `game.services.mistral_client`
- **Ajout de logs** dans `_complete` et le middleware pour diagnostiquer les compteurs.

---

## 📊 Clés de cache utilisées
| **Clé**                          | **Description**                          | **Exemple**                          |
|----------------------------------|------------------------------------------|--------------------------------------|
| `session:{session_id}:tokens`    | Tokens utilisés par session.             | `session:abc123:tokens`              |
| `session:{session_id}:ip`         | IP associée à une session.               | `session:abc123:ip`                  |
| `session:{session_id}:games_count` | Nombre de parties lancées par session. | `session:abc123:games_count`        |
| `session:{session_id}:active_games` | Liste des parties actives par session. | `session:abc123:active_games`        |
| `ip:{ip}:{date}:tokens`           | Tokens utilisés par IP/jour.             | `ip:192.168.1.1:2026-12-09:tokens`   |
| `ip:{ip}:active_games`           | Liste des parties actives par IP.       | `ip:192.168.1.1:active_games`        |
| `global:{date}:tokens`            | Tokens utilisés globalement/jour.        | `global:2026-12-09:tokens`           |

---

## 🚀 Commits associés
| **Commit**       | **Description**                                                                 |
|------------------|---------------------------------------------------------------------------------|
| `4467545`        | Ajout des limites de tokens (session, IP/jour, budget global) dans `settings.py`. |
| `19e63ab`        | Vérification du budget global/jour dans le middleware.                         |
| `6630bae`        | Incrémentation du budget global/jour dans `_complete`.                         |
| `1972439`        | Affichage du budget global dans `/debug/tokens/`.                              |
| `db51e19`        | Ajout de la récupération de l'IP pour le suivi des tokens par session.         |
| `484147f`        | Correction de la récupération de l'IP dans `_complete`.                        |
| `33341f3`        | Suppression de l'import redondant de `cache` dans `_complete`.                |
| `970cec5`        | Ajout de logs pour diagnostiquer les compteurs.                               |
| `def6b22`        | Exclusion de `/debug/tokens/` des vérifications de limite dans le middleware. |

---

## 🧪 Tests recommandés
1. **Lancer une partie** et vérifier que `/debug/tokens/` affiche les compteurs.
2. **Lancer une deuxième partie** → Vous devriez voir un message d'erreur (limite de parties simultanées).
3. **Abandonner la partie** (`/partie/quitter`) → Vous devriez pouvoir en lancer une nouvelle.
4. **Vérifier la persistance** :
   - Redémarrez les conteneurs (`docker-compose down && docker-compose up`).
   - Vérifiez que les compteurs sont toujours affichés dans `/debug/tokens/`.

---

## 📌 Notes
- **Redis est requis** pour que les compteurs persistent entre les redémarrages.
- **Les limites sont configurables** via les variables dans `settings.py`.
- **Les routes critiques** (`/partie/quitter`, `/api/partie/etat`, etc.) sont exclues des vérifications de limite pour permettre un fonctionnement normal du jeu.
- **Le budget global** (`AI_MAX_TOKENS_PER_DAY`) bloque **toutes les requêtes** si la limite est dépassée.

---

## 🔗 Liens utiles
- **Route pour afficher les compteurs** : `/debug/tokens/`
- **Documentation Django Cache** : [https://docs.djangoproject.com/en/6.1/topics/cache/](https://docs.djangoproject.com/en/6.1/topics/cache/)
- **Documentation django-redis** : [https://github.com/jazzband/django-redis](https://github.com/jazzband/django-redis)
