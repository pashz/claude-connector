import pytest

from catalog.loader import load_catalog


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    """No test may use a real key or a developer's own settings."""
    for name in ("ANTHROPIC_API_KEY", "MCP_API_KEY", "DATA_CONFIG", "CLAUDE_MODEL", "RECOMMEND_PER_MINUTE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(scope="session")
def catalog():
    return load_catalog("config.yaml")


@pytest.fixture(scope="session")
def products():
    return load_catalog("config.sample.yaml")
