from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.payment import Payment


def check_fraud(
    payment: Payment,
    db: Session,
) -> tuple[bool, int, list[str]]:
    """
    Evaluate a payment using configurable rule-based fraud detection.

    Returns:
        is_suspicious: whether the payment is suspicious
        fraud_score: accumulated risk score
        reasons: rules that were triggered
    """

    fraud_score = 0
    reasons: list[str] = []

    # Rule 1: unusually large payment
    if payment.amount > settings.FRAUD_HIGH_AMOUNT_THRESHOLD:
        fraud_score += 50
        reasons.append("high_amount")

    # Rule 2: multiple payments in a short time window.
    # MySQL DATETIME stores naive UTC timestamps (session time_zone='+00:00').
    window_start = (
        datetime.now(timezone.utc)
        - timedelta(minutes=settings.FRAUD_RAPID_PAYMENT_WINDOW_MINUTES)
    ).replace(tzinfo=None)

    recent_query = db.query(Payment).filter(
        Payment.user_id == payment.user_id,
        Payment.created_at >= window_start,
    )
    if payment.id is not None:
        recent_query = recent_query.filter(Payment.id != payment.id)

    recent_payment_count = recent_query.count()

    if recent_payment_count >= settings.FRAUD_RAPID_PAYMENT_COUNT:
        fraud_score += 30
        reasons.append("rapid_repeated_payments")

    # Final decision
    is_suspicious = fraud_score >= settings.FRAUD_SCORE_THRESHOLD

    return is_suspicious, fraud_score, reasons