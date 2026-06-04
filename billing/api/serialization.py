"""(Dé)sérialisation entre le domaine et le JSON de l'API."""

from __future__ import annotations

from typing import Any

from billing.domain.errors import ValidationError
from billing.domain.models import Invoice, Money, Payment


def parse_money(data: Any) -> Money:
    if not isinstance(data, dict):
        raise ValidationError("corps JSON attendu")
    amount = data.get("amount_cents")
    currency = data.get("currency", "EUR")
    if not isinstance(amount, int) or isinstance(amount, bool):
        raise ValidationError("amount_cents (entier, centimes) requis")
    # Money valide montant > 0 et devise supportée.
    return Money(amount_cents=amount, currency=currency)


def invoice_to_dict(invoice: Invoice) -> dict[str, Any]:
    return {
        "id": invoice.id,
        "customer_id": invoice.customer_id,
        "amount_cents": invoice.amount.amount_cents,
        "currency": invoice.amount.currency,
        "status": invoice.status.value,
        "created_at": invoice.created_at.isoformat(),
    }


def payment_to_dict(payment: Payment) -> dict[str, Any]:
    return {
        "id": payment.id,
        "invoice_id": payment.invoice_id,
        "idempotency_key": payment.idempotency_key,
        "amount_cents": payment.amount.amount_cents,
        "currency": payment.amount.currency,
        "status": payment.status.value,
        "psp_reference": payment.psp_reference,
        "attempts": payment.attempts,
        "created_at": payment.created_at.isoformat(),
        "updated_at": payment.updated_at.isoformat(),
    }
