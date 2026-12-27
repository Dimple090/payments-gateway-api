from decimal import Decimal
import uuid

from app.models.payment import Payment


def create_payment(authenticated_client, amount="5000.00"):
    response = authenticated_client.post(
        "/payments/",
        headers={
            "Idempotency-Key": f"refund-test-{uuid.uuid4().hex}",
        },
        json={
            "amount": amount,
            "currency": "INR",
        },
    )

    assert response.status_code == 201
    return response.json()


def set_payment_status(db_session, payment_id, status_value):
    payment = db_session.get(Payment, payment_id)
    payment.status = status_value
    db_session.commit()


def test_partial_refund(authenticated_client, db_session):
    payment = create_payment(authenticated_client, amount="5000.50")
    set_payment_status(db_session, payment["id"], "succeeded")

    response = authenticated_client.post(
        f"/payments/{payment['id']}/refund",
        json={"amount": "1000.25"},
    )

    assert response.status_code == 200
    data = response.json()
    assert Decimal(str(data["refunded_amount"])) == Decimal("1000.25")
    assert data["status"] == "partially_refunded"


def test_multiple_partial_refunds_and_history(authenticated_client, db_session):
    payment = create_payment(authenticated_client)
    set_payment_status(db_session, payment["id"], "succeeded")

    first_response = authenticated_client.post(
        f"/payments/{payment['id']}/refund",
        json={"amount": "1000.00"},
    )
    second_response = authenticated_client.post(
        f"/payments/{payment['id']}/refund",
        json={"amount": "2000.00"},
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200

    data = second_response.json()
    assert Decimal(str(data["refunded_amount"])) == Decimal("3000.00")
    assert data["status"] == "partially_refunded"

    history_response = authenticated_client.get(
        f"/payments/{payment['id']}/refunds"
    )
    assert history_response.status_code == 200
    history = history_response.json()
    assert len(history) == 2
    assert Decimal(str(history[0]["amount"])) == Decimal("1000.00")
    assert Decimal(str(history[1]["amount"])) == Decimal("2000.00")


def test_full_refund_after_partial_refund(authenticated_client, db_session):
    payment = create_payment(authenticated_client)
    set_payment_status(db_session, payment["id"], "succeeded")

    first_response = authenticated_client.post(
        f"/payments/{payment['id']}/refund",
        json={"amount": "1000.00"},
    )
    assert first_response.status_code == 200

    second_response = authenticated_client.post(
        f"/payments/{payment['id']}/refund",
        json={"amount": "4000.00"},
    )
    assert second_response.status_code == 200

    data = second_response.json()
    assert Decimal(str(data["refunded_amount"])) == Decimal("5000.00")
    assert data["status"] == "refunded"


def test_over_refund_is_rejected(authenticated_client, db_session):
    payment = create_payment(authenticated_client)
    set_payment_status(db_session, payment["id"], "succeeded")

    response = authenticated_client.post(
        f"/payments/{payment['id']}/refund",
        json={"amount": "5000.01"},
    )

    assert response.status_code == 400
    assert "exceeds the remaining refundable amount" in (
        response.json()["detail"]
    )


def test_refund_of_failed_payment_is_rejected(authenticated_client, db_session):
    payment = create_payment(authenticated_client)
    set_payment_status(db_session, payment["id"], "failed")

    response = authenticated_client.post(
        f"/payments/{payment['id']}/refund",
        json={"amount": "1000.00"},
    )

    assert response.status_code == 400
    assert (
        response.json()["detail"]
        == "Only refundable payments can be refunded."
    )


def test_pending_payment_cannot_be_refunded(authenticated_client):
    payment = create_payment(authenticated_client)

    response = authenticated_client.post(
        f"/payments/{payment['id']}/refund",
        json={"amount": "1000.00"},
    )

    assert response.status_code == 400
    assert (
        response.json()["detail"]
        == "Only refundable payments can be refunded."
    )


def test_unauthenticated_user_cannot_refund(client):
    response = client.post(
        "/payments/1/refund",
        json={"amount": "1000.00"},
    )

    assert response.status_code == 401


def test_zero_refund_is_rejected(authenticated_client, db_session):
    payment = create_payment(authenticated_client)
    set_payment_status(db_session, payment["id"], "succeeded")

    response = authenticated_client.post(
        f"/payments/{payment['id']}/refund",
        json={"amount": 0},
    )

    assert response.status_code == 422


def test_negative_refund_is_rejected(authenticated_client, db_session):
    payment = create_payment(authenticated_client)
    set_payment_status(db_session, payment["id"], "succeeded")

    response = authenticated_client.post(
        f"/payments/{payment['id']}/refund",
        json={"amount": -100},
    )

    assert response.status_code == 422


def test_concurrent_refunds_prevent_over_refund(
    client,
    test_user,
    authenticated_client,
    db_session,
):
    from concurrent.futures import ThreadPoolExecutor
    from app.core.security import create_access_token

    payment = create_payment(authenticated_client, amount="1000.00")
    set_payment_status(db_session, payment["id"], "succeeded")

    token = create_access_token(subject=str(test_user.id))

    def send_refund(_):
        return client.post(
            f"/payments/{payment['id']}/refund",
            headers={"Authorization": f"Bearer {token}"},
            json={"amount": "600.00"},
        )

    with ThreadPoolExecutor(max_workers=4) as executor:
        responses = list(executor.map(send_refund, range(4)))

    status_codes = [r.status_code for r in responses]
    assert status_codes.count(200) == 1
    assert status_codes.count(400) == 3

    refreshed = authenticated_client.get(f"/payments/{payment['id']}")
    assert refreshed.status_code == 200
    assert Decimal(str(refreshed.json()["refunded_amount"])) == Decimal("600.00")
    assert refreshed.json()["status"] == "partially_refunded"

