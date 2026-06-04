import pytest

from billing.domain.errors import ValidationError
from billing.domain.models import Money


class TestMoney:
    def test_creates_valid_amount(self):
        m = Money(amount_cents=1500, currency="EUR")
        assert m.amount_cents == 1500
        assert m.currency == "EUR"

    def test_rejects_zero_amount(self):
        with pytest.raises(ValidationError):
            Money(amount_cents=0, currency="EUR")

    def test_rejects_negative_amount(self):
        with pytest.raises(ValidationError):
            Money(amount_cents=-100, currency="EUR")

    def test_rejects_non_integer_amount(self):
        with pytest.raises(ValidationError):
            Money(amount_cents=10.5, currency="EUR")

    def test_rejects_unsupported_currency(self):
        with pytest.raises(ValidationError):
            Money(amount_cents=1500, currency="USD")

    def test_is_immutable(self):
        m = Money(amount_cents=1500, currency="EUR")
        with pytest.raises(Exception):
            m.amount_cents = 2000

    def test_equality_by_value(self):
        assert Money(1500, "EUR") == Money(1500, "EUR")
        assert Money(1500, "EUR") != Money(1600, "EUR")
