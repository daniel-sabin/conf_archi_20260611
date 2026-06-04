"""Ports (interfaces) de persistance.

Le service dépend de ces abstractions ; l'adapter concret (in-memory, SQL, ...)
est injecté au démarrage.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from billing.domain.models import Invoice, Payment


class InvoiceRepository(ABC):
    @abstractmethod
    def add(self, invoice: Invoice) -> None: ...

    @abstractmethod
    def get(self, invoice_id: str) -> Invoice | None: ...

    @abstractmethod
    def save(self, invoice: Invoice) -> None:
        """Insère ou met à jour (upsert) la facture."""


class PaymentRepository(ABC):
    @abstractmethod
    def add(self, payment: Payment) -> None: ...

    @abstractmethod
    def get(self, payment_id: str) -> Payment | None: ...

    @abstractmethod
    def get_by_idempotency_key(self, key: str) -> Payment | None: ...

    @abstractmethod
    def save(self, payment: Payment) -> None:
        """Insère ou met à jour (upsert) le paiement."""
