import logging
import os
import ssl
from collections.abc import Generator
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings

logger = logging.getLogger(__name__)


def build_mysql_connect_args(
    *,
    use_ssl: bool | None = None,
    ssl_ca: str | None = None,
    ssl_verify: bool | None = None,
) -> dict[str, Any]:
    """Build PyMySQL connect_args supporting UTF-8 MB4, UTC, timeouts, and SSL/TLS."""
    # Enforce utf8mb4 encoding and UTC session timezone so MySQL CURRENT_TIMESTAMP
    # matches Python datetime.now(timezone.utc) regardless of host OS timezone.
    connect_args: dict[str, Any] = {
        "charset": "utf8mb4",
        "init_command": "SET time_zone = '+00:00'",
        "connect_timeout": settings.DATABASE_CONNECT_TIMEOUT,
    }

    enable_ssl = settings.DATABASE_SSL if use_ssl is None else use_ssl
    if not enable_ssl:
        return connect_args

    ca_path = settings.DATABASE_SSL_CA if ssl_ca is None else ssl_ca
    verify_cert = settings.DATABASE_SSL_VERIFY if ssl_verify is None else ssl_verify

    if ca_path:
        ca_path = ca_path.strip()

    if ca_path:
        if not os.path.isfile(ca_path):
            raise FileNotFoundError(
                f"Configured DATABASE_SSL_CA file does not exist: {ca_path}"
            )
        ssl_context = ssl.create_default_context(cafile=ca_path)
    else:
        ssl_context = ssl.create_default_context()

    if not verify_cert:
        ssl_context.check_hostname = False
        ssl_context.verify_mode = ssl.CERT_NONE

    connect_args["ssl"] = ssl_context
    return connect_args


MYSQL_CONNECT_ARGS = build_mysql_connect_args()

engine = create_engine(
    settings.DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
    pool_recycle=settings.DATABASE_POOL_RECYCLE,
    pool_size=settings.DATABASE_POOL_SIZE,
    max_overflow=settings.DATABASE_MAX_OVERFLOW,
    pool_timeout=settings.DATABASE_POOL_TIMEOUT,
    connect_args=MYSQL_CONNECT_ARGS,
)

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    """Provide a database session for the duration of a request."""
    db = SessionLocal()

    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def check_database_connection() -> None:
    """Verify that the application can connect to MySQL."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("Failed to connect to MySQL database")
        raise