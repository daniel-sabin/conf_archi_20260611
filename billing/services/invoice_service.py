"""Service de gestion des factures (création / consultation)."""

from __future__ import annotations

from billing.domain.errors import InvoiceNotFound
from billing.domain.models import Invoice, Money
from billing.ports.repository import InvoiceRepository


class InvoiceService:
    def __init__(self, invoices: InvoiceRepository) -> None:
        self._invoices = invoices

    def create(self, customer_id: str, amount: Money) -> Invoice:
        invoice = Invoice.create(customer_id=customer_id, amount=amount)
        self._invoices.add(invoice)
        return invoice

    def get(self, invoice_id: str) -> Invoice:
        invoice = self._invoices.get(invoice_id)
        if invoice is None:
            raise InvoiceNotFound(f"facture introuvable: {invoice_id}")
        return invoice
