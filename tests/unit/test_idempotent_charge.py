import pytest

from billing.adapters.memory_idempotency import InMemoryIdempotencyStore
from billing.adapters.memory_repo import (
    InMemoryInvoiceRepository,
    InMemoryPaymentRepository,
)
from billing.adapters.mock_psp import MockPaymentGateway
from billing.domain.errors import PSPDeclined, PSPTransientError, ValidationError
from billing.domain.models import Invoice, InvoiceStatus, Money, PaymentStatus
from billing.services.idempotent_charge import IdempotentChargeService
from billing.services.payment_service import PaymentService, RetryPolicy


def make_service(gateway=None, max_attempts=3):
    invoices = InMemoryInvoiceRepository()
    payments = InMemoryPaymentRepository()
    store = InMemoryIdempotencyStore()
    gateway = gateway or MockPaymentGateway()
    policy = RetryPolicy(max_attempts=max_attempts, base_delay=0.0, sleep=lambda _: None)
    charges = PaymentService(invoices, payments, gateway, retry_policy=policy)
    service = IdempotentChargeService(charges, store, payments)
    return service, invoices, payments, gateway


def open_invoice(invoices, amount=Money(1500)):
    inv = Invoice.create(customer_id="cust_1", amount=amount)
    invoices.add(inv)
    return inv


class TestIdempotency:
    def test_missing_key_raises(self):
        service, invoices, *_ = make_service()
        inv = open_invoice(invoices)
        with pytest.raises(ValidationError):
            service.charge(idempotency_key="", invoice_id=inv.id, amount=inv.amount)

    def test_same_key_does_not_double_charge(self):
        service, invoices, payments, gw = make_service()
        inv = open_invoice(invoices)

        first = service.charge(idempotency_key="k1", invoice_id=inv.id, amount=inv.amount)
        second = service.charge(idempotency_key="k1", invoice_id=inv.id, amount=inv.amount)

        assert first.id == second.id
        assert gw.call_count == 1  # un seul appel PSP

    def test_distinct_keys_charge_independently(self):
        service, invoices, payments, gw = make_service()
        inv1 = open_invoice(invoices)
        inv2 = open_invoice(invoices)

        p1 = service.charge(idempotency_key="k1", invoice_id=inv1.id, amount=inv1.amount)
        p2 = service.charge(idempotency_key="k2", invoice_id=inv2.id, amount=inv2.amount)

        assert p1.id != p2.id
        assert gw.call_count == 2

    def test_replay_of_declined_returns_failed_without_recharging(self):
        service, invoices, payments, gw = make_service(
            gateway=MockPaymentGateway(behavior="decline")
        )
        inv = open_invoice(invoices)

        with pytest.raises(PSPDeclined):
            service.charge(idempotency_key="k1", invoice_id=inv.id, amount=inv.amount)

        # rejeu : renvoie le paiement FAILED initial, sans rappeler le PSP
        replay = service.charge(idempotency_key="k1", invoice_id=inv.id, amount=inv.amount)
        assert replay.status is PaymentStatus.FAILED
        assert gw.call_count == 1

    def test_replay_of_exhausted_retries_returns_failed(self):
        service, invoices, payments, gw = make_service(
            gateway=MockPaymentGateway(transient_failures=10), max_attempts=3
        )
        inv = open_invoice(invoices)

        with pytest.raises(PSPTransientError):
            service.charge(idempotency_key="k1", invoice_id=inv.id, amount=inv.amount)

        replay = service.charge(idempotency_key="k1", invoice_id=inv.id, amount=inv.amount)
        assert replay.status is PaymentStatus.FAILED
        assert gw.call_count == 3  # pas de nouvel appel PSP au rejeu

    def test_validation_failure_is_not_cached(self):
        # une erreur de validation ne crée pas de paiement : pas de lien,
        # un rejeu re-valide normalement (ici l'autre facture passe).
        service, invoices, payments, gw = make_service()
        inv = open_invoice(invoices)

        with pytest.raises(ValidationError):
            service.charge(idempotency_key="k1", invoice_id=inv.id, amount=Money(9999))

        ok = service.charge(idempotency_key="k1", invoice_id=inv.id, amount=inv.amount)
        assert ok.status is PaymentStatus.SUCCEEDED
        assert invoices.get(inv.id).status is InvoiceStatus.PAID
