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
        self._lock = threading.RLock()

    def add(self, payment: Payment) -> None:
        with self._lock:
            self._items[payment.id] = payment

    def get(self, payment_id: str) -> Payment | None:
        with self._lock:
            return self._items.get(payment_id)

    def save(self, payment: Payment) -> None:
        with self._lock:
            self._items[payment.id] = payment
