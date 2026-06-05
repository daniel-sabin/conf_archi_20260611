"""Modèles du domaine : valeurs et entités.

Le domaine ne dépend de rien (ni Flask, ni PSP, ni persistance).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum

from billing.domain.errors import AlreadyPaid, ValidationError

SUPPORTED_CURRENCIES = frozenset({"EUR"})


@dataclass(frozen=True)
class Money:
    """Montant monétaire en centimes. Strictement positif, devise supportée."""

    amount_cents: int
    currency: str = "EUR"

    def __post_init__(self) -> None:
        if not isinstance(self.amount_cents, int) or isinstance(self.amount_cents, bool):
            raise ValidationError("amount_cents doit être un entier (centimes)")
        if self.amount_cents <= 0:
            raise ValidationError("amount_cents doit être strictement positif")
        if self.currency not in SUPPORTED_CURRENCIES:
            raise ValidationError(f"devise non supportée: {self.currency}")


@dataclass(frozen=True)
class Customer:
    """Client destinataire des notifications. Email valide non vide."""

    id: str
    email: str

    def __post_init__(self) -> None:
        if not self.id:
            raise ValidationError("customer id requis")
        if not self.email or "@" not in self.email:
            raise ValidationError("email client invalide")


class InvoiceStatus(str, Enum):
    OPEN = "OPEN"
    PAID = "PAID"
    VOID = "VOID"


class PaymentStatus(str, Enum):
    PENDING = "PENDING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:24]}"


@dataclass(frozen=True)
class Invoice:
    id: str
    customer_id: str
    amount: Money
    status: InvoiceStatus = InvoiceStatus.OPEN
    created_at: datetime = field(default_factory=_now)

    @classmethod
    def create(
        cls,
        customer_id: str,
        amount: Money,
        status: InvoiceStatus = InvoiceStatus.OPEN,
    ) -> "Invoice":
        if not customer_id:
            raise ValidationError("customer_id requis")
        return cls(
            id=_new_id("inv"),
            customer_id=customer_id,
            amount=amount,
            status=status,
        )

    def mark_paid(self) -> "Invoice":
        if self.status is not InvoiceStatus.OPEN:
            raise AlreadyPaid(
                f"facture {self.id} n'est pas débitable (statut={self.status.value})"
            )
        return replace(self, status=InvoiceStatus.PAID)


@dataclass(frozen=True)
class Payment:
    id: str
    invoice_id: str
    idempotency_key: str
    amount: Money
    status: PaymentStatus = PaymentStatus.PENDING
    psp_reference: str | None = None
    attempts: int = 0
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    @classmethod
    def create(
        cls, invoice_id: str, idempotency_key: str, amount: Money
    ) -> "Payment":
        if not idempotency_key:
            raise ValidationError("idempotency_key requise")
        return cls(
            id=_new_id("pay"),
            invoice_id=invoice_id,
            idempotency_key=idempotency_key,
            amount=amount,
        )

    def record_attempt(self) -> "Payment":
        return replace(self, attempts=self.attempts + 1, updated_at=_now())

    def mark_succeeded(self, psp_reference: str) -> "Payment":
        return replace(
            self,
            status=PaymentStatus.SUCCEEDED,
            psp_reference=psp_reference,
            updated_at=_now(),
        )

    def mark_failed(self) -> "Payment":
        return replace(self, status=PaymentStatus.FAILED, updated_at=_now())


class NotificationStatus(str, Enum):
    PENDING = "PENDING"
    SENT = "SENT"
    FAILED = "FAILED"


@dataclass(frozen=True)
class Notification:
    """Entrée d'outbox : intention d'envoi d'un email de confirmation de débit.

    PENDING : à envoyer (inclut les échecs transitoires avec des essais restants).
    SENT    : succès terminal. FAILED : abandon terminal après max_attempts.
    """

    id: str
    to_email: str
    invoice_id: str
    amount: Money
    psp_reference: str
    kind: str = "payment_confirmation"
    status: NotificationStatus = NotificationStatus.PENDING
    attempts: int = 0
    last_error: str | None = None
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    @classmethod
    def create(
        cls, *, to_email: str, invoice_id: str, amount: Money, psp_reference: str
    ) -> "Notification":
        if not to_email:
            raise ValidationError("to_email requis")
        return cls(
            id=_new_id("ntf"),
            to_email=to_email,
            invoice_id=invoice_id,
            amount=amount,
            psp_reference=psp_reference,
        )

    def record_attempt(self) -> "Notification":
        return replace(self, attempts=self.attempts + 1, updated_at=_now())

    def mark_sent(self) -> "Notification":
        return replace(self, status=NotificationStatus.SENT, updated_at=_now())

    def mark_retry(self, error: str) -> "Notification":
        """Échec transitoire : reste PENDING (sera repris), mémorise l'erreur."""
        return replace(self, last_error=error, updated_at=_now())

    def mark_failed(self, error: str) -> "Notification":
        """Abandon définitif après épuisement des essais."""
        return replace(
            self, status=NotificationStatus.FAILED, last_error=error, updated_at=_now()
        )
