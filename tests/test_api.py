"""Component tests: the full HTTP stack against a real database."""

import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import repository
from app.models import Vehicle
from app.schemas import VehicleIn

Payload = Callable[..., dict[str, Any]]

ERROR_KEYS = {"status", "error", "message", "details"}


def assert_error(response: Any, status: int) -> dict[str, Any]:
    """Assert the response is the service's standard JSON error with this status."""
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert set(body) == ERROR_KEYS
    assert body["status"] == status
    return body


def detail_fields(body: dict[str, Any]) -> set[str | None]:
    return {d["field"] for d in body["details"]}


# --- GET /vehicle ------------------------------------------------------------


def test_list_is_empty_initially(client: TestClient) -> None:
    response = client.get("/vehicle")
    assert response.status_code == 200
    assert response.json() == []


def test_list_returns_all_vehicles_in_creation_order(
    client: TestClient, create_vehicle: Payload
) -> None:
    first = create_vehicle(vin="AAA111")
    second = create_vehicle(vin="BBB222")
    response = client.get("/vehicle")
    assert response.status_code == 200
    assert response.json() == [first, second]


# --- POST /vehicle -----------------------------------------------------------


def test_create_returns_201_with_assigned_id(client: TestClient, make_payload: Payload) -> None:
    payload = make_payload()
    response = client.post("/vehicle", json=payload)

    assert response.status_code == 201
    body = response.json()
    assert isinstance(body.pop("id"), int)
    assert body == payload
    assert response.headers["location"] == f"/vehicle/{payload['vin']}"


def test_create_assigns_distinct_ids(create_vehicle: Payload) -> None:
    assert create_vehicle(vin="AAA111")["id"] != create_vehicle(vin="BBB222")["id"]


def test_create_normalizes_vin_to_upper_case(create_vehicle: Payload) -> None:
    assert create_vehicle(vin="1hgcm82633a004352")["vin"] == "1HGCM82633A004352"


@pytest.mark.parametrize(
    "duplicate", ["1HGCM82633A004352", "1hgcm82633a004352", "1HgCm82633A004352"]
)
def test_create_rejects_duplicate_vin_case_insensitively(
    client: TestClient, create_vehicle: Payload, make_payload: Payload, duplicate: str
) -> None:
    create_vehicle(vin="1HGCM82633A004352")
    body = assert_error(client.post("/vehicle", json=make_payload(vin=duplicate)), 409)
    assert detail_fields(body) == {"vin"}
    assert len(client.get("/vehicle").json()) == 1


# --- Money -------------------------------------------------------------------
# Stored as integer cents; returned as a decimal string with two decimal places.

PRICES = [
    # (sent in the request, returned by the API, stored in the database)
    (0, "0.00", 0),
    ("0.01", "0.01", 1),
    (0.01, "0.01", 1),
    ("0.10", "0.10", 10),
    (0.1, "0.10", 10),
    (18999, "18999.00", 1899900),
    ("1234567890.07", "1234567890.07", 123456789007),
    (1234567890.07, "1234567890.07", 123456789007),
    ("9999999999.99", "9999999999.99", 999999999999),
    (9999999999.99, "9999999999.99", 999999999999),
]


def stored_cents(app: FastAPI, vin: str) -> Any:
    """Read the raw column value, bypassing the ORM's conversion."""
    with app.state.engine.connect() as conn:
        return conn.execute(
            text("SELECT purchase_price_cents FROM vehicle WHERE vin = :vin"), {"vin": vin}
        ).scalar_one()


@pytest.mark.parametrize(("sent", "returned", "cents"), PRICES)
def test_price_round_trips_exactly_through_post_and_get(
    app: FastAPI, client: TestClient, create_vehicle: Payload, sent: Any, returned: str, cents: int
) -> None:
    created = create_vehicle(purchase_price=sent)

    assert created["purchase_price"] == returned
    assert client.get(f"/vehicle/{created['vin']}").json()["purchase_price"] == returned
    assert client.get("/vehicle").json()[0]["purchase_price"] == returned
    assert stored_cents(app, created["vin"]) == cents


