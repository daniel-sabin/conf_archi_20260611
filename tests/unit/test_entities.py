import pytest

from billing.domain.errors import AlreadyPaid
from billing.domain.models import (
    Invoice,
    InvoiceStatus,
    Money,
    Payment,
    PaymentStatus,
)


class TestInvoice:
    def test_new_invoice_is_open(self):
        inv = Invoice.create(customer_id="cust_1", amount=Money(1500, "EUR"))
        assert inv.status is InvoiceStatus.OPEN
        assert inv.id
        assert inv.customer_id == "cust_1"
        assert inv.amount == Money(1500, "EUR")

    def test_mark_paid_transitions_open_to_paid(self):
        inv = Invoice.create(customer_id="cust_1", amount=Money(1500, "EUR"))
        paid = inv.mark_paid()
        assert paid.status is InvoiceStatus.PAID
        # immutabilité : l'original n'est pas muté
        assert inv.status is InvoiceStatus.OPEN

    def test_mark_paid_on_already_paid_raises(self):
        inv = Invoice.create(customer_id="cust_1", amount=Money(1500, "EUR")).mark_paid()
        with pytest.raises(AlreadyPaid):
            inv.mark_paid()

    def test_mark_paid_on_void_raises(self):
        inv = Invoice.create(
            customer_id="cust_1", amount=Money(1500, "EUR"), status=InvoiceStatus.VOID
        )
        with pytest.raises(AlreadyPaid):
            inv.mark_paid()


class TestPayment:
    def test_new_payment_is_pending(self):
        p = Payment.create(
            invoice_id="inv_1", idempotency_key="key_1", amount=Money(1500, "EUR")
        )
        assert p.status is PaymentStatus.PENDING
        assert p.attempts == 0
        assert p.psp_reference is None

    def test_record_attempt_increments(self):
        p = Payment.create(invoice_id="inv_1", idempotency_key="k", amount=Money(1500))
        p2 = p.record_attempt()
        assert p2.attempts == 1
        assert p.attempts == 0

    def test_mark_succeeded_sets_reference(self):
        p = Payment.create(invoice_id="inv_1", idempotency_key="k", amount=Money(1500))
        done = p.mark_succeeded(psp_reference="ch_abc")
        assert done.status is PaymentStatus.SUCCEEDED
        assert done.psp_reference == "ch_abc"

    def test_mark_failed(self):
        p = Payment.create(invoice_id="inv_1", idempotency_key="k", amount=Money(1500))
        failed = p.mark_failed()
        assert failed.status is PaymentStatus.FAILED
