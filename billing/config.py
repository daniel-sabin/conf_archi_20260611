"""Composition root : assemble les dépendances de l'application.

C'est le seul endroit qui connaît les implémentations concrètes (adapters).
Le reste du code ne dépend que des interfaces (ports).
"""

from __future__ import annotations

from dataclasses import dataclass

from billing.adapters.memory_idempotency import InMemoryIdempotencyStore
from billing.adapters.memory_repo import (
    InMemoryInvoiceRepository,
    InMemoryPaymentRepository,
)
from billing.adapters.mock_psp import MockPaymentGateway
from billing.ports.psp import PaymentGateway
from billing.ports.repository import InvoiceRepository, PaymentRepository
from billing.services.idempotent_charge import IdempotentChargeService
from billing.services.invoice_service import InvoiceService
from billing.services.payment_service import PaymentService, RetryPolicy


@dataclass(frozen=True)
class Dependencies:
    invoices: InvoiceRepository
    payments: PaymentRepository
    gateway: PaymentGateway
    invoice_service: InvoiceService
    # façade utilisée par l'API : idempotence (bord) + débit (cœur).
    payment_service: IdempotentChargeService


def build_dependencies(
    gateway: PaymentGateway | None = None,
    *,
    max_attempts: int = 3,
    retry_base_delay: float = 0.2,
) -> Dependencies:
    invoices = InMemoryInvoiceRepository()
    payments = InMemoryPaymentRepository()
    idempotency = InMemoryIdempotencyStore()
    gateway = gateway or MockPaymentGateway()
    retry = RetryPolicy(max_attempts=max_attempts, base_delay=retry_base_delay)

    charges = PaymentService(invoices, payments, gateway, retry_policy=retry)

    return Dependencies(
        invoices=invoices,
        payments=payments,
        gateway=gateway,
        invoice_service=InvoiceService(invoices),
        payment_service=IdempotentChargeService(charges, idempotency, payments),
    )
