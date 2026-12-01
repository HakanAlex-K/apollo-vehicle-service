# Unix / macOS shortcuts. On Windows, see "Windows" in the README.
VENV = .venv
BIN = $(VENV)/bin
# The disposable test-db container from docker-compose.yml, never the app database.
PG_TEST_URL = postgresql+psycopg://vehicles_test:vehicles_test@localhost:5434/vehicles_test

.PHONY: install run test test-postgres lint format up down reset-db clean

install:
	python3 -m venv $(VENV)
	$(BIN)/pip install -e ".[dev]"

run:
	$(BIN)/uvicorn app.main:create_app --factory --reload

test:
	$(BIN)/pytest

test-postgres:
	docker compose --profile test up -d --wait test-db
	TEST_DATABASE_URL=$(PG_TEST_URL) $(BIN)/pytest

lint:
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

format:
	$(BIN)/ruff format .
	$(BIN)/ruff check --fix .

up:
	docker compose up --build

down:
	docker compose --profile test down

reset-db:
	rm -f vehicles.db

clean: reset-db
	rm -rf $(VENV) .pytest_cache .ruff_cache *.egg-info
