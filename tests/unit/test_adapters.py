import pytest

from billing.adapters.memory_idempotency import InMemoryIdempotencyStore
from billing.adapters.memory_repo import InMemoryInvoiceRepository, InMemoryPaymentRepository
from billing.adapters.mock_psp import MockPaymentGateway
from billing.domain.errors import PSPDeclined, PSPTransientError
from billing.domain.models import Invoice, Money, Payment


class TestInMemoryInvoiceRepository:
    def test_add_then_get(self):
        repo = InMemoryInvoiceRepository()
        inv = Invoice.create(customer_id="c1", amount=Money(1500))
        repo.add(inv)
        assert repo.get(inv.id) == inv

    def test_get_missing_returns_none(self):
        assert InMemoryInvoiceRepository().get("nope") is None

    def test_save_upserts(self):
        repo = InMemoryInvoiceRepository()
        inv = Invoice.create(customer_id="c1", amount=Money(1500))
        repo.add(inv)
        paid = inv.mark_paid()
        repo.save(paid)
        assert repo.get(inv.id).status.value == "PAID"


class TestInMemoryPaymentRepository:
    def test_add_then_get(self):
        repo = InMemoryPaymentRepository()
        p = Payment.create(invoice_id="i1", amount=Money(1500))
        repo.add(p)
        assert repo.get(p.id) == p

    def test_get_missing_returns_none(self):
        assert InMemoryPaymentRepository().get("nope") is None


class TestInMemoryIdempotencyStore:
    def test_bind_then_get(self):
        store = InMemoryIdempotencyStore()
        store.bind("k1", "pay_1")
        assert store.get("k1") == "pay_1"

    def test_get_unknown_key_returns_none(self):
        assert InMemoryIdempotencyStore().get("k") is None

    def test_first_bind_wins(self):
        store = InMemoryIdempotencyStore()
        store.bind("k1", "pay_1")
        store.bind("k1", "pay_2")  # ignoré : la clé est déjà liée
        assert store.get("k1") == "pay_1"


class TestMockPaymentGateway:
    def test_default_succeeds_with_reference(self):
        gw = MockPaymentGateway()
        result = gw.charge(amount=Money(1500), customer_id="c1", idempotency_key="k1")
        assert result.psp_reference

    def test_can_force_decline(self):
        gw = MockPaymentGateway(behavior="decline")
        with pytest.raises(PSPDeclined):
            gw.charge(amount=Money(1500), customer_id="c1", idempotency_key="k1")

    def test_transient_then_success(self):
        # échoue les 2 premiers appels (transitoire), puis réussit
        gw = MockPaymentGateway(transient_failures=2)
        with pytest.raises(PSPTransientError):
            gw.charge(amount=Money(1500), customer_id="c1", idempotency_key="k1")
        with pytest.raises(PSPTransientError):
            gw.charge(amount=Money(1500), customer_id="c1", idempotency_key="k1")
        result = gw.charge(amount=Money(1500), customer_id="c1", idempotency_key="k1")
        assert result.psp_reference

    def test_records_calls(self):
        gw = MockPaymentGateway()
        gw.charge(amount=Money(1500), customer_id="c1", idempotency_key="k1")
        assert gw.call_count == 1
