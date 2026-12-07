"""``manage.py migrate`` qui crée d'abord la base PostgreSQL si elle n'existe pas.

Remplace la commande de Django (une commande d'application est prioritaire
sur celle du même nom dans ``django.core``) ; tout le reste est inchangé.
"""

from django.core.management.base import CommandError
from django.core.management.commands.migrate import Command as MigrateCommand
from django.db import DatabaseError, connections

from loupgarou.database import ensure_database


class Command(MigrateCommand):
    help = MigrateCommand.help + " Crée la base PostgreSQL si elle n'existe pas."

    def handle(self, *args, **options):
        connection = connections[options["database"]]
        if options["check_unapplied"] or options["plan"]:
            # Modes en lecture seule : ne rien créer, même pas la base.
            return super().handle(*args, **options)
        try:
            created = ensure_database(connection)
        except DatabaseError as error:
            raise CommandError(str(error)) from error
        if created and options["verbosity"] >= 1:
            self.stdout.write(
                self.style.SUCCESS(f"Base « {connection.settings_dict['NAME']} » créée.")
            )
        return super().handle(*args, **options)
