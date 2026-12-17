"""Check actual imports in fresh interpreters, including transitive dependencies."""
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("entry", ["doki.worker", "doki.cli", "doki.evals.extraction"])
def test_non_http_entry_points_do_not_load_api(entry):
    subprocess.run(
        [sys.executable, "-c", """
import importlib, sys
importlib.import_module(sys.argv[1])
assert not {"fastapi", "doki.api", "doki.main"}.intersection(sys.modules)
""", entry],
        check=True,
    )


def test_api_does_not_load_background_handlers():
    subprocess.run(
        [sys.executable, "-c", """
import sys
import doki.main
assert not {"doki.worker", "doki.jobs.extract", "doki.jobs.reports", "doki.jobs.webhooks"}.intersection(sys.modules)
"""],
        check=True,
    )


def test_migration_directory_is_resolved_from_source():
    from doki.infrastructure.db import MIGRATIONS

    assert MIGRATIONS == Path(__file__).resolve().parents[2] / "migrations"
    assert (MIGRATIONS / "001_init.sql").is_file()
