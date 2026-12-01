"""Shared fixtures.

Tests use an in-memory SQLite database by default. `make test-postgres` runs
the same suite against the disposable test-db container instead, by setting
TEST_DATABASE_URL.
"""

import os
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from app.database import Base
from app.main import create_app

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "sqlite://")


def pytest_configure(config: pytest.Config) -> None:
    # The app fixture drops the vehicle table after every test, so refuse to
    # run against anything that might be a real database.
    url = make_url(TEST_DATABASE_URL)
    if url.get_backend_name() != "sqlite" and not (url.database or "").endswith("_test"):
        raise pytest.UsageError(
            f"Refusing to run tests against database {url.database!r}: the tests "
            "delete data, so TEST_DATABASE_URL must name a database ending in '_test'."
        )


@pytest.fixture
def app() -> Iterator[FastAPI]:
    application = create_app(TEST_DATABASE_URL)
    yield application
    # Leave the test database empty for the next test.
    Base.metadata.drop_all(application.state.engine)
    application.state.engine.dispose()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    # Entering the context runs the app's lifespan, which creates the table.
    with TestClient(app) as test_client:
        yield test_client


def _payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "vin": "1HGCM82633A004352",
        "manufacturer_name": "Honda",
        "description": "Blue sedan, one owner",
        "horse_power": 240,
        "model_name": "Accord",
        "model_year": 2003,
        # Sent in the same form the API returns, so responses can be compared directly.
        "purchase_price": "18999.99",
        "fuel_type": "Gasoline",
    }
    payload.update(overrides)
    return payload


@pytest.fixture
def make_payload() -> Callable[..., dict[str, Any]]:
    """Build a valid vehicle payload; keyword arguments override fields."""
    return _payload


@pytest.fixture
def create_vehicle(client: TestClient) -> Callable[..., dict[str, Any]]:
    """POST a vehicle (valid unless overridden) and return the response JSON."""

    def _create(**overrides: Any) -> dict[str, Any]:
        response = client.post("/vehicle", json=_payload(**overrides))
        assert response.status_code == 201, response.text
        return response.json()

    return _create
