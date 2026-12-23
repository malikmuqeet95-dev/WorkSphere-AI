from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.db.session import get_db


def test_database_configuration_defaults():
    settings = Settings(
        _env_file=None,
        db_pool_size=5,
        db_max_overflow=10,
    )

    assert settings.db_pool_size == 5
    assert settings.db_max_overflow == 10


def test_database_url_is_redacted():
    settings = Settings(
        _env_file=None,
        database_url=("postgresql+psycopg://test:dummy_password@localhost/test"),
    )

    assert "dummy_password" not in str(settings.database_url)


def test_session_closes_after_use():
    session = MagicMock()

    with patch(
        "app.db.session.get_session_factory",
        return_value=lambda: session,
    ):
        dependency = get_db()

        assert next(dependency) is session

        dependency.close()

    session.close.assert_called_once()


def test_session_rolls_back_on_error():
    session = MagicMock()

    with patch(
        "app.db.session.get_session_factory",
        return_value=lambda: session,
    ):
        dependency = get_db()
        next(dependency)

        with pytest.raises(RuntimeError):
            dependency.throw(RuntimeError("Test failure"))

    session.rollback.assert_called_once()
    session.close.assert_called_once()


def test_readiness_success():
    from app.api.v1.endpoints.system import readiness

    engine = MagicMock()

    with patch(
        "app.api.v1.endpoints.system.get_engine",
        return_value=engine,
    ):
        response = readiness()

    assert response.status_code == 200


def test_readiness_database_failure():
    from app.api.v1.endpoints.system import readiness

    engine = MagicMock()

    engine.connect.side_effect = OperationalError(
        "SELECT 1",
        {},
        Exception("Database unavailable"),
    )

    with patch(
        "app.api.v1.endpoints.system.get_engine",
        return_value=engine,
    ):
        response = readiness()

    assert response.status_code == 503
