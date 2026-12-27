from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import uuid

from app.core.security import create_access_token


def test_create_payment(authenticated_client):
    response = authenticated_client.post(
        "/payments/",
        headers={
            "Idempotency-Key": f"test-{uuid.uuid4().hex}",
        },
        json={
            "amount": "4002.50",
            "currency": "inr",
        },
    )

    assert response.status_code == 201

    data = response.json()

    assert Decimal(str(data["amount"])) == Decimal("4002.50")
    assert Decimal(str(data["refunded_amount"])) == Decimal("0.00")
    assert data["currency"] == "INR"
    assert data["status"] == "pending"


def test_retrieve_and_list_payments(client, test_user, other_user):
    user_token = create_access_token(subject=str(test_user.id))
    user_headers = {"Authorization": f"Bearer {user_token}"}
    key = f"list-test-{uuid.uuid4().hex}"

    create_response = client.post(
        "/payments/",
        headers={**user_headers, "Idempotency-Key": key},
        json={"amount": "250.25", "currency": "INR"},
    )
    assert create_response.status_code == 201
    created = create_response.json()

    get_response = client.get(
        f"/payments/{created['id']}",
        headers=user_headers,
    )
    assert get_response.status_code == 200
    assert get_response.json()["id"] == created["id"]

    list_response = client.get(
        "/payments/?status_filter=pending",
        headers=user_headers,
    )
    assert list_response.status_code == 200
    ids = [p["id"] for p in list_response.json()]
    assert created["id"] in ids

    # Cross-user authorization: another user cannot read this payment
    other_token = create_access_token(subject=str(other_user.id))
    forbidden_get = client.get(
        f"/payments/{created['id']}",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert forbidden_get.status_code == 404


def test_idempotency_same_request_returns_existing_payment(
    authenticated_client,
):
    idempotency_key = f"test-{uuid.uuid4().hex}"

    first_response = authenticated_client.post(
        "/payments/",
        headers={
            "Idempotency-Key": idempotency_key,
        },
        json={
            "amount": 4002,
            "currency": "INR",
        },
    )

    second_response = authenticated_client.post(
        "/payments/",
        headers={
            "Idempotency-Key": idempotency_key,
        },
        json={
            "amount": "4002.00",
            "currency": "INR",
        },
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 201

    assert first_response.json()["id"] == second_response.json()["id"]


def test_idempotency_different_parameters_returns_conflict(
    authenticated_client,
):
    idempotency_key = f"test-{uuid.uuid4().hex}"

    first_response = authenticated_client.post(
        "/payments/",
        headers={
            "Idempotency-Key": idempotency_key,
        },
        json={
            "amount": 4002,
            "currency": "INR",
        },
    )

    second_response = authenticated_client.post(
        "/payments/",
        headers={
            "Idempotency-Key": idempotency_key,
        },
        json={
            "amount": 4001,
            "currency": "INR",
        },
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409

    assert (
        second_response.json()["detail"]
        == "Idempotency key already used with different payment parameters."
    )


def test_idempotency_concurrent_requests_create_single_payment(
    client,
    test_user,
):
    token = create_access_token(subject=str(test_user.id))
    idempotency_key = f"concurrent-{uuid.uuid4().hex}"

    def send_request(_):
        return client.post(
            "/payments/",
            headers={
                "Authorization": f"Bearer {token}",
                "Idempotency-Key": idempotency_key,
            },
            json={"amount": "1500.00", "currency": "INR"},
        )

    with ThreadPoolExecutor(max_workers=5) as executor:
        responses = list(executor.map(send_request, range(5)))

    assert all(r.status_code == 201 for r in responses)
    payment_ids = {r.json()["id"] for r in responses}
    assert len(payment_ids) == 1


def test_safe_payment_passes_fraud_check(authenticated_client):
    response = authenticated_client.post(
        "/payments/",
        headers={
            "Idempotency-Key": f"fraud-test-{uuid.uuid4().hex}",
        },
        json={
            "amount": 5000,
            "currency": "INR",
        },
    )

    assert response.status_code == 201

    data = response.json()

    assert data["is_suspicious"] is False
    assert data["fraud_score"] == 0
    assert data["fraud_reasons"] is None


def test_high_amount_payment_is_flagged(authenticated_client):
    response = authenticated_client.post(
        "/payments/",
        headers={
            "Idempotency-Key": f"fraud-test-{uuid.uuid4().hex}",
        },
        json={
            "amount": 1000000000,
            "currency": "INR",
        },
    )

    assert response.status_code == 201

    data = response.json()

    assert data["is_suspicious"] is True
    assert data["fraud_score"] >= 50
    assert "high_amount" in data["fraud_reasons"]
    assert data["status"] == "failed"

    suspicious_list = authenticated_client.get("/payments/fraud/suspicious")
    assert suspicious_list.status_code == 200
    assert data["id"] in [p["id"] for p in suspicious_list.json()]


def test_rapid_repeated_payment_is_flagged(authenticated_client):
    for _ in range(3):
        response = authenticated_client.post(
            "/payments/",
            headers={
                "Idempotency-Key": f"fraud-test-{uuid.uuid4().hex}",
            },
            json={
                "amount": 5000,
                "currency": "INR",
            },
        )
        assert response.status_code == 201

    response = authenticated_client.post(
        "/payments/",
        headers={
            "Idempotency-Key": f"fraud-test-{uuid.uuid4().hex}",
        },
        json={
            "amount": 5000,
            "currency": "INR",
        },
    )

    assert response.status_code == 201

    data = response.json()

    assert data["is_suspicious"] is False
    assert data["fraud_score"] == 30
    assert "rapid_repeated_payments" in data["fraud_reasons"]
    assert data["status"] == "pending"
