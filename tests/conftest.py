"""Shared test setup.

Vic's reply brain (lib/features/vic_brain.py) is switched off by default so the responder tests keep exercising
the path they were written for, and its files (thread memory, run log) go to a temp folder rather than data/json.
Tests of the brain itself turn it on.

The database is a fresh one in a temp folder, with every table made, so no test reads or writes the real
database.db (or finds it missing tables, on a clean checkout). Tests that point DB_FILE at a database of their own
get put back afterwards.
"""
import os
import shutil
import tempfile

import pytest

import database

_DB_DIR = tempfile.mkdtemp(prefix="hms_tests_")
_DB_FILE = os.path.join(_DB_DIR, "database.db")
database.DB_FILE = _DB_FILE
database.init_db()


def pytest_unconfigure(config):
    database.DatabaseManager.shutdown_checkpoint()
    shutil.rmtree(_DB_DIR, ignore_errors=True)


@pytest.fixture(autouse=True, scope="module")
def _shared_test_database():
    """Start each file on the shared temp database, whatever the last one left behind."""
    if database.DB_FILE != _DB_FILE:
        database.DatabaseManager.shutdown_checkpoint()
        database.DB_FILE = _DB_FILE
    yield


@pytest.fixture(autouse=True)
def _vic_brain_sandbox(tmp_path, monkeypatch):
    from lib.features import vic_brain
    monkeypatch.setattr(vic_brain, "ENABLED", False)
    monkeypatch.setattr(vic_brain, "MEMORY_FILE", str(tmp_path / "vic_thread_memory.json"))
    monkeypatch.setattr(vic_brain, "RUN_LOG_FILE", str(tmp_path / "vic_t2_runs.jsonl"))
    monkeypatch.setattr(vic_brain, "_state", None)
    yield
