# Vehicle Service

A REST service providing CRUD access to **Vehicle** records stored in a relational
database. Vehicles are identified by their **VIN**, which is unique and
**case-insensitive**.

**Stack:** Python 3.11+ · FastAPI · SQLAlchemy 2 · Pydantic 2 · SQLite (PostgreSQL optional) · pytest

---

## Running it

### macOS / Linux

Requirements: Python 3.11+ and `make`.

```bash
make install   # create .venv and install the app with its dev dependencies
make test      # run the test suite
make run       # serve the API on http://localhost:8000
```

Without `make`:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
uvicorn app.main:create_app --factory --reload
```

### Windows (PowerShell)

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
uvicorn app.main:create_app --factory --reload
```

### Trying the API

Open **http://localhost:8000/docs** for interactive Swagger docs, or use curl:

```bash
curl -i -X POST localhost:8000/vehicle -H 'Content-Type: application/json' -d '{
  "vin": "1HGCM82633A004352", "manufacturer_name": "Honda",
  "description": "Blue sedan, one owner", "horse_power": 240, "model_name": "Accord",
  "model_year": 2003, "purchase_price": "18999.99", "fuel_type": "Gasoline"}'

curl localhost:8000/vehicle
curl localhost:8000/vehicle/1hgcm82633a004352      # lookups are case-insensitive
```

### Database

By default the app uses a SQLite file, `./vehicles.db`, which is created on first start.
To use another database, set `DATABASE_URL` to a SQLAlchemy URL.

An optional PostgreSQL setup is included (requires Docker):

```bash
make up              # API + PostgreSQL 16 in Docker, on http://localhost:8000
make test-postgres   # run the test suite against a separate, disposable PostgreSQL
make down            # stop everything
```

- **The app database (`db`)** keeps its data in a Docker volume. It isn't published to a
  host port; only the API container can reach it.
- **The test database (`test-db`)** is a separate PostgreSQL server with its own
  `vehicles_test` role, on host port 5434. Its data lives in memory only, and it starts
  only for `make test-postgres`. Because the tests delete data, they also refuse to run
  against any non-SQLite database whose name doesn't end in `_test`.
- If something else on your machine already uses port 8000, stop it before `make up`,
  or change the API's port mapping in `docker-compose.yml`.

The image also runs on its own, using SQLite inside the container (data is lost when
the container is removed):

```bash
docker build -t vehicle-service . && docker run -p 8000:8000 vehicle-service
```

---

## API

| Method   | Path              | Success          | Errors              |
|----------|-------------------|------------------|---------------------|
| `GET`    | `/vehicle`        | `200` + array    |                     |
| `POST`   | `/vehicle`        | `201` + vehicle  | `400`, `409`, `422` |
| `GET`    | `/vehicle/{vin}`  | `200` + vehicle  | `404`               |
| `PUT`    | `/vehicle/{vin}`  | `200` + vehicle  | `400`, `404`, `422` |
| `DELETE` | `/vehicle/{vin}`  | `204`, no body   | `404`               |
| `GET`    | `/health`         | `200`            |                     |

`POST` also sets a `Location: /vehicle/{vin}` header. The OpenAPI spec is at `/openapi.json`.

### Vehicle representation

```json
{
  "vin": "1HGCM82633A004352",
  "manufacturer_name": "Honda",
  "description": "Blue sedan, one owner",
  "horse_power": 240,
  "model_name": "Accord",
  "model_year": 2003,
  "purchase_price": "18999.99",
  "fuel_type": "Gasoline",
  "id": 1
}
```

`id` is assigned by the server and appears only in responses. **Every other field is
required and must not be null.**

