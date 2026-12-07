"""Création de la base PostgreSQL si elle n'existe pas (``manage.py migrate``)."""

import uuid
from contextlib import contextmanager
from io import StringIO
from unittest import mock, skipUnless

from django.core.management import call_command, get_commands
from django.core.management.base import CommandError
from django.core.management.commands.migrate import Command as DjangoMigrate
from django.db import DatabaseError, OperationalError, connection, connections
from django.test import SimpleTestCase, TransactionTestCase

from loupgarou.database import ensure_database, quote_identifier


class FakeCursor:
    """Curseur de la base de maintenance : ``existing`` = bases présentes."""

    def __init__(self, existing=(), create_error=None, created_by_other=False):
        self.existing = set(existing)
        self.create_error = create_error
        self.created_by_other = created_by_other
        self.sql = []
        self._last = None

    def execute(self, sql, params=None):
        self.sql.append(sql)
        if sql.startswith("SELECT"):
            self._last = params[0] in self.existing
        elif sql.startswith("CREATE DATABASE"):
            if self.create_error:
                if self.created_by_other:
                    self.existing.add("loupgarou")
                raise self.create_error
            self.existing.add("loupgarou")

    def fetchone(self):
        return (1,) if self._last else None


class FakeConnection:
    vendor = "postgresql"

    def __init__(self, name="loupgarou", connect_error=None, cursor=None, nodb_error=None):
        self.settings_dict = {"NAME": name}
        self.connect_error = connect_error
        self.cursor = cursor or FakeCursor()
        self.nodb_error = nodb_error

    def ensure_connection(self):
        self.connect_attempts = getattr(self, "connect_attempts", 0) + 1
        error = self.connect_error
        if isinstance(error, list):  # une erreur par tentative, puis succès
            error = error.pop(0) if error else None
        if error:
            raise error

    @contextmanager
    def _nodb_cursor(self):
        if self.nodb_error:
            raise self.nodb_error
        yield self.cursor


MISSING = OperationalError('database "loupgarou" does not exist')


class EnsureDatabaseTests(SimpleTestCase):
    def test_existing_database_is_left_alone(self):
        conn = FakeConnection()
        self.assertFalse(ensure_database(conn))
        self.assertEqual(conn.cursor.sql, [])

    def test_missing_database_is_created(self):
        conn = FakeConnection(connect_error=MISSING)
        self.assertTrue(ensure_database(conn))
        self.assertEqual(conn.cursor.sql[-1], 'CREATE DATABASE "loupgarou"')

    def test_other_engines_are_ignored(self):
        conn = FakeConnection(connect_error=MISSING)
        conn.vendor = "sqlite"
        self.assertFalse(ensure_database(conn))
        self.assertEqual(conn.cursor.sql, [])

    def test_missing_name_is_ignored(self):
        conn = FakeConnection(name="", connect_error=MISSING)
        self.assertFalse(ensure_database(conn))
        self.assertEqual(conn.cursor.sql, [])

    def test_existing_database_with_another_error_reraises_it(self):
        refused = OperationalError('password authentication failed for user "postgres"')
        conn = FakeConnection(connect_error=refused, cursor=FakeCursor(existing={"loupgarou"}))
        with self.assertRaises(OperationalError) as raised:
            ensure_database(conn)
        self.assertIs(raised.exception, refused)
        self.assertFalse(any(sql.startswith("CREATE") for sql in conn.cursor.sql))

    def test_database_created_by_another_process_meanwhile(self):
        """Course : la base apparaît entre notre échec de connexion et la vérification."""
        conn = FakeConnection(connect_error=[MISSING], cursor=FakeCursor(existing={"loupgarou"}))
        self.assertFalse(ensure_database(conn))
        self.assertEqual(conn.connect_attempts, 2)
        self.assertFalse(any(sql.startswith("CREATE") for sql in conn.cursor.sql))

    def test_unreachable_server_reraises_the_connection_error(self):
        refused = OperationalError("connection refused")
        conn = FakeConnection(connect_error=refused, nodb_error=OperationalError("also refused"))
        with self.assertRaises(OperationalError) as raised:
            ensure_database(conn)
        self.assertIs(raised.exception, refused)

    def test_missing_createdb_right_gives_a_clear_error(self):
        denied = DatabaseError("permission denied to create database\n")
        conn = FakeConnection(connect_error=MISSING, cursor=FakeCursor(create_error=denied))
        with self.assertRaisesMessage(DatabaseError, "le droit CREATEDB") as raised:
            ensure_database(conn)
        self.assertIn("« loupgarou » : permission denied to create database.", str(raised.exception))
        self.assertIs(raised.exception.__cause__, denied)

    def test_concurrent_creation_is_not_an_error(self):
        duplicate = DatabaseError('database "loupgarou" already exists')
        cursor = FakeCursor(create_error=duplicate, created_by_other=True)
        conn = FakeConnection(connect_error=MISSING, cursor=cursor)
        self.assertFalse(ensure_database(conn))

    def test_identifier_quoting(self):
        self.assertEqual(quote_identifier("loupgarou"), '"loupgarou"')
        self.assertEqual(quote_identifier('a"; DROP DATABASE x; --'), '"a""; DROP DATABASE x; --"')