@pytest.mark.parametrize(("sent", "returned", "cents"), PRICES)
def test_price_round_trips_exactly_through_put(
    app: FastAPI,
    client: TestClient,
    create_vehicle: Payload,
    make_payload: Payload,
    sent: Any,
    returned: str,
    cents: int,
) -> None:
    created = create_vehicle(purchase_price="5.55")

    response = client.put(f"/vehicle/{created['vin']}", json=make_payload(purchase_price=sent))

    assert response.json()["purchase_price"] == returned
    assert client.get(f"/vehicle/{created['vin']}").json()["purchase_price"] == returned
    assert stored_cents(app, created["vin"]) == cents


def test_price_is_stored_as_an_integer(app: FastAPI, create_vehicle: Payload) -> None:
    created = create_vehicle(purchase_price="18999.99")
    assert type(stored_cents(app, created["vin"])) is int


def test_cents_column_is_not_exposed(create_vehicle: Payload) -> None:
    assert "purchase_price_cents" not in create_vehicle()


@pytest.mark.parametrize(
    "price",
    [
        "0.001",  # more than 2 decimal places
        1.999,
        "-0.01",  # negative
        -1,
        "10000000000.00",  # above the 9999999999.99 maximum
        10_000_000_000,
        "abc",
        "",
        True,
    ],
)
def test_invalid_price_returns_422_and_stores_nothing(
    client: TestClient, make_payload: Payload, price: Any
) -> None:
    body = assert_error(client.post("/vehicle", json=make_payload(purchase_price=price)), 422)
    assert detail_fields(body) == {"purchase_price"}
    assert client.get("/vehicle").json() == []


def test_invalid_price_on_put_leaves_vehicle_unchanged(
    client: TestClient, create_vehicle: Payload, make_payload: Payload
) -> None:
    created = create_vehicle()
    body = assert_error(
        client.put(f"/vehicle/{created['vin']}", json=make_payload(purchase_price="1.005")), 422
    )
    assert detail_fields(body) == {"purchase_price"}
    assert client.get(f"/vehicle/{created['vin']}").json() == created


def raw_body_with_price(make_payload: Payload, number: str) -> str:
    """A JSON body whose price is the bare number literal given, exactly as written.

    Needed because json=... would first turn the number into a Python float.
    """
    return json.dumps(make_payload(purchase_price="PRICE")).replace('"PRICE"', number)


# A float would round each of these to a valid 2-decimal price.
OVER_PRECISE_NUMBERS = ["0.10000000000000001", "1.0000000000000001", "9999999999.9900001"]


@pytest.mark.parametrize("number", OVER_PRECISE_NUMBERS)
def test_over_precise_json_number_is_rejected_on_post(
    client: TestClient, make_payload: Payload, number: str
) -> None:
    raw = raw_body_with_price(make_payload, number)
    response = client.post("/vehicle", content=raw, headers={"content-type": "application/json"})
    assert detail_fields(assert_error(response, 422)) == {"purchase_price"}
    assert client.get("/vehicle").json() == []


@pytest.mark.parametrize("number", OVER_PRECISE_NUMBERS)
def test_over_precise_json_number_is_rejected_on_put(
    client: TestClient, create_vehicle: Payload, make_payload: Payload, number: str
) -> None:
    created = create_vehicle()
    raw = raw_body_with_price(make_payload, number)
    response = client.put(
        f"/vehicle/{created['vin']}", content=raw, headers={"content-type": "application/json"}
    )
    assert detail_fields(assert_error(response, 422)) == {"purchase_price"}
    assert client.get(f"/vehicle/{created['vin']}").json() == created


@pytest.mark.parametrize(
    ("number", "returned"),
    [("18999.99", "18999.99"), ("18999.990", "18999.99"), ("1.5e2", "150.00"), ("0.0", "0.00")],
)
def test_exact_json_numbers_are_accepted(
    client: TestClient, make_payload: Payload, number: str, returned: str
) -> None:
    # Trailing zeros and exponents are fine: the value is still exact to the cent.
    raw = raw_body_with_price(make_payload, number)
    response = client.post("/vehicle", content=raw, headers={"content-type": "application/json"})
    assert response.status_code == 201, response.text
    assert response.json()["purchase_price"] == returned


# --- GET /vehicle/{vin} ------------------------------------------------------