| Field               | Type    | Rules                                                                  |
|---------------------|---------|------------------------------------------------------------------------|
| `vin`               | string  | 1–17 letters/digits. Trimmed and upper-cased. Unique, ignoring case.   |
| `manufacturer_name` | string  | Non-blank, ≤ 100 chars, trimmed                                        |
| `description`       | string  | Non-blank, ≤ 1000 chars, trimmed                                       |
| `horse_power`       | integer | 1 to 20,000                                                            |
| `model_name`        | string  | Non-blank, ≤ 100 chars, trimmed                                        |
| `model_year`        | integer | 1886 to (current year + 1)                                             |
| `purchase_price`    | decimal | 0 to 9999999999.99, at most 2 decimal places. See below.               |
| `fuel_type`         | string  | Non-blank, ≤ 50 chars, trimmed                                         |

Types are strict: `"240"` and `240.0` are not integers, and `true` is not a number.
Unknown fields are ignored, so a vehicle returned by `GET` can be edited and sent back
as a `PUT` body.

### Purchase price contract

- **Request:** a JSON number (`18999.99`) or a numeric string (`"18999.99"`). Numbers
  are read exactly as written, never through a float, so `1.0000000000000001` is
  rejected (`422`) rather than silently rounded to `1.00`.
- **Response:** always a **string with exactly two decimal places**, e.g. `"18999.99"`,
  `"0.10"`, `"15500.00"`. A string is used because JSON parsers commonly read numbers
  as binary floats, which cannot represent most cent values exactly.

### Errors

Every error has the same JSON shape:

```json
{
  "status": 422,
  "error": "Unprocessable Entity",
  "message": "The request entity failed validation.",
  "details": [
    { "field": "horse_power", "message": "Input should be a valid integer" },
    { "field": "model_year",  "message": "Input should be greater than or equal to 1886" }
  ]
}
```

`details` lists **every** problem found, not just the first. `field` is `null` when the
problem is the request body as a whole.

