import pytest

from billing.adapters.mock_psp import MockPaymentGateway
from billing.api.app import create_app
from billing.config import build_dependencies
from billing.domain.models import Customer
from tests.fakes import FakeNotifier


@pytest.fixture
def client_factory():
    def _make(gateway=None):
        deps = build_dependencies(gateway=gateway, retry_base_delay=0.0)
        app = create_app(deps)
        app.testing = True
        return app.test_client(), deps

    return _make


@pytest.fixture
def client(client_factory):
    c, _ = client_factory()
    return c


def create_invoice(client, amount_cents=1500, currency="EUR"):
    resp = client.post(
        "/invoices",
        json={"customer_id": "cust_1", "amount_cents": amount_cents, "currency": currency},
    )
    return resp


class TestCreateInvoice:
    def test_creates_invoice(self, client):
        resp = create_invoice(client)
        assert resp.status_code == 201
        body = resp.get_json()
        assert body["status"] == "OPEN"
        assert body["amount_cents"] == 1500
        assert body["id"].startswith("inv_")

    def test_invalid_amount_returns_422(self, client):
        resp = create_invoice(client, amount_cents=0)
        assert resp.status_code == 422


class TestGetInvoice:
    def test_get_existing(self, client):
        inv_id = create_invoice(client).get_json()["id"]
        resp = client.get(f"/invoices/{inv_id}")
        assert resp.status_code == 200
        assert resp.get_json()["id"] == inv_id

    def test_get_missing_returns_404(self, client):
        assert client.get("/invoices/inv_nope").status_code == 404


class TestChargeInvoice:
    def test_charge_succeeds_returns_200_paid(self, client):
        inv_id = create_invoice(client).get_json()["id"]
        resp = client.post(
            f"/invoices/{inv_id}/charge",
            json={"amount_cents": 1500, "currency": "EUR"},
            headers={"Idempotency-Key": "k1"},
        )
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["status"] == "SUCCEEDED"
        assert body["psp_reference"]
        # facture passée à PAID
        assert client.get(f"/invoices/{inv_id}").get_json()["status"] == "PAID"

    def test_charge_missing_invoice_returns_404(self, client):
        resp = client.post(
            "/invoices/inv_nope/charge",
            json={"amount_cents": 1500, "currency": "EUR"},
            headers={"Idempotency-Key": "k1"},
        )
        assert resp.status_code == 404

    def test_charge_without_idempotency_key_returns_422(self, client):
        inv_id = create_invoice(client).get_json()["id"]
        resp = client.post(
            f"/invoices/{inv_id}/charge",
            json={"amount_cents": 1500, "currency": "EUR"},
        )
        assert resp.status_code == 422

    def test_charge_amount_mismatch_returns_422(self, client):
        inv_id = create_invoice(client).get_json()["id"]
        resp = client.post(
            f"/invoices/{inv_id}/charge",
            json={"amount_cents": 9999, "currency": "EUR"},
            headers={"Idempotency-Key": "k1"},
        )
        assert resp.status_code == 422

    def test_charge_already_paid_returns_409(self, client):
        inv_id = create_invoice(client).get_json()["id"]
        client.post(
            f"/invoices/{inv_id}/charge",
            json={"amount_cents": 1500, "currency": "EUR"},
            headers={"Idempotency-Key": "k1"},
        )
        resp = client.post(
            f"/invoices/{inv_id}/charge",
            json={"amount_cents": 1500, "currency": "EUR"},
            headers={"Idempotency-Key": "k2"},
        )
        assert resp.status_code == 409

    def test_idempotent_replay_returns_same_payment(self, client):
        inv_id = create_invoice(client).get_json()["id"]
        headers = {"Idempotency-Key": "k1"}
        body = {"amount_cents": 1500, "currency": "EUR"}
        first = client.post(f"/invoices/{inv_id}/charge", json=body, headers=headers)
        second = client.post(f"/invoices/{inv_id}/charge", json=body, headers=headers)
        assert first.status_code == 200
        assert second.status_code == 200
        assert first.get_json()["id"] == second.get_json()["id"]

    def test_declined_returns_402(self, client_factory):
        client, _ = client_factory(gateway=MockPaymentGateway(behavior="decline"))
        inv_id = create_invoice(client).get_json()["id"]
        resp = client.post(
            f"/invoices/{inv_id}/charge",
            json={"amount_cents": 1500, "currency": "EUR"},
            headers={"Idempotency-Key": "k1"},
        )
        assert resp.status_code == 402

    def test_transient_exhausted_returns_502(self, client_factory):
        client, _ = client_factory(gateway=MockPaymentGateway(transient_failures=10))
        inv_id = create_invoice(client).get_json()["id"]
        resp = client.post(
            f"/invoices/{inv_id}/charge",
            json={"amount_cents": 1500, "currency": "EUR"},
            headers={"Idempotency-Key": "k1"},
        )
        assert resp.status_code == 502


class TestGetPayment:
    def test_get_payment(self, client):
        inv_id = create_invoice(client).get_json()["id"]
        pay_id = client.post(
            f"/invoices/{inv_id}/charge",
            json={"amount_cents": 1500, "currency": "EUR"},
            headers={"Idempotency-Key": "k1"},
        ).get_json()["id"]
        resp = client.get(f"/payments/{pay_id}")
        assert resp.status_code == 200
        assert resp.get_json()["id"] == pay_id

    def test_get_missing_payment_returns_404(self, client):
        assert client.get("/payments/pay_nope").status_code == 404


class TestChargeSendsConfirmation:
    def test_confirmation_email_sent_after_charge(self):
        fake = FakeNotifier()
        deps = build_dependencies(notifier=fake, retry_base_delay=0.0)
        deps.customers.add(Customer(id="cust_1", email="client@example.com"))
        app = create_app(deps)
        app.testing = True
        client = app.test_client()

        inv_id = client.post(
            "/invoices",
            json={"customer_id": "cust_1", "amount_cents": 1500, "currency": "EUR"},
        ).get_json()["id"]
        resp = client.post(
            f"/invoices/{inv_id}/charge",
            json={"amount_cents": 1500, "currency": "EUR"},
            headers={"Idempotency-Key": "k1"},
        )
        assert resp.status_code == 200  # débit inchangé

        # l'email part hors requête : on déclenche le dispatcher manuellement
        assert deps.dispatcher.dispatch_pending() == 1
        assert len(fake.sent) == 1
        assert fake.sent[0]["to"] == "client@example.com"
        assert str(inv_id) in fake.sent[0]["body"]
