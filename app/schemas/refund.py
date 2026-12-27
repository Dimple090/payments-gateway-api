from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class RefundResponse(BaseModel):
    id: int
    payment_id: int
    amount: Decimal
    provider_refund_id: str
    status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
