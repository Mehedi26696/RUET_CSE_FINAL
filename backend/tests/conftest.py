import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("JWT_SECRET", "test-secret-only-32-characters-long-do-not-deploy")
os.environ.setdefault("CITY_KEY", "test-city-key")
os.environ.setdefault("SOURCE_ENV", "pytest")


@pytest.fixture
def rule_store():
    from app.rules.engine import RuleStore

    path = Path(__file__).parents[1] / "data/documents.json"
    return RuleStore(json.loads(path.read_text(encoding="utf-8"))["documents"])
