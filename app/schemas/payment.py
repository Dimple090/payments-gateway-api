from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class PaymentCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    currency: str = Field(min_length=3, max_length=3)


class PaymentResponse(BaseModel):
    id: int
    user_id: int
    amount: Decimal
    currency: str
    status: str
    stripe_payment_intent_id: str | None
    refunded_amount: Decimal
    is_suspicious: bool
    fraud_score: int
    fraud_reasons: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RefundRequest(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)