class MigrateCommandTests(SimpleTestCase):
    def test_project_migrate_replaces_django_one(self):
        self.assertEqual(get_commands()["migrate"], "game")

    def test_migrate_reports_a_created_database(self):
        out = StringIO()
        with mock.patch("game.management.commands.migrate.ensure_database", return_value=True), \
                mock.patch.object(DjangoMigrate, "handle", return_value=None) as django_migrate:
            call_command("migrate", stdout=out)
        self.assertIn("créée", out.getvalue())
        django_migrate.assert_called_once()

    def test_migrate_is_silent_when_nothing_is_created(self):
        out = StringIO()
        with mock.patch("game.management.commands.migrate.ensure_database", return_value=False), \
                mock.patch.object(DjangoMigrate, "handle", return_value=None):
            call_command("migrate", stdout=out)
        self.assertEqual(out.getvalue(), "")

    def test_read_only_modes_never_create_the_database(self):
        for flag in ("--check", "--plan"):
            with self.subTest(flag=flag), \
                    mock.patch("game.management.commands.migrate.ensure_database") as ensure, \
                    mock.patch.object(DjangoMigrate, "handle", return_value=None) as django_migrate:
                call_command("migrate", flag, stdout=StringIO())
            ensure.assert_not_called()
            django_migrate.assert_called_once()

    def test_creation_failure_becomes_a_command_error(self):
        error = DatabaseError("Impossible de créer la base « x »")
        with mock.patch("game.management.commands.migrate.ensure_database", side_effect=error), \
                mock.patch.object(DjangoMigrate, "handle") as django_migrate:
            with self.assertRaisesMessage(CommandError, "Impossible de créer la base"):
                call_command("migrate")
        django_migrate.assert_not_called()


@skipUnless(connection.vendor == "postgresql", "nécessite PostgreSQL")
class PostgresIntegrationTests(TransactionTestCase):
    """Sur un vrai serveur : crée une base au nom piégé, puis la supprime."""

    def test_creates_a_missing_database_once(self):
        name = f'lg_test_{uuid.uuid4().hex[:8]} "quote"'
        default = connections["default"]  # le vrai pilote, pas le proxy ``connection``
        other = default.__class__({**default.settings_dict, "NAME": name}, alias="ensure_test")
        try:
            self.assertTrue(ensure_database(other))
            self.assertFalse(ensure_database(other))  # deuxième passage : rien à faire
            with other.cursor() as cursor:
                cursor.execute("SELECT current_database()")
                self.assertEqual(cursor.fetchone()[0], name)
        finally:
            other.close()
            with connection._nodb_cursor() as cursor:
                cursor.execute(f"DROP DATABASE IF EXISTS {quote_identifier(name)}")
