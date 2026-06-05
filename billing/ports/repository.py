"""Ports (interfaces) de persistance.

Le service dépend de ces abstractions ; l'adapter concret (in-memory, SQL, ...)
est injecté au démarrage.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from billing.domain.models import Customer, Invoice, Notification, Payment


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


class CustomerRepository(ABC):
    @abstractmethod
    def get(self, customer_id: str) -> Customer | None: ...


class NotificationRepository(ABC):
    @abstractmethod
    def add(self, notification: Notification) -> None: ...

    @abstractmethod
    def get(self, notification_id: str) -> Notification | None: ...

    @abstractmethod
    def save(self, notification: Notification) -> None:
        """Insère ou met à jour (upsert) la notification."""

    @abstractmethod
    def list_pending(self, limit: int) -> list[Notification]:
        """Notifications PENDING, des plus anciennes aux plus récentes (limitées)."""
