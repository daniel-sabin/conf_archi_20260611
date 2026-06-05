"""Repositories in-memory thread-safe.

Implémentent les ports de persistance. Adaptés à un POC / aux tests ;
remplaçables par une implémentation SQL via les mêmes interfaces.
"""

from __future__ import annotations

import threading

from billing.domain.models import (
    Customer,
    Invoice,
    Notification,
    NotificationStatus,
    Payment,
)
from billing.ports.repository import (
    CustomerRepository,
    InvoiceRepository,
    NotificationRepository,
    PaymentRepository,
)


class InMemoryInvoiceRepository(InvoiceRepository):
    def __init__(self) -> None:
        self._items: dict[str, Invoice] = {}
        self._lock = threading.RLock()

    def add(self, invoice: Invoice) -> None:
        with self._lock:
            self._items[invoice.id] = invoice

    def get(self, invoice_id: str) -> Invoice | None:
        with self._lock:
            return self._items.get(invoice_id)

    def save(self, invoice: Invoice) -> None:
        with self._lock:
            self._items[invoice.id] = invoice


class InMemoryPaymentRepository(PaymentRepository):
    def __init__(self) -> None:
        self._items: dict[str, Payment] = {}
        self._by_key: dict[str, str] = {}
        self._lock = threading.RLock()

    def add(self, payment: Payment) -> None:
        with self._lock:
            self._items[payment.id] = payment
            self._by_key[payment.idempotency_key] = payment.id

    def get(self, payment_id: str) -> Payment | None:
        with self._lock:
            return self._items.get(payment_id)

    def get_by_idempotency_key(self, key: str) -> Payment | None:
        with self._lock:
            payment_id = self._by_key.get(key)
            return self._items.get(payment_id) if payment_id else None

    def save(self, payment: Payment) -> None:
        with self._lock:
            self._items[payment.id] = payment
            self._by_key[payment.idempotency_key] = payment.id


class InMemoryCustomerRepository(CustomerRepository):
    def __init__(self, seed: list[Customer] | None = None) -> None:
        self._items: dict[str, Customer] = {c.id: c for c in (seed or [])}
        self._lock = threading.RLock()

    def add(self, customer: Customer) -> None:
        with self._lock:
            self._items[customer.id] = customer

    def get(self, customer_id: str) -> Customer | None:
        with self._lock:
            return self._items.get(customer_id)


class InMemoryNotificationRepository(NotificationRepository):
    def __init__(self) -> None:
        self._items: dict[str, Notification] = {}
        self._lock = threading.RLock()

    def add(self, notification: Notification) -> None:
        with self._lock:
            self._items[notification.id] = notification

    def get(self, notification_id: str) -> Notification | None:
        with self._lock:
            return self._items.get(notification_id)

    def save(self, notification: Notification) -> None:
        with self._lock:
            self._items[notification.id] = notification

    def list_pending(self, limit: int) -> list[Notification]:
        with self._lock:
            pending = [
                n
                for n in self._items.values()
                if n.status is NotificationStatus.PENDING
            ]
        pending.sort(key=lambda n: n.created_at)
        return pending[:limit]
