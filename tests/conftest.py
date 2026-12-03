"""Pytest configuration and test isolation fixtures."""

import os
import pytest
import tempfile
from config import settings
from agent.tools import init_db, active_sessions


@pytest.fixture(autouse=True)
def setup_test_environment(tmp_path):
    """Isolates each test with a clean SQLite database and ensures DRY_RUN is active."""
    # Force dry run mode for safety
    os.environ["DRY_RUN"] = "true"
    settings.DRY_RUN = True

    # Use a temporary SQLite database per test
    test_db = str(tmp_path / "test_sessions.db")
    settings.DB_PATH = test_db
    
    # Initialize fresh schema
    init_db(test_db)
    active_sessions.clear()

    yield

    active_sessions.clear()
