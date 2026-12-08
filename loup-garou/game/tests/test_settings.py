"""Réglages : SECRET_KEY obligatoire en production, aucune clé dans le code."""

import os
import re
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase

PROJECT = Path(__file__).resolve().parents[2]


def check(**env):
    environ = {k: v for k, v in os.environ.items() if k not in ("SECRET_KEY", "DEBUG")}
    environ.update(env, DATABASE_URL="sqlite:///:memory:")
    return subprocess.run(
        [sys.executable, "manage.py", "check"], cwd=PROJECT, env=environ,
        capture_output=True, text=True, timeout=60,
    )


class ProductionSettingsTests(SimpleTestCase):
    def test_debug_off_requires_a_real_secret_key(self):
        result = check(DEBUG="0", SECRET_KEY="")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SECRET_KEY", result.stderr)

    def test_debug_off_with_a_secret_key_starts(self):
        result = check(DEBUG="0", SECRET_KEY="une-vraie-cle-de-test-tres-longue-et-aleatoire")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_development_keeps_working_without_a_key(self):
        result = check(DEBUG="1", SECRET_KEY="")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_secret_key_is_written_in_the_code(self):
        settings_py = (PROJECT / "loupgarou" / "settings.py").read_text()
        self.assertNotIn("django-insecure", settings_py)


def run_settings(code, **env):
    """Exécute ``code`` avec les réglages chargés, sans DATABASE_URL ni DB_* hérités."""
    environ = {
        k: v for k, v in os.environ.items()
        if k not in ("SECRET_KEY", "DEBUG", "DATABASE_URL") and not k.startswith("DB_")
    }
    environ.update(env)
    script = (
        "import os; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'loupgarou.settings');"
        "from django.conf import settings;" + code
    )
    return subprocess.run(
        [sys.executable, "-c", script], cwd=PROJECT, env=environ,
        capture_output=True, text=True, timeout=60,
    )


class DatabasePasswordTests(SimpleTestCase):
    """Audit SEC-05 : aucun mot de passe de base connu de tous par défaut."""

    def test_no_default_password_in_development(self):
        result = run_settings("print(repr(settings.DATABASES['default']['PASSWORD']))", DEBUG="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "''")

    def test_production_requires_a_database_password(self):
        result = run_settings("print(settings.DATABASES['default']['ENGINE'])", DEBUG="0", SECRET_KEY="une-vraie-cle-de-test-tres-longue-et-aleatoire")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DB_PASSWORD", result.stderr)

    def test_production_with_a_database_password_starts(self):
        result = run_settings(
            "print(settings.DATABASES['default']['ENGINE'])", DEBUG="0", SECRET_KEY="une-vraie-cle-de-test-tres-longue-et-aleatoire",
            DB_PASSWORD="un-mot-de-passe-solide",
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_compose_and_env_example_have_no_default_password(self):
        root = PROJECT.parent
        compose = (root / "docker-compose.yml").read_text()
        self.assertNotIn(":-loupgarou}", compose)
        self.assertIn("${POSTGRES_PASSWORD:?", compose)
        env_example = (root / ".env.example").read_text()
        self.assertIsNone(re.search(r"^POSTGRES_PASSWORD=\S", env_example, re.MULTILINE))
