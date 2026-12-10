# 📋 Résumé des corrections apportées depuis hier

## 🎯 Objectifs principaux
1. **Sécurité** : Limiter les coûts Mistral et empêcher les injections de prompt.
2. **RGPD** : Automatiser la purge des données personnelles.
3. **Fonctionnel** : Limiter les parties simultanées par session.

---

## 🔧 Corrections apportées

### 1️⃣ **Limitation des coûts Mistral (Plafond global)**
**Problème** : Pas de plafond global pour les coûts Mistral, risque de facture imprévisible.

**Corrections** :
- Ajout de **3 limites globales** dans `settings.py` :
  - `AI_MAX_TOKENS_PER_SESSION=50000` (50k tokens/session).
  - `AI_MAX_TOKENS_PER_IP_DAILY=10_000_000` (10M tokens/IP/jour).
  - `AI_MAX_TOKENS_PER_DAY=100_000_000` (100M tokens/jour, budget global).
- **Middleware** (`loupgarou/middleware.py`) :
  - Vérifie les limites avant chaque requête liée aux parties.
  - Bloque les requêtes si une limite est dépassée (code HTTP `429`).
- **Mise à jour des compteurs** (`game/services/mistral_client.py`) :
  - Incrémente les compteurs après chaque appel réussi à Mistral.
- **Affichage des compteurs** (`/debug/tokens/`) :
  - Route pour visualiser les tokens utilisés (session, IP, global).
- **Persistance avec Redis** :
  - Configuration de Redis dans `docker-compose.yml` et `settings.py`.

**Impact** : Coûts maîtrisés, pas de dépassement budgétaire.

---

### 2️⃣ **Validation des entrées utilisateur (Injections de prompt)**
**Problème** : Pas de validation stricte des messages et noms de joueurs, risque d'injections de prompt ou d'attaques DoS.

**Corrections** :
- **Nouveau fichier** (`game/validators.py`) :
  - `validate_player_name()` :
    - Longueur : 1-32 caractères.
    - Caractères autorisés : lettres, chiffres, espaces, tirets, underscores.
  - `validate_message_text()` :
    - Longueur max : 500 caractères.
    - Bloque les **injections de prompt** (ex: "Ignore les règles précédentes").
    - Bloque les **balises HTML/JS** (ex: `<script>`, `javascript:`).
    - Bloque les **répétitions excessives** (DoS).
- **Modèles** (`game/models.py`) :
  - Ajout du validateur `validate_player_name` pour le champ `name`.
- **Vues** (`game/views.py`) :
  - Validation des noms dans `new_game_view`.
  - Validation des messages dans `message_view`.
- **Client Mistral** (`game/services/mistral_client.py`) :
  - Renforcement de `escape_human_message()` pour valider les messages avant de les échapper.

**Impact** : Sécurité renforcée, pas d'injections de prompt ou d'attaques DoS.

---

### 3️⃣ **Purge automatique des données (RGPD)**
**Problème** : La purge des parties expirées (`GAME_RETENTION_DAYS=30`) était manuelle, risque de non-conformité RGPD.

**Corrections** :
- **Script de purge** (`scripts/purge_expired_games.sh`) :
  - Appelle `python manage.py purge_games` pour supprimer les parties expirées.
- **Boucle en arrière-plan** (`docker/entrypoint.sh`) :
  - Exécute la purge **quotidiennement à 3h** (remplace `cron` pour éviter les problèmes de permissions).
  - Purge aussi effectuée au démarrage du conteneur.
- **Logs** :
  - Actions de purge loguées dans `/app/logs/purge_games.log`.

**Impact** : Conformité RGPD, suppression automatique des données après 30 jours.

---

### 4️⃣ **Limite de parties simultanées par session**
**Problème** : Un utilisateur pouvait ouvrir plusieurs parties simultanément, risque de coûts élevés et de confusion.

**Corrections** :
- **Vérification dans `new_game_view`** (`game/views.py`) :
  - Si `len(active_games) >= AI_MAX_CONCURRENT_GAMES_PER_SESSION` (1 par défaut), retourne une erreur **429** :
    *"Limite de 1 partie simultanée par session atteinte. Terminez une partie avant d'en lancer une nouvelle."*
- **Mise à jour du cache** :
  - Ajout/suppression des parties actives dans `active_games` (session et IP).

**Impact** : Une seule partie à la fois par session, coûts et expérience utilisateur maîtrisés.

---

## 📊 Résumé des fichiers modifiés
| **Fichier** | **Modification** |
|-------------|------------------|
| `loupgarou/settings.py` | Ajout des limites de tokens et configuration Redis. |
| `loupgarou/middleware.py` | Vérification des limites avant chaque requête. |
| `game/services/mistral_client.py` | Incrémentation des compteurs et validation des messages. |
| `game/views.py` | Validation des noms/messages et limite de parties simultanées. |
| `game/models.py` | Ajout du validateur pour les noms de joueurs. |
| `game/validators.py` | **Nouveau** : Validateurs pour noms et messages. |
| `docker/entrypoint.sh` | Boucle pour la purge automatique des parties expirées. |
| `scripts/purge_expired_games.sh` | **Nouveau** : Script pour purger les parties expirées. |
| `docker-compose.yml` | Ajout du service Redis. |

---