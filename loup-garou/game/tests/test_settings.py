"""Réglages : SECRET_KEY obligatoire en production, aucune clé dans le code."""

import os
import re
import subprocess
import sys
from pathlib import Path

from unittest import skipIf

from django.test import SimpleTestCase

PROJECT = Path(__file__).resolve().parents[2]

# Le .env local (chargé par settings.py) ne doit pas fausser les tests de
# configuration : on neutralise load_dotenv dans le sous-processus.
NO_LOCAL_ENV = "import dotenv; dotenv.load_dotenv = lambda *a, **k: False;"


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

    def test_debug_off_refuses_an_insecure_key(self):
        # Audit SEC-03 : l'ancienne clé « django-insecure-… » est lisible dans
        # l'historique git (commits 78d3f34 → 7d6b737) : elle est compromise.
        result = check(DEBUG="0", SECRET_KEY="django-insecure-wg61x--=%(r@i=b97z*bw0p3s*6$^5cd&(8j!m(^z-ez#tf)kc")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("django-insecure-", result.stderr)

    def test_development_keeps_working_without_a_key(self):
        result = check(DEBUG="1", SECRET_KEY="")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_secret_key_is_written_in_the_code(self):
        settings_py = (PROJECT / "loupgarou" / "settings.py").read_text()
        self.assertIsNone(re.search(r"SECRET_KEY\s*=\s*['\"]", settings_py))


def settings_output(code, **env):
    """Exécute ``code`` avec les réglages chargés, sans DEBUG ni hôtes hérités."""
    environ = {
        k: v for k, v in os.environ.items()
        if k not in ("SECRET_KEY", "DEBUG", "ALLOWED_HOSTS")
    }
    environ.update(env, DATABASE_URL="sqlite:///:memory:")
    script = NO_LOCAL_ENV + (
        "import os; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'loupgarou.settings');"
        "from django.conf import settings;" + code
    )
    return subprocess.run(
        [sys.executable, "-c", script], cwd=PROJECT, env=environ,
        capture_output=True, text=True, timeout=60,
    )


def _local_env_sets(*names):
    """Vrai si le .env de la racine (chargé par settings.py) définit l'une de ces variables."""
    env_file = PROJECT.parent / ".env"
    if not env_file.exists():
        return False
    keys = {line.split("=", 1)[0].strip() for line in env_file.read_text().splitlines() if "=" in line}
    return any(name in keys for name in names)


@skipIf(_local_env_sets("DEBUG", "ALLOWED_HOSTS"), "le .env local fixe DEBUG ou ALLOWED_HOSTS")
class SafeDefaultsTests(SimpleTestCase):
    """Audit SEC-01 : sans configuration, l'application démarre en mode production."""

    def test_debug_is_off_by_default(self):
        result = settings_output("print(settings.DEBUG)", SECRET_KEY="une-vraie-cle-de-test-tres-longue-et-aleatoire")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "False")

    def test_without_any_config_the_secret_key_is_required(self):
        result = settings_output("print(settings.DEBUG)")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SECRET_KEY", result.stderr)

    def test_only_debug_1_enables_debug(self):
        for value, expected in (("1", "True"), ("0", "False"), ("true", "False"), ("", "False")):
            with self.subTest(DEBUG=value):
                result = settings_output(
                    "print(settings.DEBUG)", DEBUG=value,
                    SECRET_KEY="une-vraie-cle-de-test-tres-longue-et-aleatoire",
                )
                self.assertEqual(result.stdout.strip(), expected, result.stderr)

    def test_allowed_hosts_are_local_by_default(self):
        result = settings_output("print(settings.ALLOWED_HOSTS)", SECRET_KEY="une-vraie-cle-de-test-tres-longue-et-aleatoire")
        self.assertEqual(result.stdout.strip(), "['localhost', '127.0.0.1']", result.stderr)


def run_settings(code, **env):
    """Exécute ``code`` avec les réglages chargés, sans DATABASE_URL ni DB_* hérités."""
    environ = {
        k: v for k, v in os.environ.items()
        if k not in ("SECRET_KEY", "DEBUG", "DATABASE_URL") and not k.startswith("DB_")
    }
    environ.update(env)
    script = NO_LOCAL_ENV + (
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
