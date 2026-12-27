from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import json
import time
import uuid

from app.core.config import settings


def _sign_stripe_payload(payload: bytes, secret: str) -> str:
    timestamp = int(time.time())
    signed_payload = f"{timestamp}.".encode("utf-8") + payload
    signature = hmac.new(
        secret.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()
    return f"t={timestamp},v1={signature}"


def create_test_payment(authenticated_client):
    response = authenticated_client.post(
        "/payments/",
        headers={
            "Idempotency-Key": f"webhook-test-{uuid.uuid4().hex}",
        },
        json={
            "amount": "5000.00",
            "currency": "INR",
        },
    )

    assert response.status_code == 201
    return response.json()


def test_successful_payment_webhook(client, authenticated_client):
    payment = create_test_payment(authenticated_client)
    payment_intent_id = payment["stripe_payment_intent_id"]

    response = client.post(
        "/webhooks/stripe",
        json={
            "id": f"evt_{uuid.uuid4().hex}",
            "type": "payment_intent.succeeded",
            "data": {"object": {"id": payment_intent_id}},
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "processed"
    assert data["payment_status"] == "succeeded"


def test_failed_payment_webhook(client, authenticated_client):
    payment = create_test_payment(authenticated_client)
    payment_intent_id = payment["stripe_payment_intent_id"]

    response = client.post(
        "/webhooks/stripe",
        json={
            "id": f"evt_{uuid.uuid4().hex}",
            "type": "payment_intent.payment_failed",
            "data": {"object": {"id": payment_intent_id}},
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "processed"
    assert data["payment_status"] == "failed"


def test_duplicate_webhook_is_ignored(client, authenticated_client):
    payment = create_test_payment(authenticated_client)
    payment_intent_id = payment["stripe_payment_intent_id"]
    event_id = f"evt_{uuid.uuid4().hex}"

    payload = {
        "id": event_id,
        "type": "payment_intent.succeeded",
        "data": {"object": {"id": payment_intent_id}},
    }

    first_response = client.post("/webhooks/stripe", json=payload)
    second_response = client.post("/webhooks/stripe", json=payload)

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert first_response.json()["status"] == "processed"
    assert second_response.json()["status"] == "already_processed"
    assert second_response.json()["payment_status"] == "succeeded"


def test_concurrent_duplicate_webhooks_process_once(
    client,
    authenticated_client,
):
    payment = create_test_payment(authenticated_client)
    payment_intent_id = payment["stripe_payment_intent_id"]
    event_id = f"evt_{uuid.uuid4().hex}"

    payload = {
        "id": event_id,
        "type": "payment_intent.succeeded",
        "data": {"object": {"id": payment_intent_id}},
    }

    def send_webhook(_):
        return client.post("/webhooks/stripe", json=payload)

    with ThreadPoolExecutor(max_workers=5) as executor:
        responses = list(executor.map(send_webhook, range(5)))

    assert all(r.status_code == 200 for r in responses)
    statuses = [r.json()["status"] for r in responses]
    assert statuses.count("processed") == 1
    assert statuses.count("already_processed") == 4


def test_stripe_webhook_signature_verification(
    client,
    authenticated_client,
    monkeypatch,
):
    payment = create_test_payment(authenticated_client)
    payment_intent_id = payment["stripe_payment_intent_id"]
    webhook_secret = "whsec_test_secret_123456"

    monkeypatch.setattr(settings, "PAYMENT_PROVIDER", "stripe")
    monkeypatch.setattr(settings, "STRIPE_WEBHOOK_SECRET", webhook_secret)

    payload_bytes = json.dumps(
        {
            "id": f"evt_{uuid.uuid4().hex}",
            "type": "payment_intent.succeeded",
            "data": {"object": {"id": payment_intent_id}},
        }
    ).encode("utf-8")

    # Missing signature rejected
    missing_resp = client.post(
        "/webhooks/stripe",
        content=payload_bytes,
        headers={"Content-Type": "application/json"},
    )
    assert missing_resp.status_code == 400

    # Invalid signature rejected
    invalid_resp = client.post(
        "/webhooks/stripe",
        content=payload_bytes,
        headers={
            "Content-Type": "application/json",
            "stripe-signature": _sign_stripe_payload(payload_bytes, "whsec_wrong"),
        },
    )
    assert invalid_resp.status_code == 400

    # Valid signature accepted
    valid_resp = client.post(
        "/webhooks/stripe",
        content=payload_bytes,
        headers={
            "Content-Type": "application/json",
            "stripe-signature": _sign_stripe_payload(payload_bytes, webhook_secret),
        },
    )
    assert valid_resp.status_code == 200
    assert valid_resp.json()["status"] == "processed"
    assert valid_resp.json()["payment_status"] == "succeeded"


def test_unsupported_webhook_event_is_ignored(client):
    response = client.post(
        "/webhooks/stripe",
        json={
            "id": f"evt_{uuid.uuid4().hex}",
            "type": "customer.created",
            "data": {"object": {}},
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "ignored"


def test_webhook_for_missing_payment_returns_404(client):
    response = client.post(
        "/webhooks/stripe",
        json={
            "id": f"evt_{uuid.uuid4().hex}",
            "type": "payment_intent.succeeded",
            "data": {
                "object": {
                    "id": f"mock_pi_nonexistent_{uuid.uuid4().hex}",
                }
            },
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Payment not found"
