"""Composition root : assemble les dépendances de l'application.

C'est le seul endroit qui connaît les implémentations concrètes (adapters).
Le reste du code ne dépend que des interfaces (ports).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from billing.adapters.memory_repo import (
    InMemoryCustomerRepository,
    InMemoryInvoiceRepository,
    InMemoryNotificationRepository,
    InMemoryPaymentRepository,
)
from billing.adapters.mock_psp import MockPaymentGateway
from billing.adapters.smtp_notifier import SmtpEmailNotifier
from billing.ports.notifier import EmailNotifier
from billing.ports.psp import PaymentGateway
from billing.ports.repository import (
    CustomerRepository,
    InvoiceRepository,
    NotificationRepository,
    PaymentRepository,
)
from billing.services.invoice_service import InvoiceService
from billing.services.notification_dispatcher import NotificationDispatcher
from billing.services.payment_service import PaymentService, RetryPolicy


@dataclass(frozen=True)
class Dependencies:
    invoices: InvoiceRepository
    payments: PaymentRepository
    customers: CustomerRepository
    notifications: NotificationRepository
    gateway: PaymentGateway
    notifier: EmailNotifier
    invoice_service: InvoiceService
    payment_service: PaymentService
    dispatcher: NotificationDispatcher


def _smtp_notifier_from_env() -> SmtpEmailNotifier:
    return SmtpEmailNotifier(
        host=os.environ.get("SMTP_HOST", "localhost"),
        port=int(os.environ.get("SMTP_PORT", "1025")),
        from_addr=os.environ.get("SMTP_FROM", "billing@example.com"),
        username=os.environ.get("SMTP_USERNAME") or None,
        password=os.environ.get("SMTP_PASSWORD") or None,
        use_tls=os.environ.get("SMTP_USE_TLS", "false").lower() in ("1", "true", "yes"),
    )


def build_dependencies(
    gateway: PaymentGateway | None = None,
    *,
    notifier: EmailNotifier | None = None,
    max_attempts: int = 3,
    retry_base_delay: float = 0.2,
) -> Dependencies:
    invoices = InMemoryInvoiceRepository()
    payments = InMemoryPaymentRepository()
    customers = InMemoryCustomerRepository()
    notifications = InMemoryNotificationRepository()
    gateway = gateway or MockPaymentGateway()
    notifier = notifier or _smtp_notifier_from_env()
    retry = RetryPolicy(max_attempts=max_attempts, base_delay=retry_base_delay)

    payment_service = PaymentService(
        invoices,
        payments,
        gateway,
        retry_policy=retry,
        customers=customers,
        notifications=notifications,
    )
    dispatcher = NotificationDispatcher(
        notifications, notifier, max_attempts=max_attempts
    )

    return Dependencies(
        invoices=invoices,
        payments=payments,
        customers=customers,
        notifications=notifications,
        gateway=gateway,
        notifier=notifier,
        invoice_service=InvoiceService(invoices),
        payment_service=payment_service,
        dispatcher=dispatcher,
    )
