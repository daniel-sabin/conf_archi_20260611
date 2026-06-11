import pytest

from billing.adapters.memory_repo import (
    InMemoryInvoiceRepository,
    InMemoryPaymentRepository,
)
from billing.adapters.mock_psp import MockPaymentGateway
from billing.domain.errors import (
    AlreadyPaid,
    InvoiceNotFound,
    PSPDeclined,
    PSPTransientError,
    ValidationError,
)
from billing.domain.models import Invoice, InvoiceStatus, Money, PaymentStatus
from billing.services.payment_service import PaymentService, RetryPolicy


def make_service(gateway=None, max_attempts=3):
    invoices = InMemoryInvoiceRepository()
    payments = InMemoryPaymentRepository()
    gateway = gateway or MockPaymentGateway()
    # sleep no-op pour ne pas ralentir les tests
    policy = RetryPolicy(max_attempts=max_attempts, base_delay=0.0, sleep=lambda _: None)
    service = PaymentService(invoices, payments, gateway, retry_policy=policy)
    return service, invoices, payments, gateway


def open_invoice(invoices, amount=Money(1500)):
    inv = Invoice.create(customer_id="cust_1", amount=amount)
    invoices.add(inv)
    return inv


# Le service ne connaît plus la clé d'idempotence client : il débite, point.
# La dé-duplication par clé est testée dans test_idempotent_charge.py.


class TestChargeSuccess:
    def test_charges_and_marks_invoice_paid(self):
        service, invoices, payments, gw = make_service()
        inv = open_invoice(invoices)

        payment = service.charge(inv.id, amount=inv.amount)

        assert payment.status is PaymentStatus.SUCCEEDED
        assert payment.psp_reference
        assert invoices.get(inv.id).status is InvoiceStatus.PAID
        assert payments.get(payment.id) is not None
        assert gw.call_count == 1

    def test_psp_idempotency_key_is_derived_from_payment_id(self):
        # la clé d'idempotence transmise au PSP est l'id du paiement, jamais
        # une clé client (qui n'existe pas à cette couche).
        captured = {}

        class CapturingGateway(MockPaymentGateway):
            def charge(self, *, amount, customer_id, idempotency_key):
                captured["key"] = idempotency_key
                return super().charge(
                    amount=amount, customer_id=customer_id, idempotency_key=idempotency_key
                )

        service, invoices, payments, _ = make_service(gateway=CapturingGateway())
        inv = open_invoice(invoices)

        payment = service.charge(inv.id, amount=inv.amount)
        assert captured["key"] == payment.id


class TestChargeValidation:
    def test_missing_invoice_raises(self):
        service, invoices, *_ = make_service()
        with pytest.raises(InvoiceNotFound):
            service.charge("inv_unknown", amount=Money(1500))

    def test_already_paid_invoice_raises(self):
        service, invoices, *_ = make_service()
        inv = open_invoice(invoices)
        service.charge(inv.id, amount=inv.amount)
        with pytest.raises(AlreadyPaid):
            service.charge(inv.id, amount=inv.amount)

    def test_amount_mismatch_raises(self):
        service, invoices, *_ = make_service()
        inv = open_invoice(invoices, amount=Money(1500))
        with pytest.raises(ValidationError):
            service.charge(inv.id, amount=Money(9999))


class TestDecline:
    def test_declined_payment_is_failed_and_not_retried(self):
        service, invoices, payments, gw = make_service(
            gateway=MockPaymentGateway(behavior="decline")
        )
        inv = open_invoice(invoices)

        with pytest.raises(PSPDeclined) as exc_info:
            service.charge(inv.id, amount=inv.amount)

        # refus définitif : pas de retry
        assert gw.call_count == 1
        # facture toujours ouverte
        assert invoices.get(inv.id).status is InvoiceStatus.OPEN
        # le paiement FAILED est persisté et référencé par l'exception
        # (la couche d'idempotence s'en sert pour lier la clé)
        failed = payments.get(exc_info.value.payment_id)
        assert failed.status is PaymentStatus.FAILED


class TestRetry:
    def test_transient_then_success(self):
        service, invoices, payments, gw = make_service(
            gateway=MockPaymentGateway(transient_failures=2), max_attempts=3
        )
        inv = open_invoice(invoices)

        payment = service.charge(inv.id, amount=inv.amount)

        assert payment.status is PaymentStatus.SUCCEEDED
        assert gw.call_count == 3  # 2 échecs transitoires + 1 succès
        assert payment.attempts == 3

    def test_transient_exhausts_retries_and_fails(self):
        service, invoices, payments, gw = make_service(
            gateway=MockPaymentGateway(transient_failures=10), max_attempts=3
        )
        inv = open_invoice(invoices)

        with pytest.raises(PSPTransientError) as exc_info:
            service.charge(inv.id, amount=inv.amount)

        assert gw.call_count == 3
        assert invoices.get(inv.id).status is InvoiceStatus.OPEN
        failed = payments.get(exc_info.value.payment_id)
        assert failed.status is PaymentStatus.FAILED
