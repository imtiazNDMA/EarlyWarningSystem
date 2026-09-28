from unittest.mock import patch

import pytest
from flask import Flask

from extensions import init_repository
from repositories.postgres import PostgresRepository


def test_postgres_backend_is_selected_from_configuration():
    app = Flask(__name__)
    app.config.update(
        REPOSITORY_BACKEND="postgres",
        DATABASE_URL="postgresql://example.invalid/weather",
        DATABASE_CONNECT_TIMEOUT=7,
        CACHE_TIME=60,
    )

    with patch.object(PostgresRepository, "initialize") as initialize:
        init_repository(app)

    repository = app.extensions["repository"]
    assert isinstance(repository, PostgresRepository)
    assert repository.database_url == "postgresql://example.invalid/weather"
    assert repository.connect_timeout == 7
    initialize.assert_called_once_with()


def test_unknown_repository_backend_fails_startup():
    app = Flask(__name__)
    app.config["REPOSITORY_BACKEND"] = "unknown"

    with pytest.raises(ValueError, match="Unsupported repository backend"):
        init_repository(app)