| Status | When                                                                                     |
|--------|------------------------------------------------------------------------------------------|
| `400`  | The body can't be read as a JSON object: malformed JSON (including the non-standard literals `NaN`, `Infinity`, `-Infinity`), an empty body, a JSON value that isn't an object (array, string, `null`), or a non-JSON content type. |
| `422`  | The body is a JSON object, but a field is missing, null, the wrong type or out of range; or a `PUT` body's `vin` doesn't match the URL. |
| `404`  | No vehicle has that VIN (or the route doesn't exist).                                      |
| `409`  | `POST` with a VIN that already exists, compared case-insensitively.                       |
| `405`  | Unsupported method on a route.                                                            |
| `500`  | Unexpected server error. Details are logged, never returned to the client.               |

---

## Design decisions

These are the places where the assignment left room for interpretation.

- **Surrogate `id` plus VIN.** The assignment says the system *assigns* a unique
  identifier, but URLs identify vehicles by VIN. So the table has an auto-increment `id`
  primary key, and `vin` is a unique business key. The API addresses vehicles by VIN.
- **Case-insensitive VIN, enforced by the database.** VINs are trimmed and upper-cased on
  the way in, and the table has a **unique index on `upper(vin)`**. Uniqueness therefore
  holds even when two `POST`s race, and for rows written outside the service.
  `create_vehicle` relies on that index instead of checking first, since a
  check-then-insert has a race window. When an insert fails, the code confirms that the
  VIN really exists before returning `409`. Any other integrity error is re-raised and
  becomes a `500`, so it is never misreported as a duplicate.
- **Relaxed VIN format.** Modern VINs are exactly 17 characters and exclude `I`, `O`,
  `Q`, but pre-1981 vehicles used shorter formats. The service accepts 1–17 letters and
  digits. To tighten this, change the `Vin` type in `app/schemas.py`.
- **`PUT` is full replacement and cannot change the VIN.** A body VIN that differs from
  the URL VIN returns `422`. `PUT` on an unknown VIN returns `404`; there is no upsert,
  because the assignment describes `PUT` as updating an *existing* vehicle.
- **Duplicate VIN on `POST` returns `409 Conflict`.** The request is valid on its own; it
  conflicts with the current state of the database.
- **400 vs 422.** If the body is not a JSON object, there is no vehicle to validate, so
  the response is `400`. Problems with individual fields are `422`. The mapping is in
  `handle_request_validation_error` in `app/errors.py`.
- **Strict JSON.** Python's `json` module accepts `NaN`, `Infinity` and `-Infinity`, but
  RFC 8259 does not allow them, so they are rejected as malformed JSON (`400`).
  `StrictJSONRoute` in `app/routes.py` does this. The *string* `"NaN"`, and a huge
  number such as `1e999`, are valid JSON, so as a price they are field errors (`422`).
  The same parser reads decimal numbers as `Decimal` instead of `float`, so validation
  sees exactly the digits the client sent.
- **Money is stored as integer cents.** `purchase_price` is validated as a `Decimal` with
  at most 2 decimal places, converted to whole cents (`int(price * 100)`), and stored in
  a `BIGINT` column, `purchase_price_cents`. On the way out it is converted back
  (`Decimal(cents) / 100`, rounded to 2 places). Binary floats can't represent values
  like `0.10` exactly. Integers are exact, sort and compare correctly, and behave the
  same in every database; SQLite, for example, has no true fixed-point decimal type.
  `BIGINT` is needed because the maximum price, 999,999,999,999 cents, exceeds a 32-bit
  integer. The cents column is internal: the API only ever exposes `purchase_price`.
- **Error responses never echo raw input**, to avoid reflecting large or sensitive
  payloads back to the caller.

---

## Project layout

```
app/
  main.py        App factory: database engine, session factory, routes, error handlers
  database.py    Engine setup and the per-request session dependency
  models.py      `vehicle` table (with the case-insensitive unique index) and cents conversion
  schemas.py     Pydantic request/response models: all validation rules live here
  repository.py  All database queries
  routes.py      HTTP endpoints, plus strict JSON parsing
  errors.py      Domain exceptions and the handlers that render the JSON error shape
tests/
  conftest.py      Fixtures: a fresh app and empty database for every test
  test_schemas.py  Unit tests: validation rules and money conversion
  test_api.py      Component tests: every endpoint through HTTP against a real database
```

A request flows **routes → schemas (validation) → repository (SQL) → models**. Errors
are raised as exceptions anywhere in that chain, and `errors.py` turns them into responses.

## Testing

```bash
make test                        # in-memory SQLite (or: pytest)
make test-postgres               # the same suite against PostgreSQL in Docker
pytest -k price                  # run a subset
make lint                        # ruff lint + format check
```

The suite covers every endpoint and success status; the 400/422 boundary (malformed
JSON, `NaN`/`Infinity`, non-objects, and missing, null, wrong-typed and out-of-range
fields); case-insensitive lookup and uniqueness, including at the database level;
exact money round-trips and integer storage; and the shape of every error response.

## Maintaining and extending

**Adding a field:**
1. Add a column to `Vehicle` in `app/models.py`.
2. Add the field and its validation rules to `VehicleBase` in `app/schemas.py`.
3. Copy it across in `_copy_attributes` in `app/repository.py`.
4. Add it to the test payload in `tests/conftest.py`, and add validation cases to
   `tests/test_schemas.py`.

**Schema changes.** At startup the app runs `create_all`, which creates missing tables
but **never alters an existing one**. After changing a column, reset your development
database (the data is disposable):

```bash
make reset-db              # or: rm vehicles.db
docker compose down -v     # if you used the PostgreSQL setup
```

Before the service holds data worth keeping, add a migration tool such as
[Alembic](https://alembic.sqlalchemy.org/) and replace `create_all` with migrations.

## Known limitations and next steps

- `GET /vehicle` returns every row; add pagination and filtering before the table grows.
- No migrations yet (see above).
- Concurrent `PUT`s are last-write-wins; `ETag`/`If-Match` would prevent lost updates.
- No authentication, rate limiting or metrics.
- `fuel_type` is free text; make it an enum if the business has a fixed list.
