"""API tests for the Vigor Threshold: what a user's Grades compare Vigor against,
set per Portfolio and per Basket."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.auth.jwt import create_access_token
from asistrader.auth.password import hash_password
from asistrader.models.db import Basket, User, VigorThreshold

DEFAULT = {"base": "fixed_50", "margin": 0.0}


@pytest.fixture
def other_headers(db_session: Session) -> dict[str, str]:
    user = User(email="other@example.com", hashed_password=hash_password("password123"), is_active=True)
    db_session.add(user)
    db_session.commit()
    return {"Authorization": f"Bearer {create_access_token(user.id, user.email)}"}


def _portfolio(client: TestClient, headers: dict[str, str], name: str = "Broker A") -> int:
    response = client.post("/api/portfolios", json={"name": name, "currency": "EUR"}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["portfolio"]["id"]


def _personal_basket(client: TestClient, headers: dict[str, str], name: str = "My picks") -> int:
    response = client.post("/api/baskets", json={"name": name}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _curated_basket(db: Session) -> int:
    basket = Basket(kind="curated", name="Spain", slug="spain")
    db.add(basket)
    db.commit()
    return basket.id


@pytest.mark.parametrize("scope", ["portfolios", "baskets"])
def test_defaults_to_fixed_50_with_no_margin(
    client: TestClient, auth_headers: dict[str, str], scope: str
) -> None:
    scope_id = _portfolio(client, auth_headers) if scope == "portfolios" else _personal_basket(client, auth_headers)

    response = client.get(f"/api/{scope}/{scope_id}/vigor-threshold", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert response.json() == DEFAULT


@pytest.mark.parametrize("scope", ["portfolios", "baskets"])
def test_set_then_read_back_and_change(
    client: TestClient, auth_headers: dict[str, str], scope: str
) -> None:
    scope_id = _portfolio(client, auth_headers) if scope == "portfolios" else _personal_basket(client, auth_headers)
    url = f"/api/{scope}/{scope_id}/vigor-threshold"

    put = client.put(url, json={"base": "average", "margin": 5}, headers=auth_headers)
    assert put.status_code == 200, put.text
    assert put.json() == {"base": "average", "margin": 5.0}
    assert client.get(url, headers=auth_headers).json() == {"base": "average", "margin": 5.0}

    client.put(url, json={"base": "fixed_50", "margin": 2.5}, headers=auth_headers)
    assert client.get(url, headers=auth_headers).json() == {"base": "fixed_50", "margin": 2.5}


@pytest.mark.parametrize(
    "body",
    [
        {"base": "median", "margin": 0},
        {"base": "average", "margin": -1},
        {"base": "average", "margin": 51},
        {"base": "average"},
    ],
)
def test_rejects_an_invalid_threshold(
    client: TestClient, auth_headers: dict[str, str], body: dict
) -> None:
    portfolio_id = _portfolio(client, auth_headers)

    response = client.put(f"/api/portfolios/{portfolio_id}/vigor-threshold", json=body, headers=auth_headers)

    assert response.status_code == 422


def test_another_users_portfolio_is_not_found(
    client: TestClient, auth_headers: dict[str, str], other_headers: dict[str, str]
) -> None:
    portfolio_id = _portfolio(client, auth_headers)
    url = f"/api/portfolios/{portfolio_id}/vigor-threshold"

    assert client.get(url, headers=other_headers).status_code == 404
    assert client.put(url, json=DEFAULT, headers=other_headers).status_code == 404


def test_another_users_personal_basket_is_not_found(
    client: TestClient, auth_headers: dict[str, str], other_headers: dict[str, str]
) -> None:
    basket_id = _personal_basket(client, auth_headers)
    url = f"/api/baskets/{basket_id}/vigor-threshold"

    assert client.get(url, headers=other_headers).status_code == 404
    assert client.put(url, json=DEFAULT, headers=other_headers).status_code == 404


def test_each_user_keeps_their_own_threshold_for_a_curated_basket(
    client: TestClient,
    db_session: Session,
    auth_headers: dict[str, str],
    other_headers: dict[str, str],
) -> None:
    url = f"/api/baskets/{_curated_basket(db_session)}/vigor-threshold"

    assert client.put(url, json={"base": "average", "margin": 3}, headers=auth_headers).status_code == 200

    assert client.get(url, headers=auth_headers).json() == {"base": "average", "margin": 3.0}
    assert client.get(url, headers=other_headers).json() == DEFAULT


def test_unknown_scopes_are_not_found(client: TestClient, auth_headers: dict[str, str]) -> None:
    assert client.get("/api/portfolios/999/vigor-threshold", headers=auth_headers).status_code == 404
    assert client.get("/api/baskets/999/vigor-threshold", headers=auth_headers).status_code == 404


def test_deleting_the_portfolio_or_basket_deletes_its_thresholds(
    client: TestClient, db_session: Session, auth_headers: dict[str, str]
) -> None:
    portfolio_id = _portfolio(client, auth_headers)
    basket_id = _personal_basket(client, auth_headers)
    client.put(f"/api/portfolios/{portfolio_id}/vigor-threshold", json=DEFAULT, headers=auth_headers)
    client.put(f"/api/baskets/{basket_id}/vigor-threshold", json=DEFAULT, headers=auth_headers)
    assert db_session.query(VigorThreshold).count() == 2

    assert client.delete(f"/api/portfolios/{portfolio_id}", headers=auth_headers).status_code == 204
    assert client.delete(f"/api/baskets/{basket_id}", headers=auth_headers).status_code == 204

    db_session.expire_all()
    assert db_session.query(VigorThreshold).count() == 0
