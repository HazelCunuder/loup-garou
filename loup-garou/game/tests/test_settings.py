"""Réglages : SECRET_KEY obligatoire en production, aucune clé dans le code."""

import os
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
