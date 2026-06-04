"""Repositories in-memory thread-safe.

Implémentent les ports de persistance. Adaptés à un POC / aux tests ;
remplaçables par une implémentation SQL via les mêmes interfaces.
"""

from __future__ import annotations

import threading

from billing.domain.models import Invoice, Payment
from billing.ports.repository import InvoiceRepository, PaymentRepository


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
