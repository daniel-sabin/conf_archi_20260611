import pytest

from billing.domain.errors import ValidationError
from billing.domain.models import Customer, Money, Notification, NotificationStatus


class TestCustomer:
    def test_valid_customer(self):
        c = Customer(id="cust_1", email="a@b.com")
        assert c.id == "cust_1"
        assert c.email == "a@b.com"

    def test_empty_email_rejected(self):
        with pytest.raises(ValidationError):
            Customer(id="cust_1", email="")

    def test_email_without_at_rejected(self):
        with pytest.raises(ValidationError):
            Customer(id="cust_1", email="not-an-email")


class TestNotification:
    def _make(self):
        return Notification.create(
            to_email="a@b.com",
            invoice_id="inv_1",
            amount=Money(1500),
            psp_reference="ch_123",
        )

    def test_create_is_pending(self):
        n = self._make()
        assert n.id.startswith("ntf_")
        assert n.status is NotificationStatus.PENDING
        assert n.attempts == 0
        assert n.last_error is None
        assert n.kind == "payment_confirmation"
        assert n.to_email == "a@b.com"
        assert n.amount == Money(1500)
        assert n.psp_reference == "ch_123"

    def test_create_requires_to_email(self):
        with pytest.raises(ValidationError):
            Notification.create(
                to_email="", invoice_id="inv_1", amount=Money(1500), psp_reference="ch_1"
            )

    def test_record_attempt_increments(self):
        n = self._make().record_attempt()
        assert n.attempts == 1
        assert n.status is NotificationStatus.PENDING

    def test_mark_sent(self):
        n = self._make().mark_sent()
        assert n.status is NotificationStatus.SENT

    def test_mark_retry_keeps_pending_with_error(self):
        n = self._make().record_attempt().mark_retry("smtp down")
        assert n.status is NotificationStatus.PENDING
        assert n.last_error == "smtp down"

    def test_mark_failed_is_terminal(self):
        n = self._make().mark_failed("smtp down")
        assert n.status is NotificationStatus.FAILED
        assert n.last_error == "smtp down"
