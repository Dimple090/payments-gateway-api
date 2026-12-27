import uuid

from app.models.payment import Payment
from app.models.refund import Refund
from app.models.user import User


def test_user_registration_login_and_me(client, db_session):
    email = f"auth_{uuid.uuid4().hex}@example.com"
    password = "SecurePassword123!"

    register_response = client.post(
        "/users/",
        json={
            "email": email,
            "full_name": "Auth Test User",
            "password": password,
        },
    )
    assert register_response.status_code == 201
    user_data = register_response.json()
    assert user_data["email"] == email
    assert user_data["is_active"] is True
    assert "hashed_password" not in user_data

    user_id = user_data["id"]
    try:
        # Duplicate email is rejected
        dup_response = client.post(
            "/users/",
            json={
                "email": email,
                "full_name": "Duplicate User",
                "password": password,
            },
        )
        assert dup_response.status_code == 409

        # Stored password must be an Argon2 hash, not plaintext
        stored_user = db_session.get(User, user_id)
        assert stored_user is not None
        assert stored_user.hashed_password != password
        assert stored_user.hashed_password.startswith("$argon2")

        # Wrong password rejected
        bad_login = client.post(
            "/auth/login",
            data={"username": email, "password": "WrongPassword!"},
        )
        assert bad_login.status_code == 401

        # Valid login issues JWT
        login_response = client.post(
            "/auth/login",
            data={"username": email, "password": password},
        )
        assert login_response.status_code == 200
        token_data = login_response.json()
        assert token_data["token_type"] == "bearer"
        token = token_data["access_token"]

        # Protected endpoint accepts valid JWT
        me_response = client.get(
            "/users/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert me_response.status_code == 200
        assert me_response.json()["id"] == user_id

        # Invalid token rejected
        invalid_me = client.get(
            "/users/me",
            headers={"Authorization": "Bearer invalid.jwt.token"},
        )
        assert invalid_me.status_code == 401
    finally:
        payments = db_session.query(Payment).filter(Payment.user_id == user_id).all()
        payment_ids = [p.id for p in payments]
        if payment_ids:
            db_session.query(Refund).filter(
                Refund.payment_id.in_(payment_ids)
            ).delete(synchronize_session=False)
            db_session.query(Payment).filter(
                Payment.id.in_(payment_ids)
            ).delete(synchronize_session=False)
        db_session.query(User).filter(User.id == user_id).delete(
            synchronize_session=False
        )
        db_session.commit()


def test_protected_endpoint_requires_authentication(client):
    response = client.get("/users/me")
    assert response.status_code == 401


def test_jwt_with_non_numeric_subject_returns_401(client):
    from app.core.security import create_access_token

    token = create_access_token(subject="not-an-integer")
    response = client.get(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401
