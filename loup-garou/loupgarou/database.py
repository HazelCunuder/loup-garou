"""Création de la base PostgreSQL si elle n'existe pas encore.

PostgreSQL ne connaît pas ``CREATE DATABASE IF NOT EXISTS`` : on vérifie
d'abord dans ``pg_database``, depuis la base de maintenance ``postgres``,
avant de lancer ``CREATE DATABASE``.

Appelée par ``manage.py migrate`` (voir ``game/management/commands/migrate.py``).
La création n'est tentée que si la connexion à la base échoue ET que la base
est absente : une base existante (Vercel, base gérée) ne déclenche rien, et
une autre erreur (serveur arrêté, mauvais mot de passe) est remontée telle quelle.
"""

import warnings

from django.db import DatabaseError, connections


def quote_identifier(name):
    """Nom de base entre guillemets doubles, guillemets internes doublés (norme SQL)."""
    return '"' + name.replace('"', '""') + '"'


def _exists(cursor, name):
    cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", [name])
    return cursor.fetchone() is not None


def ensure_database(connection):
    """Crée la base de ``connection`` si elle n'existe pas ; renvoie True si créée.

    Sans effet hors PostgreSQL (SQLite crée son fichier tout seul).
    """
    name = connection.settings_dict.get("NAME")
    if connection.vendor != "postgresql" or not name:
        return False
    try:
        connection.ensure_connection()
        return False  # la base existe et est joignable
    except DatabaseError as connect_error:
        original = connect_error

    connected = False
    already_there = False
    try:
        with warnings.catch_warnings():
            # Django avertit quand la base « postgres » est injoignable puis
            # se rabat sur la nôtre, absente : ce cas est traité plus bas.
            warnings.filterwarnings("ignore", "Normally Django will use", RuntimeWarning)
            with connection._nodb_cursor() as cursor:
                connected = True
                if _exists(cursor, name):
                    already_there = True
                else:
                    try:
                        cursor.execute(f"CREATE DATABASE {quote_identifier(name)}")
                    except DatabaseError:
                        # Un autre processus a pu la créer entre-temps.
                        if not _exists(cursor, name):
                            raise
                        return False
    except DatabaseError as error:
        if not connected:
            # Serveur injoignable ou identifiants refusés : l'erreur de
            # connexion d'origine est la plus parlante.
            raise original from error
        raise DatabaseError(
            f"Impossible de créer la base « {name} » : {str(error).strip()}. Vérifiez que "
            "l'utilisateur PostgreSQL a le droit CREATEDB."
        ) from error

    if already_there:
        # Soit un autre processus vient de la créer (course entre deux
        # ``migrate``), soit l'échec venait d'ailleurs (droits…) : on retente.
        try:
            connection.ensure_connection()
        except DatabaseError:
            raise original from None
        return False
    return True


def ensure_databases(aliases=None):
    """``ensure_database`` pour chaque alias (toutes les bases par défaut)."""
    return {
        alias: ensure_database(connections[alias])
        for alias in (aliases or connections)
    }