def test_get_returns_the_vehicle(client: TestClient, create_vehicle: Payload) -> None:
    created = create_vehicle()
    response = client.get(f"/vehicle/{created['vin']}")
    assert response.status_code == 200
    assert response.json() == created


@pytest.mark.parametrize("vin", ["1hgcm82633a004352", "1HgCm82633A004352"])
def test_get_is_case_insensitive(client: TestClient, create_vehicle: Payload, vin: str) -> None:
    created = create_vehicle(vin="1HGCM82633A004352")
    assert client.get(f"/vehicle/{vin}").json() == created


def test_get_unknown_vin_returns_404(client: TestClient) -> None:
    body = assert_error(client.get("/vehicle/NOPE123"), 404)
    assert "NOPE123" in body["message"]


# --- PUT /vehicle/{vin} ------------------------------------------------------


def test_update_replaces_attributes(
    client: TestClient, create_vehicle: Payload, make_payload: Payload
) -> None:
    created = create_vehicle()
    update = make_payload(description="Repainted red", horse_power=260, purchase_price="15500.00")

    response = client.put(f"/vehicle/{created['vin']}", json=update)

    assert response.status_code == 200
    assert response.json() == {**update, "id": created["id"]}
    assert client.get(f"/vehicle/{created['vin']}").json() == response.json()


def test_update_accepts_a_body_echoed_from_get(client: TestClient, create_vehicle: Payload) -> None:
    created = create_vehicle()
    fetched = client.get(f"/vehicle/{created['vin']}").json()  # includes "id"
    fetched["model_name"] = "Accord EX"

    response = client.put(f"/vehicle/{created['vin']}", json=fetched)

    assert response.status_code == 200
    assert response.json() == fetched


def test_update_ignores_id_in_body(client: TestClient, create_vehicle: Payload) -> None:
    created = create_vehicle()
    response = client.put(f"/vehicle/{created['vin']}", json={**created, "id": 999})
    assert response.json()["id"] == created["id"]


def test_update_is_case_insensitive_on_vin(
    client: TestClient, create_vehicle: Payload, make_payload: Payload
) -> None:
    create_vehicle(vin="1HGCM82633A004352")
    response = client.put(
        "/vehicle/1hgcm82633a004352", json=make_payload(vin="1hGcM82633a004352", horse_power=1)
    )
    assert response.status_code == 200
    assert response.json()["horse_power"] == 1


def test_update_rejects_vin_mismatch(
    client: TestClient, create_vehicle: Payload, make_payload: Payload
) -> None:
    created = create_vehicle()
    body = assert_error(
        client.put(f"/vehicle/{created['vin']}", json=make_payload(vin="DIFFERENT1")), 422
    )
    assert detail_fields(body) == {"vin"}
    assert client.get(f"/vehicle/{created['vin']}").json() == created


def test_update_unknown_vin_returns_404(client: TestClient, make_payload: Payload) -> None:
    assert_error(client.put("/vehicle/NOPE123", json=make_payload(vin="NOPE123")), 404)


def test_update_requires_full_representation(client: TestClient, create_vehicle: Payload) -> None:
    created = create_vehicle()
    body = assert_error(
        client.put(f"/vehicle/{created['vin']}", json={"vin": created["vin"], "horse_power": 1}),
        422,
    )
    assert detail_fields(body) == {
        "manufacturer_name", "description", "model_name", "model_year", "purchase_price",
        "fuel_type",
    }  # fmt: skip


# --- DELETE /vehicle/{vin} ---------------------------------------------------


def test_delete_returns_204_and_removes_vehicle(
    client: TestClient, create_vehicle: Payload
) -> None:
    created = create_vehicle()

    response = client.delete(f"/vehicle/{created['vin'].lower()}")

    assert response.status_code == 204
    assert response.content == b""
    assert_error(client.get(f"/vehicle/{created['vin']}"), 404)
    assert client.get("/vehicle").json() == []


def test_delete_unknown_vin_returns_404(client: TestClient) -> None:
    assert_error(client.delete("/vehicle/NOPE123"), 404)


def test_vin_can_be_reused_after_delete(client: TestClient, create_vehicle: Payload) -> None:
    created = create_vehicle()
    client.delete(f"/vehicle/{created['vin']}")
    assert create_vehicle()["vin"] == created["vin"]


