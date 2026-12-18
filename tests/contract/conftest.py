"""Contract suite for stream protocol v1.

The target engine is `LI_ENGINE_URL` (with `LI_ENGINE_TOKEN` when it needs one).
Without it, the suite starts a `fake` profile engine itself.
Tests that need an engine with special settings start their own and are skipped
when an external engine is given.
"""

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from support import EXTERNAL_ENGINE_URL, running_engine


@pytest.fixture(scope="session")
def engine_url(tmp_path_factory: pytest.TempPathFactory) -> Generator[str]:
    if EXTERNAL_ENGINE_URL:
        yield EXTERNAL_ENGINE_URL
        return
    with running_engine(Path(tmp_path_factory.mktemp("engine"))) as engine:
        yield engine.url


@pytest.fixture(scope="session")
def engine_token() -> str | None:
    return os.environ.get("LI_ENGINE_TOKEN") if EXTERNAL_ENGINE_URL else None


@pytest.fixture(scope="session")
def url_token(engine_url: str, engine_token: str | None) -> tuple[str, str | None]:
    return engine_url, engine_token
