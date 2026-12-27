import ssl

import pytest

from app.core.config import Settings
from app.database.database import build_mysql_connect_args


def test_mysql_connect_args_default_without_ssl():
    args = build_mysql_connect_args(use_ssl=False)
    assert args["charset"] == "utf8mb4"
    assert args["init_command"] == "SET time_zone = '+00:00'"
    assert args["connect_timeout"] > 0
    assert "ssl" not in args


def test_mysql_connect_args_with_verified_ssl():
    args = build_mysql_connect_args(use_ssl=True, ssl_ca="", ssl_verify=True)
    ctx = args["ssl"]
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True


def test_mysql_connect_args_with_unverified_ssl():
    args = build_mysql_connect_args(use_ssl=True, ssl_ca="", ssl_verify=False)
    ctx = args["ssl"]
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_NONE
    assert ctx.check_hostname is False


def test_mysql_connect_args_missing_ca_file_raises():
    with pytest.raises(FileNotFoundError):
        build_mysql_connect_args(
            use_ssl=True,
            ssl_ca="/nonexistent/path/ca.pem",
            ssl_verify=True,
        )


def test_remote_database_url_encodes_credentials():
    cfg = Settings(
        _env_file=None,
        DATABASE_HOST="mysql.example-cloud.com",
        DATABASE_PORT=25060,
        DATABASE_NAME="payments_prod",
        DATABASE_USER="app@user",
        DATABASE_PASSWORD="p@ss:word/123%",
        SECRET_KEY="test-only-placeholder",
    )
    assert cfg.DATABASE_URL == (
        "mysql+pymysql://app%40user:p%40ss%3Aword%2F123%25"
        "@mysql.example-cloud.com:25060/payments_prod"
    )
