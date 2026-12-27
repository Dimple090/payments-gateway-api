from collections.abc import Generator
import uuid

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.security import get_current_user, hash_password
from app.database.database import MYSQL_CONNECT_ARGS, get_db
from app.main import app
from app.models.payment import Payment
from app.models.refund import Refund
from app.models.user import User

TEST_DATABASE_NAME = settings.TEST_DATABASE_NAME or f"{settings.DATABASE_NAME}_test"

if TEST_DATABASE_NAME == settings.DATABASE_NAME:
    raise RuntimeError(
        "Refusing to run tests against the primary database. "
        "Set TEST_DATABASE_NAME to a dedicated test database."
    )

TEST_DATABASE_URL = settings.build_database_url(TEST_DATABASE_NAME)

test_engine = create_engine(
    TEST_DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
    pool_recycle=settings.DATABASE_POOL_RECYCLE,
    connect_args=MYSQL_CONNECT_ARGS,
)

TestSessionLocal = sessionmaker(
    bind=test_engine,
    autocommit=False,
    autoflush=False,
)


def _ensure_test_database_exists() -> None:
    # Escape identifier safely for MySQL (backtick doubling)
    safe_db_name = TEST_DATABASE_NAME.replace("`", "``")
    admin_url = (
        f"mysql+pymysql://{settings.DATABASE_URL.split('://', 1)[1].rsplit('/', 1)[0]}"
    )
    admin_engine = create_engine(
        admin_url,
        pool_pre_ping=True,
        connect_args=MYSQL_CONNECT_ARGS,
    )
    try:
        with admin_engine.connect() as conn:
            conn.execute(
                text(
                    f"CREATE DATABASE IF NOT EXISTS `{safe_db_name}` "
                    "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
            )
            conn.commit()
    finally:
        admin_engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def setup_test_database() -> Generator[None, None, None]:
    _ensure_test_database_exists()

    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option(
        "sqlalchemy.url",
        TEST_DATABASE_URL.replace("%", "%%"),
    )
    # Run migrations against the dedicated test database using env override
    import os

    original_db_name = os.environ.get("DATABASE_NAME")
    original_settings_db = settings.DATABASE_NAME
    try:
        os.environ["DATABASE_NAME"] = TEST_DATABASE_NAME
        settings.DATABASE_NAME = TEST_DATABASE_NAME
        command.upgrade(alembic_cfg, "head")
    finally:
        settings.DATABASE_NAME = original_settings_db
        if original_db_name is None:
            os.environ.pop("DATABASE_NAME", None)
        else:
            os.environ["DATABASE_NAME"] = original_db_name

    yield

    test_engine.dispose()


def override_get_db() -> Generator[Session, None, None]:
    db = TestSessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@pytest.fixture(autouse=True)
def use_test_database() -> Generator[None, None, None]:
    app.dependency_overrides[get_db] = override_get_db
    yield
    app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    db = TestSessionLocal()
    try:
        yield db
    finally:
        db.close()


def _cleanup_user(user_id: int) -> None:
    # Open a fresh session so InnoDB REPEATABLE READ sees rows committed by requests.
    db = TestSessionLocal()
    try:
        payments = db.query(Payment).filter(Payment.user_id == user_id).all()
        payment_ids = [payment.id for payment in payments]
        if payment_ids:
            db.query(Refund).filter(
                Refund.payment_id.in_(payment_ids)
            ).delete(synchronize_session=False)
            db.query(Payment).filter(
                Payment.id.in_(payment_ids)
            ).delete(synchronize_session=False)
        db.query(User).filter(User.id == user_id).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


@pytest.fixture
def test_user() -> Generator[User, None, None]:
    db = TestSessionLocal()
    user = User(
        email=f"test_{uuid.uuid4().hex}@example.com",
        full_name="Test User",
        hashed_password=hash_password("StrongPass123!"),
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    user_id = user.id
    db.close()

    yield user

    _cleanup_user(user_id)


@pytest.fixture
def other_user() -> Generator[User, None, None]:
    db = TestSessionLocal()
    user = User(
        email=f"other_{uuid.uuid4().hex}@example.com",
        full_name="Other Test User",
        hashed_password=hash_password("StrongPass123!"),
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    user_id = user.id
    db.close()

    yield user

    _cleanup_user(user_id)


@pytest.fixture
def authenticated_client(
    client: TestClient,
    test_user: User,
) -> Generator[TestClient, None, None]:
    app.dependency_overrides[get_current_user] = lambda: test_user
    yield client
    app.dependency_overrides.pop(get_current_user, None)
