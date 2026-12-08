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
