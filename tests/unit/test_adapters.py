import pytest

from billing.adapters.memory_repo import (
    InMemoryCustomerRepository,
    InMemoryInvoiceRepository,
    InMemoryNotificationRepository,
    InMemoryPaymentRepository,
)
from billing.adapters.mock_psp import MockPaymentGateway
from billing.domain.errors import PSPDeclined, PSPTransientError
from billing.domain.models import (
    Customer,
    Invoice,
    Money,
    Notification,
    NotificationStatus,
    Payment,
)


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
    def test_add_and_lookup_by_idempotency_key(self):
        repo = InMemoryPaymentRepository()
        p = Payment.create(invoice_id="i1", idempotency_key="k1", amount=Money(1500))
        repo.add(p)
        assert repo.get(p.id) == p
        assert repo.get_by_idempotency_key("k1") == p

    def test_lookup_missing_key_returns_none(self):
        assert InMemoryPaymentRepository().get_by_idempotency_key("k") is None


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


class TestInMemoryCustomerRepository:
    def test_add_and_get(self):
        repo = InMemoryCustomerRepository()
        repo.add(Customer(id="cust_1", email="a@b.com"))
        assert repo.get("cust_1").email == "a@b.com"

    def test_get_missing_returns_none(self):
        assert InMemoryCustomerRepository().get("cust_x") is None

    def test_seed_via_constructor(self):
        repo = InMemoryCustomerRepository([Customer(id="cust_1", email="a@b.com")])
        assert repo.get("cust_1") is not None


def _ntf(to="a@b.com"):
    return Notification.create(
        to_email=to, invoice_id="inv_1", amount=Money(1500), psp_reference="ch_1"
    )


class TestInMemoryNotificationRepository:
    def test_add_get_save(self):
        repo = InMemoryNotificationRepository()
        n = _ntf()
        repo.add(n)
        assert repo.get(n.id).status is NotificationStatus.PENDING
        repo.save(n.mark_sent())
        assert repo.get(n.id).status is NotificationStatus.SENT

    def test_list_pending_excludes_non_pending(self):
        repo = InMemoryNotificationRepository()
        pending = _ntf()
        sent = _ntf()
        repo.add(pending)
        repo.add(sent)
        repo.save(sent.mark_sent())
        ids = [n.id for n in repo.list_pending(10)]
        assert pending.id in ids
        assert sent.id not in ids

    def test_list_pending_respects_limit(self):
        repo = InMemoryNotificationRepository()
        for _ in range(5):
            repo.add(_ntf())
        assert len(repo.list_pending(2)) == 2
