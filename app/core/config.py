from decimal import Decimal
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "Payments API with Fraud Detection"
    APP_VERSION: str = "1.0.0"

    DATABASE_HOST: str
    DATABASE_PORT: int = 3306
    DATABASE_NAME: str
    DATABASE_USER: str
    DATABASE_PASSWORD: str
    DATABASE_POOL_SIZE: int = 10
    DATABASE_MAX_OVERFLOW: int = 20
    DATABASE_POOL_TIMEOUT: int = 30
    DATABASE_POOL_RECYCLE: int = 1800
    DATABASE_CONNECT_TIMEOUT: int = 10
    DATABASE_SSL: bool = False
    DATABASE_SSL_CA: str | None = None
    DATABASE_SSL_VERIFY: bool = True

    TEST_DATABASE_NAME: str | None = None

    SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    PAYMENT_PROVIDER: str = "mock"
    STRIPE_SECRET_KEY: str | None = None
    STRIPE_WEBHOOK_SECRET: str | None = None

    FRAUD_HIGH_AMOUNT_THRESHOLD: Decimal = Decimal("100000.00")
    FRAUD_RAPID_PAYMENT_WINDOW_MINUTES: int = 5
    FRAUD_RAPID_PAYMENT_COUNT: int = 3
    FRAUD_SCORE_THRESHOLD: int = 50

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def build_database_url(self, database_name: str) -> str:
        encoded_user = quote_plus(self.DATABASE_USER)
        encoded_password = quote_plus(self.DATABASE_PASSWORD)
        return (
            f"mysql+pymysql://{encoded_user}:{encoded_password}"
            f"@{self.DATABASE_HOST}:{self.DATABASE_PORT}/{database_name}"
        )

    @property
    def DATABASE_URL(self) -> str:
        return self.build_database_url(self.DATABASE_NAME)

    @property
    def TEST_DATABASE_URL(self) -> str:
        test_db = self.TEST_DATABASE_NAME or f"{self.DATABASE_NAME}_test"
        return self.build_database_url(test_db)


settings = Settings()