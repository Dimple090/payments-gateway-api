import uuid
from decimal import Decimal, InvalidOperation

import stripe
from fastapi import HTTPException, status

from app.core.config import settings
from app.models.payment import Payment


def amount_to_stripe_minor_units(amount: Decimal) -> int:
    """Convert a Decimal monetary amount (2 decimal places) to Stripe minor units."""
    try:
        return int((amount * Decimal("100")).to_integral_exact())
    except InvalidOperation:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Payment amount must have at most 2 decimal places.",
        )


def create_payment_intent(
    amount: Decimal,
    currency: str,
) -> str:
    """Create a payment intent through the configured payment provider."""

    if settings.PAYMENT_PROVIDER == "mock":
        return f"mock_pi_{uuid.uuid4().hex}"

    if settings.PAYMENT_PROVIDER != "stripe":
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unsupported payment provider",
        )

    if not settings.STRIPE_SECRET_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe integration is not configured",
        )

    stripe.api_key = settings.STRIPE_SECRET_KEY

    try:
        payment_intent = stripe.PaymentIntent.create(
            amount=amount_to_stripe_minor_units(amount),
            currency=currency.lower(),
        )

        return payment_intent.id

    except stripe.StripeError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to create Stripe payment intent",
        )


VALID_STATUS_TRANSITIONS = {
    "pending": {"succeeded", "failed"},
    "succeeded": {"partially_refunded", "refunded"},
    "partially_refunded": {"partially_refunded", "refunded"},
    "failed": set(),
    "refunded": set(),
}


def update_payment_status(payment: Payment, new_status: str) -> bool:
    """
    Update payment status only when the transition is valid.

    Returns True if the status was changed.
    """
    allowed_statuses = VALID_STATUS_TRANSITIONS.get(
        payment.status,
        set(),
    )

    if new_status not in allowed_statuses:
        return False

    payment.status = new_status
    return True


def create_refund(payment: Payment, amount: Decimal) -> str:
    """Create a refund through the configured payment provider."""

    if settings.PAYMENT_PROVIDER == "mock":
        return f"mock_refund_{uuid.uuid4().hex}"

    if settings.PAYMENT_PROVIDER != "stripe":
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unsupported payment provider",
        )

    if not settings.STRIPE_SECRET_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe integration is not configured",
        )

    if not payment.stripe_payment_intent_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Payment does not have a provider payment intent ID.",
        )

    stripe.api_key = settings.STRIPE_SECRET_KEY

    try:
        refund = stripe.Refund.create(
            payment_intent=payment.stripe_payment_intent_id,
            amount=amount_to_stripe_minor_units(amount),
        )
        return refund.id

    except stripe.StripeError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to create Stripe refund",
        )