# --- 400: body is not a JSON vehicle -----------------------------------------

UNPARSEABLE_BODIES = {
    "malformed JSON": {
        "content": b'{"vin": "ABC",',
        "headers": {"content-type": "application/json"},
    },
    "trailing garbage": {"content": b"{} xyz", "headers": {"content-type": "application/json"}},
    "JSON array": {"json": [1, 2, 3]},
    "JSON string": {"json": "a vehicle"},
    "JSON number": {"json": 42},
    "JSON null": {"content": b"null", "headers": {"content-type": "application/json"}},
    "empty body": {"content": b"", "headers": {"content-type": "application/json"}},
    "no body": {},
    "non-JSON content type": {
        "content": b"vin=ABC&horse_power=1",
        "headers": {"content-type": "application/x-www-form-urlencoded"},
    },
}


@pytest.mark.parametrize("kwargs", UNPARSEABLE_BODIES.values(), ids=UNPARSEABLE_BODIES.keys())
def test_post_unparseable_body_returns_400(client: TestClient, kwargs: dict[str, Any]) -> None:
    body = assert_error(client.post("/vehicle", **kwargs), 400)
    assert body["details"], "400 responses should explain what was wrong"
    assert client.get("/vehicle").json() == []


# Python's json module reads these bare literals, but they are not valid JSON.
# json.dumps writes them for non-finite floats, which makes these bodies easy to build.
NON_STANDARD_CONSTANTS = {"NaN": float("nan"), "Infinity": float("inf"), "-Infinity": -float("inf")}


@pytest.mark.parametrize("constant", NON_STANDARD_CONSTANTS)
def test_post_non_standard_json_constant_returns_400(
    client: TestClient, make_payload: Payload, constant: str
) -> None:
    raw = json.dumps(make_payload(purchase_price=NON_STANDARD_CONSTANTS[constant]))
    assert f": {constant}" in raw  # the body really contains the bare literal

    response = client.post("/vehicle", content=raw, headers={"content-type": "application/json"})

    body = assert_error(response, 400)
    assert body["details"] == [
        {"field": None, "message": f"JSON decode error: {constant} is not valid JSON"}
    ]
    assert client.get("/vehicle").json() == []


@pytest.mark.parametrize("constant", NON_STANDARD_CONSTANTS)
def test_put_non_standard_json_constant_returns_400(
    client: TestClient, create_vehicle: Payload, make_payload: Payload, constant: str
) -> None:
    created = create_vehicle()
    raw = json.dumps(make_payload(horse_power=NON_STANDARD_CONSTANTS[constant]))

    response = client.put(
        f"/vehicle/{created['vin']}", content=raw, headers={"content-type": "application/json"}
    )

    body = assert_error(response, 400)
    assert detail_fields(body) == {None}
    assert constant in body["details"][0]["message"]
    assert client.get(f"/vehicle/{created['vin']}").json() == created


def test_constant_names_inside_strings_are_ordinary_json(
    client: TestClient, make_payload: Payload
) -> None:
    # Valid JSON: as text these are fine, and as a price they are a 422, not a 400.
    assert client.post("/vehicle", json=make_payload(description="NaN Infinity")).status_code == 201
    body = assert_error(
        client.post("/vehicle", json=make_payload(vin="OTHER1", purchase_price="NaN")), 422
    )
    assert detail_fields(body) == {"purchase_price"}


def test_huge_exponent_is_valid_json_so_returns_422(
    client: TestClient, make_payload: Payload
) -> None:
    # 1e999 is a valid JSON number, just far too large, so it is a field
    # error, unlike the bare literal Infinity.
    raw = raw_body_with_price(make_payload, "1e999")
    response = client.post("/vehicle", content=raw, headers={"content-type": "application/json"})
    assert detail_fields(assert_error(response, 422)) == {"purchase_price"}


def test_malformed_json_error_is_not_attributed_to_a_field(client: TestClient) -> None:
    response = client.post(
        "/vehicle", content=b'{"vin": oops}', headers={"content-type": "application/json"}
    )
    body = assert_error(response, 400)
    assert body["details"] == [{"field": None, "message": "JSON decode error: Expecting value"}]


