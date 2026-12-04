"""Production runs with SENTRY_DSN set; CI and local runs don't, so settings.py's Sentry block never
ran in tests. Load the settings once with it on, so a Sentry SDK change that breaks sentry_sdk.init()
fails here instead of on the server (Sentry 3.0 dropped LoggingIntegration(sentry_logs_level=...))."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_settings_load_with_sentry_on():
    env = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "backend.settings",
        # Nothing listens on port 9, so nothing is ever sent anywhere.
        "SENTRY_DSN": "http://public@127.0.0.1:9/1",
        "SENTRY_ENVIRONMENT": "test",
    }
    run = subprocess.run(
        [sys.executable, "-c", "import django; django.setup()"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode == 0, run.stderr