@pytest.mark.parametrize("kwargs", UNPARSEABLE_BODIES.values(), ids=UNPARSEABLE_BODIES.keys())
def test_put_unparseable_body_returns_400(
    client: TestClient, create_vehicle: Payload, kwargs: dict[str, Any]
) -> None:
    created = create_vehicle()
    assert_error(client.put(f"/vehicle/{created['vin']}", **kwargs), 400)
    assert client.get(f"/vehicle/{created['vin']}").json() == created


# --- 422: parseable but invalid vehicle --------------------------------------


def test_post_empty_object_lists_every_missing_field(client: TestClient) -> None:
    body = assert_error(client.post("/vehicle", json={}), 422)
    assert detail_fields(body) == {
        "vin", "manufacturer_name", "description", "horse_power", "model_name", "model_year",
        "purchase_price", "fuel_type",
    }  # fmt: skip


@pytest.mark.parametrize(
    ("overrides", "bad_field"),
    [
        ({"vin": None}, "vin"),
        ({"vin": "NOT-VALID!"}, "vin"),
        ({"manufacturer_name": ""}, "manufacturer_name"),
        ({"horse_power": "240"}, "horse_power"),
        ({"horse_power": 240.0}, "horse_power"),  # sent as the JSON number 240.0
        ({"horse_power": -1}, "horse_power"),
        ({"model_year": 1066}, "model_year"),
        ({"purchase_price": "twelve"}, "purchase_price"),
        ({"purchase_price": 1.999}, "purchase_price"),
        ({"fuel_type": None}, "fuel_type"),
    ],
)
def test_post_invalid_attribute_returns_422(
    client: TestClient, make_payload: Payload, overrides: dict[str, Any], bad_field: str
) -> None:
    body = assert_error(client.post("/vehicle", json=make_payload(**overrides)), 422)
    assert detail_fields(body) == {bad_field}
    assert all(d["message"] for d in body["details"])
    assert client.get("/vehicle").json() == []


def test_put_invalid_attribute_returns_422(
    client: TestClient, create_vehicle: Payload, make_payload: Payload
) -> None:
    created = create_vehicle()
    body = assert_error(
        client.put(f"/vehicle/{created['vin']}", json=make_payload(model_year="new")), 422
    )
    assert detail_fields(body) == {"model_year"}
    assert client.get(f"/vehicle/{created['vin']}").json() == created


def test_error_does_not_echo_raw_input(client: TestClient, make_payload: Payload) -> None:
    secret = "do-not-reflect-me"
    response = client.post("/vehicle", json=make_payload(horse_power=secret))
    assert secret not in response.text


# --- Framework errors use the same JSON shape --------------------------------


def test_unknown_route_returns_json_404(client: TestClient) -> None:
    assert_error(client.get("/vehicles"), 404)


def test_unsupported_method_returns_json_405(client: TestClient) -> None:
    response = client.patch("/vehicle/ABC123", json={})
    assert_error(response, 405)
    assert "allow" in response.headers


def test_health(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


# --- Database constraint -----------------------------------------------------


def test_database_enforces_case_insensitive_unique_vin(app: FastAPI, client: TestClient) -> None:
    """The unique index holds even for writes that bypass the API's normalization."""
    fields = {
        "manufacturer_name": "Honda", "description": "d", "horse_power": 1, "model_name": "m",
        "model_year": 2000, "purchase_price_cents": 100, "fuel_type": "Gas",
    }  # fmt: skip
    with app.state.session_factory() as session:
        session.add(Vehicle(vin="abc123", **fields))
        session.commit()
        session.add(Vehicle(vin="ABC123", **fields))
        with pytest.raises(IntegrityError):
            session.commit()


def test_unrelated_integrity_error_is_not_reported_as_duplicate(
    app: FastAPI, client: TestClient, make_payload: Payload
) -> None:
    # model_construct skips validation, so we can force a NOT NULL violation
    # that has nothing to do with the VIN.
    fields = make_payload(manufacturer_name=None, purchase_price=Decimal("1.00"))
    data = VehicleIn.model_construct(**fields)
    with app.state.session_factory() as session:
        with pytest.raises(IntegrityError):
            repository.create_vehicle(session, data)
        # The failed transaction was rolled back, so the session is still usable.
        assert repository.list_vehicles(session) == []
