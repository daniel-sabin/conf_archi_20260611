# Confirmation de débit par email — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Envoyer un vrai email (SMTP) de confirmation après chaque débit de facture réussi, via un outbox persisté et un dispatcher hors du chemin requête.

**Architecture:** Hexagonale existante. `PaymentService.charge()` persiste une *intention de notification* (outbox) en best-effort après succès ; un `NotificationDispatcher` lit l'outbox hors requête et envoie via un `EmailNotifier` (adapter SMTP stdlib). Idempotence préservée : le replay court-circuite avant l'enqueue.

**Tech Stack:** Python 3.11+, Flask, `smtplib` + `email` (stdlib), pytest.

**Conventions repo (à respecter) :** dataclasses frozen + `replace`, `_new_id(prefix)`/`_now()` dans `domain/models.py`, repos in-memory `threading.RLock`, logs structurés `logger.info("event.name", extra={...})`, erreurs métier dans `domain/errors.py`. Lancer les tests : `.venv/bin/python -m pytest`.

---

## File Structure

- Create `billing/ports/notifier.py` — port `EmailNotifier` (transport brut).
- Create `billing/adapters/smtp_notifier.py` — `SmtpEmailNotifier` (stdlib).
- Create `billing/services/notification_dispatcher.py` — `NotificationDispatcher` (lecture outbox + rendu + envoi).
- Create `tests/fakes.py` — `FakeNotifier` partagé par les tests.
- Create `tests/unit/test_notifications.py` — domaine `Customer` / `Notification`.
- Create `tests/unit/test_notification_dispatcher.py`.
- Create `tests/unit/test_smtp_notifier.py`.
- Modify `billing/domain/models.py` — `Customer`, `NotificationStatus`, `Notification`.
- Modify `billing/ports/repository.py` — `CustomerRepository`, `NotificationRepository`.
- Modify `billing/adapters/memory_repo.py` — `InMemoryCustomerRepository`, `InMemoryNotificationRepository`.
- Modify `billing/services/payment_service.py` — enqueue best-effort après succès.
- Modify `billing/config.py` — assemblage + SMTP depuis l'env + dispatcher.
- Modify `billing/api/app.py` — `start_worker` (thread daemon).
- Modify `wsgi.py` — `create_app(start_worker=True)`.
- Modify `tests/unit/test_payment_service.py` — tests d'enqueue.
- Modify `tests/api/test_routes.py` — test d'intégration bout-en-bout.
- Modify `README.md` — section notifications + variables SMTP.

---

## Task 1: Domaine — entité `Customer`

**Files:**
- Modify: `billing/domain/models.py`
- Test: `tests/unit/test_notifications.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/test_notifications.py
import pytest

from billing.domain.errors import ValidationError
from billing.domain.models import Customer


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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/unit/test_notifications.py -v`
Expected: FAIL (`ImportError: cannot import name 'Customer'`).

- [ ] **Step 3: Write minimal implementation**

Dans `billing/domain/models.py`, après la classe `Money` (avant `InvoiceStatus`), ajouter :

```python
@dataclass(frozen=True)
class Customer:
    """Client destinataire des notifications. Email valide non vide."""

    id: str
    email: str

    def __post_init__(self) -> None:
        if not self.id:
            raise ValidationError("customer id requis")
        if not self.email or "@" not in self.email:
            raise ValidationError("email client invalide")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/unit/test_notifications.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add billing/domain/models.py tests/unit/test_notifications.py
git commit -m "feat(domain): ajoute l'entité Customer"
```

---

## Task 2: Domaine — `NotificationStatus` + `Notification`

**Files:**
- Modify: `billing/domain/models.py`
- Test: `tests/unit/test_notifications.py`

- [ ] **Step 1: Write the failing test**

Ajouter dans `tests/unit/test_notifications.py` (compléter les imports en tête) :

```python
from billing.domain.models import Money, Notification, NotificationStatus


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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/unit/test_notifications.py::TestNotification -v`
Expected: FAIL (`cannot import name 'Notification'`).

- [ ] **Step 3: Write minimal implementation**

Dans `billing/domain/models.py`, ajouter à `PaymentStatus` voisin une enum, puis l'entité (après la classe `Payment`) :

```python
class NotificationStatus(str, Enum):
    PENDING = "PENDING"
    SENT = "SENT"
    FAILED = "FAILED"


@dataclass(frozen=True)
class Notification:
    """Entrée d'outbox : intention d'envoi d'un email de confirmation de débit.

    PENDING : à envoyer (inclut les échecs transitoires avec des essais restants).
    SENT    : succès terminal. FAILED : abandon terminal après max_attempts.
    """

    id: str
    to_email: str
    invoice_id: str
    amount: Money
    psp_reference: str
    kind: str = "payment_confirmation"
    status: NotificationStatus = NotificationStatus.PENDING
    attempts: int = 0
    last_error: str | None = None
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    @classmethod
    def create(
        cls, *, to_email: str, invoice_id: str, amount: Money, psp_reference: str
    ) -> "Notification":
        if not to_email:
            raise ValidationError("to_email requis")
        return cls(
            id=_new_id("ntf"),
            to_email=to_email,
            invoice_id=invoice_id,
            amount=amount,
            psp_reference=psp_reference,
        )

    def record_attempt(self) -> "Notification":
        return replace(self, attempts=self.attempts + 1, updated_at=_now())

    def mark_sent(self) -> "Notification":
        return replace(self, status=NotificationStatus.SENT, updated_at=_now())

    def mark_retry(self, error: str) -> "Notification":
        """Échec transitoire : reste PENDING (sera repris), mémorise l'erreur."""
        return replace(self, last_error=error, updated_at=_now())

    def mark_failed(self, error: str) -> "Notification":
        """Abandon définitif après épuisement des essais."""
        return replace(
            self, status=NotificationStatus.FAILED, last_error=error, updated_at=_now()
        )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/unit/test_notifications.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add billing/domain/models.py tests/unit/test_notifications.py
git commit -m "feat(domain): ajoute Notification (outbox) et NotificationStatus"
```

---

## Task 3: Ports — `CustomerRepository`, `NotificationRepository`, `EmailNotifier`

**Files:**
- Modify: `billing/ports/repository.py`
- Create: `billing/ports/notifier.py`

(Pas de test dédié : interfaces abstraites, couvertes par les adapters aux tâches suivantes.)

- [ ] **Step 1: Étendre `billing/ports/repository.py`**

Compléter l'import du domaine et ajouter les deux ports en fin de fichier :

```python
from billing.domain.models import Customer, Invoice, Notification, Payment
```

```python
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
```

- [ ] **Step 2: Créer `billing/ports/notifier.py`**

```python
"""Port (interface) vers un transport d'email.

Le service/dispatcher dépend de cette abstraction, jamais d'un transport concret.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class EmailNotifier(ABC):
    """Contrat d'un transport capable d'envoyer un email simple.

    Implémentations : SMTP (stdlib), API transactionnelle, etc.
    Lève une exception si l'envoi échoue (le dispatcher gère le retry).
    """

    @abstractmethod
    def send(self, *, to: str, subject: str, body: str) -> None: ...
```

- [ ] **Step 3: Run the full suite (rien ne doit casser)**

Run: `.venv/bin/python -m pytest -q`
Expected: PASS (inchangé).

- [ ] **Step 4: Commit**

```bash
git add billing/ports/repository.py billing/ports/notifier.py
git commit -m "feat(ports): CustomerRepository, NotificationRepository, EmailNotifier"
```

---

## Task 4: Adapters in-memory — Customer & Notification repos

**Files:**
- Modify: `billing/adapters/memory_repo.py`
- Test: `tests/unit/test_adapters.py`

- [ ] **Step 1: Write the failing test**

Ajouter dans `tests/unit/test_adapters.py` :

```python
from billing.adapters.memory_repo import (
    InMemoryCustomerRepository,
    InMemoryNotificationRepository,
)
from billing.domain.models import Customer, Money, Notification, NotificationStatus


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
        listed = repo.list_pending(10)
        ids = [n.id for n in listed]
        assert pending.id in ids
        assert sent.id not in ids

    def test_list_pending_respects_limit(self):
        repo = InMemoryNotificationRepository()
        for _ in range(5):
            repo.add(_ntf())
        assert len(repo.list_pending(2)) == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/unit/test_adapters.py -v -k "Customer or Notification"`
Expected: FAIL (`cannot import name 'InMemoryCustomerRepository'`).

- [ ] **Step 3: Write minimal implementation**

Dans `billing/adapters/memory_repo.py`, étendre l'import et ajouter les deux classes :

```python
from billing.domain.models import Customer, Invoice, Notification, Payment
from billing.ports.repository import (
    CustomerRepository,
    InvoiceRepository,
    NotificationRepository,
    PaymentRepository,
)
```

```python
class InMemoryCustomerRepository(CustomerRepository):
    def __init__(self, seed: list[Customer] | None = None) -> None:
        self._items: dict[str, Customer] = {c.id: c for c in (seed or [])}
        self._lock = threading.RLock()

    def add(self, customer: Customer) -> None:
        with self._lock:
            self._items[customer.id] = customer

    def get(self, customer_id: str) -> Customer | None:
        with self._lock:
            return self._items.get(customer_id)


class InMemoryNotificationRepository(NotificationRepository):
    def __init__(self) -> None:
        self._items: dict[str, Notification] = {}
        self._lock = threading.RLock()

    def add(self, notification: Notification) -> None:
        with self._lock:
            self._items[notification.id] = notification

    def get(self, notification_id: str) -> Notification | None:
        with self._lock:
            return self._items.get(notification_id)

    def save(self, notification: Notification) -> None:
        with self._lock:
            self._items[notification.id] = notification

    def list_pending(self, limit: int) -> list[Notification]:
        with self._lock:
            pending = [
                n for n in self._items.values()
                if n.status is NotificationStatus.PENDING
            ]
        pending.sort(key=lambda n: n.created_at)
        return pending[:limit]
```

Ajouter l'import de l'enum en tête : `from billing.domain.models import ... NotificationStatus ...` (compléter la ligne d'import existante pour inclure `NotificationStatus`).

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/unit/test_adapters.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add billing/adapters/memory_repo.py tests/unit/test_adapters.py
git commit -m "feat(adapters): repos in-memory Customer et Notification"
```

---

## Task 5: Adapter SMTP — `SmtpEmailNotifier`

**Files:**
- Create: `billing/adapters/smtp_notifier.py`
- Test: `tests/unit/test_smtp_notifier.py`

- [ ] **Step 1: Write the failing test** (fabrique de connexion factice, sans réseau)

```python
# tests/unit/test_smtp_notifier.py
from billing.adapters.smtp_notifier import SmtpEmailNotifier


class FakeSMTP:
    def __init__(self):
        self.calls = []
        self.sent_messages = []

    def starttls(self):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append(("login", user, password))

    def send_message(self, msg):
        self.calls.append("send_message")
        self.sent_messages.append(msg)

    def quit(self):
        self.calls.append("quit")


def test_send_builds_and_sends_message():
    fake = FakeSMTP()
    notifier = SmtpEmailNotifier(
        host="h", port=25, from_addr="billing@example.com",
        use_tls=False, connection_factory=lambda: fake,
    )

    notifier.send(to="a@b.com", subject="Sujet", body="Corps")

    msg = fake.sent_messages[0]
    assert msg["From"] == "billing@example.com"
    assert msg["To"] == "a@b.com"
    assert msg["Subject"] == "Sujet"
    assert msg.get_content().strip() == "Corps"
    assert "send_message" in fake.calls
    assert "quit" in fake.calls
    assert "starttls" not in fake.calls  # use_tls=False


def test_send_uses_tls_and_login_when_configured():
    fake = FakeSMTP()
    notifier = SmtpEmailNotifier(
        host="h", port=587, from_addr="billing@example.com",
        username="u", password="p", use_tls=True,
        connection_factory=lambda: fake,
    )

    notifier.send(to="a@b.com", subject="S", body="B")

    assert "starttls" in fake.calls
    assert ("login", "u", "p") in fake.calls


def test_quit_called_even_if_send_fails():
    class BoomSMTP(FakeSMTP):
        def send_message(self, msg):
            raise RuntimeError("boom")

    fake = BoomSMTP()
    notifier = SmtpEmailNotifier(
        host="h", port=25, from_addr="f@x.com", use_tls=False,
        connection_factory=lambda: fake,
    )
    try:
        notifier.send(to="a@b.com", subject="S", body="B")
    except RuntimeError:
        pass
    assert "quit" in fake.calls
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/unit/test_smtp_notifier.py -v`
Expected: FAIL (module inexistant).

- [ ] **Step 3: Write minimal implementation**

```python
# billing/adapters/smtp_notifier.py
"""Adapter SMTP réel (stdlib) du port EmailNotifier.

Construit un email texte et l'envoie via smtplib. La fabrique de connexion est
injectable pour tester la construction du message sans serveur SMTP.
À configurer via l'environnement (voir billing/config.py).
"""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from typing import Callable

from billing.ports.notifier import EmailNotifier

logger = logging.getLogger("billing.notifier")


class SmtpEmailNotifier(EmailNotifier):
    def __init__(
        self,
        host: str,
        port: int,
        from_addr: str,
        *,
        username: str | None = None,
        password: str | None = None,
        use_tls: bool = True,
        connection_factory: Callable[[], smtplib.SMTP] | None = None,
    ) -> None:
        self._host = host
        self._port = port
        self._from = from_addr
        self._username = username
        self._password = password
        self._use_tls = use_tls
        self._connect = connection_factory or (lambda: smtplib.SMTP(host, port))

    def send(self, *, to: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"] = self._from
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)

        conn = self._connect()
        try:
            if self._use_tls:
                conn.starttls()
            if self._username:
                conn.login(self._username, self._password)
            conn.send_message(msg)
        finally:
            conn.quit()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/unit/test_smtp_notifier.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add billing/adapters/smtp_notifier.py tests/unit/test_smtp_notifier.py
git commit -m "feat(adapters): SmtpEmailNotifier (stdlib, transport injectable)"
```

---

## Task 6: `PaymentService` — enqueue best-effort après succès

**Files:**
- Modify: `billing/services/payment_service.py`
- Test: `tests/unit/test_payment_service.py`

L'enqueue ne doit jamais faire échouer un débit. `customers`/`notifications` sont optionnels (kw-only) pour préserver les appels existants `PaymentService(invoices, payments, gateway, retry_policy=...)`.

- [ ] **Step 1: Write the failing test**

Ajouter en tête de `tests/unit/test_payment_service.py` les imports et un helper, puis la classe de tests :

```python
from billing.adapters.memory_repo import (
    InMemoryCustomerRepository,
    InMemoryNotificationRepository,
)
from billing.domain.models import Customer, Notification, NotificationStatus


def make_service_with_notifications(gateway=None, with_customer=True):
    invoices = InMemoryInvoiceRepository()
    payments = InMemoryPaymentRepository()
    customers = InMemoryCustomerRepository()
    notifications = InMemoryNotificationRepository()
    gateway = gateway or MockPaymentGateway()
    policy = RetryPolicy(max_attempts=3, base_delay=0.0, sleep=lambda _: None)
    if with_customer:
        customers.add(Customer(id="cust_1", email="client@example.com"))
    service = PaymentService(
        invoices, payments, gateway, retry_policy=policy,
        customers=customers, notifications=notifications,
    )
    return service, invoices, payments, notifications


class TestNotificationEnqueue:
    def test_successful_charge_enqueues_pending_notification(self):
        service, invoices, payments, notifications = make_service_with_notifications()
        inv = open_invoice(invoices)

        payment = service.charge(inv.id, idempotency_key="k1", amount=inv.amount)

        pending = notifications.list_pending(10)
        assert len(pending) == 1
        n = pending[0]
        assert n.status is NotificationStatus.PENDING
        assert n.to_email == "client@example.com"
        assert n.invoice_id == inv.id
        assert n.psp_reference == payment.psp_reference
        assert n.amount == inv.amount

    def test_declined_charge_enqueues_nothing(self):
        service, invoices, payments, notifications = make_service_with_notifications(
            gateway=MockPaymentGateway(behavior="decline")
        )
        inv = open_invoice(invoices)
        with pytest.raises(PSPDeclined):
            service.charge(inv.id, idempotency_key="k1", amount=inv.amount)
        assert notifications.list_pending(10) == []

    def test_exhausted_retries_enqueues_nothing(self):
        service, invoices, payments, notifications = make_service_with_notifications(
            gateway=MockPaymentGateway(transient_failures=10)
        )
        inv = open_invoice(invoices)
        with pytest.raises(PSPTransientError):
            service.charge(inv.id, idempotency_key="k1", amount=inv.amount)
        assert notifications.list_pending(10) == []

    def test_idempotent_replay_enqueues_once(self):
        service, invoices, payments, notifications = make_service_with_notifications()
        inv = open_invoice(invoices)
        service.charge(inv.id, idempotency_key="k1", amount=inv.amount)
        service.charge(inv.id, idempotency_key="k1", amount=inv.amount)
        assert len(notifications.list_pending(10)) == 1

    def test_missing_customer_does_not_break_charge(self):
        service, invoices, payments, notifications = make_service_with_notifications(
            with_customer=False
        )
        inv = open_invoice(invoices)
        payment = service.charge(inv.id, idempotency_key="k1", amount=inv.amount)
        assert payment.status is PaymentStatus.SUCCEEDED
        assert notifications.list_pending(10) == []

    def test_enqueue_failure_does_not_break_charge(self):
        service, invoices, payments, notifications = make_service_with_notifications()

        def boom(_):
            raise RuntimeError("outbox down")

        notifications.add = boom  # simule une panne de l'outbox
        inv = open_invoice(invoices)
        payment = service.charge(inv.id, idempotency_key="k1", amount=inv.amount)
        assert payment.status is PaymentStatus.SUCCEEDED
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/unit/test_payment_service.py::TestNotificationEnqueue -v`
Expected: FAIL (`PaymentService` n'accepte pas `customers`/`notifications`).

- [ ] **Step 3: Write minimal implementation**

Dans `billing/services/payment_service.py` :

Compléter les imports :

```python
from billing.domain.models import Money, Notification, Payment
from billing.ports.notifier import EmailNotifier  # noqa: F401  (cohérence du module ports)
from billing.ports.repository import (
    CustomerRepository,
    InvoiceRepository,
    NotificationRepository,
    PaymentRepository,
)
```

Modifier `__init__` :

```python
    def __init__(
        self,
        invoices: InvoiceRepository,
        payments: PaymentRepository,
        gateway: PaymentGateway,
        retry_policy: RetryPolicy | None = None,
        *,
        customers: CustomerRepository | None = None,
        notifications: NotificationRepository | None = None,
    ) -> None:
        self._invoices = invoices
        self._payments = payments
        self._gateway = gateway
        self._retry = retry_policy or RetryPolicy()
        self._customers = customers
        self._notifications = notifications
```

Dans `charge`, juste avant `return payment` (après le log `charge.succeeded`), insérer :

```python
        self._enqueue_confirmation(invoice, payment)
        return payment
```

Ajouter la méthode privée (best-effort, jamais fatale) :

```python
    def _enqueue_confirmation(self, invoice, payment: Payment) -> None:
        """Persiste une intention de notification (outbox). Best-effort : toute
        erreur est loggée mais n'interrompt jamais le débit déjà réussi."""
        if self._customers is None or self._notifications is None:
            return
        try:
            customer = self._customers.get(invoice.customer_id)
            if customer is None or not customer.email:
                logger.warning(
                    "notification.skipped_no_customer",
                    extra={"invoice_id": invoice.id, "customer_id": invoice.customer_id},
                )
                return
            notification = Notification.create(
                to_email=customer.email,
                invoice_id=invoice.id,
                amount=payment.amount,
                psp_reference=payment.psp_reference,
            )
            self._notifications.add(notification)
            logger.info(
                "notification.enqueued",
                extra={"notification_id": notification.id, "invoice_id": invoice.id},
            )
        except Exception:
            logger.exception(
                "notification.enqueue_failed", extra={"invoice_id": invoice.id}
            )
```

- [ ] **Step 4: Run tests to verify they pass (et que l'existant ne casse pas)**

Run: `.venv/bin/python -m pytest tests/unit/test_payment_service.py -v`
Expected: PASS (anciens + nouveaux tests).

- [ ] **Step 5: Commit**

```bash
git add billing/services/payment_service.py tests/unit/test_payment_service.py
git commit -m "feat(services): enqueue best-effort de la confirmation après débit"
```

---

## Task 7: `NotificationDispatcher`

**Files:**
- Create: `billing/services/notification_dispatcher.py`
- Create: `tests/fakes.py`
- Test: `tests/unit/test_notification_dispatcher.py`

- [ ] **Step 1: Créer le faux notifier partagé `tests/fakes.py`**

```python
"""Doublures de test partagées."""

from __future__ import annotations

from billing.ports.notifier import EmailNotifier


class FakeNotifier(EmailNotifier):
    """Enregistre les emails envoyés ; peut simuler des échecs d'envoi.

    fail_times : nombre d'échecs avant de réussir.
    fail_forever : échoue à chaque appel.
    """

    def __init__(self, fail_times: int = 0, fail_forever: bool = False) -> None:
        self.sent: list[dict] = []
        self._fail_times = fail_times
        self._fail_forever = fail_forever

    def send(self, *, to: str, subject: str, body: str) -> None:
        if self._fail_forever or self._fail_times > 0:
            self._fail_times -= 1
            raise RuntimeError("smtp indisponible")
        self.sent.append({"to": to, "subject": subject, "body": body})
```

- [ ] **Step 2: Write the failing test**

```python
# tests/unit/test_notification_dispatcher.py
from billing.adapters.memory_repo import InMemoryNotificationRepository
from billing.domain.models import Money, Notification, NotificationStatus
from billing.services.notification_dispatcher import NotificationDispatcher
from tests.fakes import FakeNotifier


def _repo_with_pending(n=1):
    repo = InMemoryNotificationRepository()
    created = []
    for i in range(n):
        ntf = Notification.create(
            to_email=f"client{i}@example.com",
            invoice_id=f"inv_{i}",
            amount=Money(1500),
            psp_reference=f"ch_{i}",
        )
        repo.add(ntf)
        created.append(ntf)
    return repo, created


class TestDispatch:
    def test_sends_pending_and_marks_sent(self):
        repo, [ntf] = _repo_with_pending(1)
        notifier = FakeNotifier()
        dispatcher = NotificationDispatcher(repo, notifier)

        count = dispatcher.dispatch_pending()

        assert count == 1
        assert notifier.sent[0]["to"] == "client0@example.com"
        assert "ch_0" in notifier.sent[0]["body"]
        assert repo.get(ntf.id).status is NotificationStatus.SENT

    def test_sent_notifications_not_resent(self):
        repo, [ntf] = _repo_with_pending(1)
        notifier = FakeNotifier()
        dispatcher = NotificationDispatcher(repo, notifier)
        dispatcher.dispatch_pending()
        count = dispatcher.dispatch_pending()
        assert count == 0
        assert len(notifier.sent) == 1

    def test_transient_failure_stays_pending_then_retried(self):
        repo, [ntf] = _repo_with_pending(1)
        notifier = FakeNotifier(fail_times=1)
        dispatcher = NotificationDispatcher(repo, notifier, max_attempts=3)

        # 1er passage : échoue, reste PENDING avec last_error, attempts=1
        assert dispatcher.dispatch_pending() == 0
        after_first = repo.get(ntf.id)
        assert after_first.status is NotificationStatus.PENDING
        assert after_first.attempts == 1
        assert after_first.last_error == "smtp indisponible"

        # 2e passage : réussit
        assert dispatcher.dispatch_pending() == 1
        assert repo.get(ntf.id).status is NotificationStatus.SENT

    def test_gives_up_after_max_attempts(self):
        repo, [ntf] = _repo_with_pending(1)
        notifier = FakeNotifier(fail_forever=True)
        dispatcher = NotificationDispatcher(repo, notifier, max_attempts=2)

        dispatcher.dispatch_pending()  # attempt 1 -> PENDING
        dispatcher.dispatch_pending()  # attempt 2 -> FAILED (terminal)
        failed = repo.get(ntf.id)
        assert failed.status is NotificationStatus.FAILED
        assert failed.attempts == 2

        # plus jamais repris
        assert dispatcher.dispatch_pending() == 0

    def test_respects_batch_size(self):
        repo, _ = _repo_with_pending(5)
        notifier = FakeNotifier()
        dispatcher = NotificationDispatcher(repo, notifier, batch_size=2)
        assert dispatcher.dispatch_pending() == 2
```

- [ ] **Step 3: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/unit/test_notification_dispatcher.py -v`
Expected: FAIL (module inexistant).

- [ ] **Step 4: Write minimal implementation**

```python
# billing/services/notification_dispatcher.py
"""Dispatcher d'outbox : lit les notifications PENDING et les envoie.

Tourne hors du chemin requête (thread daemon en runtime, appelé directement
dans les tests). Gère le retry : un échec transitoire laisse la notification
PENDING (reprise au prochain passage) jusqu'à max_attempts, puis FAILED.
Le rendu du contenu (présentation) vit ici, pas dans le domaine.
"""

from __future__ import annotations

import logging

from billing.domain.models import Notification
from billing.ports.notifier import EmailNotifier
from billing.ports.repository import NotificationRepository

logger = logging.getLogger("billing.notifier")


class NotificationDispatcher:
    def __init__(
        self,
        notifications: NotificationRepository,
        notifier: EmailNotifier,
        *,
        max_attempts: int = 3,
        batch_size: int = 20,
    ) -> None:
        self._notifications = notifications
        self._notifier = notifier
        self._max_attempts = max_attempts
        self._batch_size = batch_size

    def dispatch_pending(self) -> int:
        """Envoie les notifications PENDING (jusqu'à batch_size).
        Renvoie le nombre d'envois réussis."""
        sent = 0
        for notification in self._notifications.list_pending(self._batch_size):
            notification = notification.record_attempt()
            try:
                subject, body = self._render(notification)
                self._notifier.send(
                    to=notification.to_email, subject=subject, body=body
                )
            except Exception as exc:  # noqa: BLE001 — best-effort, on log et on continue
                if notification.attempts >= self._max_attempts:
                    self._notifications.save(notification.mark_failed(str(exc)))
                    logger.error(
                        "notification.giving_up",
                        extra={
                            "notification_id": notification.id,
                            "attempts": notification.attempts,
                        },
                    )
                else:
                    self._notifications.save(notification.mark_retry(str(exc)))
                    logger.warning(
                        "notification.send_failed",
                        extra={
                            "notification_id": notification.id,
                            "attempt": notification.attempts,
                        },
                    )
                continue

            self._notifications.save(notification.mark_sent())
            logger.info(
                "notification.sent",
                extra={"notification_id": notification.id, "to": notification.to_email},
            )
            sent += 1
        return sent

    def _render(self, notification: Notification) -> tuple[str, str]:
        amount = notification.amount
        montant = f"{amount.amount_cents / 100:.2f} {amount.currency}"
        subject = f"Confirmation de paiement — facture {notification.invoice_id}"
        body = (
            "Bonjour,\n\n"
            f"Nous confirmons le débit de {montant} pour la facture "
            f"{notification.invoice_id}.\n"
            f"Référence de paiement : {notification.psp_reference}.\n\n"
            "Merci de votre confiance."
        )
        return subject, body
```

- [ ] **Step 5: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/unit/test_notification_dispatcher.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add billing/services/notification_dispatcher.py tests/fakes.py tests/unit/test_notification_dispatcher.py
git commit -m "feat(services): NotificationDispatcher (envoi outbox + retry + rendu)"
```

---

## Task 8: Composition root — `config.py`

**Files:**
- Modify: `billing/config.py`
- Test: `tests/unit/test_config.py` (nouveau, léger)

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/test_config.py
from billing.adapters.smtp_notifier import SmtpEmailNotifier
from billing.config import build_dependencies
from billing.services.notification_dispatcher import NotificationDispatcher
from tests.fakes import FakeNotifier


def test_build_dependencies_wires_notifications():
    deps = build_dependencies(retry_base_delay=0.0)
    assert deps.customers is not None
    assert deps.notifications is not None
    assert isinstance(deps.dispatcher, NotificationDispatcher)
    # transport SMTP réel par défaut
    assert isinstance(deps.notifier, SmtpEmailNotifier)


def test_build_dependencies_accepts_injected_notifier():
    fake = FakeNotifier()
    deps = build_dependencies(notifier=fake, retry_base_delay=0.0)
    assert deps.notifier is fake
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/unit/test_config.py -v`
Expected: FAIL (`Dependencies` n'a pas `customers`/`notifications`/`dispatcher`).

- [ ] **Step 3: Write minimal implementation**

Réécrire `billing/config.py` :

```python
"""Composition root : assemble les dépendances de l'application.

C'est le seul endroit qui connaît les implémentations concrètes (adapters).
Le reste du code ne dépend que des interfaces (ports).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from billing.adapters.memory_repo import (
    InMemoryCustomerRepository,
    InMemoryInvoiceRepository,
    InMemoryNotificationRepository,
    InMemoryPaymentRepository,
)
from billing.adapters.mock_psp import MockPaymentGateway
from billing.adapters.smtp_notifier import SmtpEmailNotifier
from billing.ports.notifier import EmailNotifier
from billing.ports.psp import PaymentGateway
from billing.ports.repository import (
    CustomerRepository,
    InvoiceRepository,
    NotificationRepository,
    PaymentRepository,
)
from billing.services.invoice_service import InvoiceService
from billing.services.notification_dispatcher import NotificationDispatcher
from billing.services.payment_service import PaymentService, RetryPolicy


@dataclass(frozen=True)
class Dependencies:
    invoices: InvoiceRepository
    payments: PaymentRepository
    customers: CustomerRepository
    notifications: NotificationRepository
    gateway: PaymentGateway
    notifier: EmailNotifier
    invoice_service: InvoiceService
    payment_service: PaymentService
    dispatcher: NotificationDispatcher


def _smtp_notifier_from_env() -> SmtpEmailNotifier:
    return SmtpEmailNotifier(
        host=os.environ.get("SMTP_HOST", "localhost"),
        port=int(os.environ.get("SMTP_PORT", "1025")),
        from_addr=os.environ.get("SMTP_FROM", "billing@example.com"),
        username=os.environ.get("SMTP_USERNAME") or None,
        password=os.environ.get("SMTP_PASSWORD") or None,
        use_tls=os.environ.get("SMTP_USE_TLS", "false").lower() in ("1", "true", "yes"),
    )


def build_dependencies(
    gateway: PaymentGateway | None = None,
    *,
    notifier: EmailNotifier | None = None,
    max_attempts: int = 3,
    retry_base_delay: float = 0.2,
) -> Dependencies:
    invoices = InMemoryInvoiceRepository()
    payments = InMemoryPaymentRepository()
    customers = InMemoryCustomerRepository()
    notifications = InMemoryNotificationRepository()
    gateway = gateway or MockPaymentGateway()
    notifier = notifier or _smtp_notifier_from_env()
    retry = RetryPolicy(max_attempts=max_attempts, base_delay=retry_base_delay)

    payment_service = PaymentService(
        invoices,
        payments,
        gateway,
        retry_policy=retry,
        customers=customers,
        notifications=notifications,
    )
    dispatcher = NotificationDispatcher(
        notifications, notifier, max_attempts=max_attempts
    )

    return Dependencies(
        invoices=invoices,
        payments=payments,
        customers=customers,
        notifications=notifications,
        gateway=gateway,
        notifier=notifier,
        invoice_service=InvoiceService(invoices),
        payment_service=payment_service,
        dispatcher=dispatcher,
    )
```

- [ ] **Step 4: Run test to verify it passes (+ suite complète)**

Run: `.venv/bin/python -m pytest tests/unit/test_config.py -v && .venv/bin/python -m pytest -q`
Expected: PASS partout.

- [ ] **Step 5: Commit**

```bash
git add billing/config.py tests/unit/test_config.py
git commit -m "feat(config): assemble outbox, notifier SMTP (env) et dispatcher"
```

---

## Task 9: Runtime worker — `app.py` + `wsgi.py`

**Files:**
- Modify: `billing/api/app.py`
- Modify: `wsgi.py`

Le worker n'est jamais démarré en test (`start_worker=False` par défaut).

- [ ] **Step 1: Modifier `create_app` dans `billing/api/app.py`**

Ajouter les imports en tête :

```python
import threading
import time

from billing.services.notification_dispatcher import NotificationDispatcher
```

Modifier la signature et le corps :

```python
def create_app(deps: Dependencies | None = None, *, start_worker: bool = False) -> Flask:
    app = Flask(__name__)
    deps = deps or build_dependencies()
    app.register_blueprint(make_blueprint(deps))
    _register_error_handlers(app)
    if start_worker:
        _start_notification_worker(deps.dispatcher)
    return app
```

Ajouter la fonction worker (thread daemon de polling) :

```python
def _start_notification_worker(
    dispatcher: NotificationDispatcher, interval: float = 2.0
) -> threading.Thread:
    log = logging.getLogger("billing.notifier")

    def loop() -> None:
        while True:
            try:
                dispatcher.dispatch_pending()
            except Exception:  # noqa: BLE001 — le worker ne doit jamais mourir
                log.exception("notification.worker_error")
            time.sleep(interval)

    thread = threading.Thread(target=loop, name="notification-worker", daemon=True)
    thread.start()
    log.info("notification.worker_started", extra={"interval": interval})
    return thread
```

- [ ] **Step 2: Modifier `wsgi.py`**

```python
from billing.api.app import create_app

app = create_app(start_worker=True)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
```

(Conserver le docstring existant en tête du fichier.)

- [ ] **Step 3: Run the full suite (worker non démarré en test)**

Run: `.venv/bin/python -m pytest -q`
Expected: PASS (inchangé — aucun thread lancé).

- [ ] **Step 4: Commit**

```bash
git add billing/api/app.py wsgi.py
git commit -m "feat(api): worker daemon de notifications (opt-in via start_worker)"
```

---

## Task 10: Test d'intégration API + documentation

**Files:**
- Modify: `tests/api/test_routes.py`
- Modify: `README.md`

- [ ] **Step 1: Write the failing integration test**

Ajouter dans `tests/api/test_routes.py` (compléter les imports en tête) :

```python
from billing.domain.models import Customer
from tests.fakes import FakeNotifier
```

```python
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
```

- [ ] **Step 2: Run test to verify it fails / passes**

Run: `.venv/bin/python -m pytest tests/api/test_routes.py::TestChargeSendsConfirmation -v`
Expected: PASS (toute la chaîne est déjà implémentée ; ce test verrouille le comportement bout-en-bout). Si FAIL, corriger la régression révélée avant de continuer.

- [ ] **Step 3: Run the FULL suite**

Run: `.venv/bin/python -m pytest -q`
Expected: PASS — tous les tests (anciens 46 + nouveaux).

- [ ] **Step 4: Mettre à jour `README.md`**

Dans la section **Robustesse**, ajouter une puce :

```markdown
- **Notifications** — après un débit réussi, une confirmation est déposée dans un
  *outbox* puis envoyée par email (SMTP) par un worker hors requête ; l'échec
  d'envoi n'impacte jamais le débit, et le replay idempotent n'envoie pas de doublon.
```

Ajouter une section après **Endpoints** :

```markdown
## Notifications (email de confirmation)

Après chaque débit réussi, `PaymentService` dépose une notification dans un outbox
(`NotificationRepository`). Un `NotificationDispatcher` l'envoie via SMTP, hors du
chemin requête (thread daemon démarré par `wsgi.py`). Best-effort : un échec SMTP
est retryé (jusqu'à `max_attempts`) sans jamais faire échouer le débit.

Configuration SMTP via l'environnement :

| Variable | Défaut | Rôle |
|---|---|---|
| `SMTP_HOST` | `localhost` | Hôte SMTP (ex. Mailpit en dev) |
| `SMTP_PORT` | `1025` | Port SMTP |
| `SMTP_FROM` | `billing@example.com` | Expéditeur |
| `SMTP_USERNAME` | _(vide)_ | Login (optionnel) |
| `SMTP_PASSWORD` | _(vide)_ | Mot de passe (optionnel) |
| `SMTP_USE_TLS` | `false` | STARTTLS (`true`/`false`) |

En dev, lancer un serveur SMTP de capture (ex. [Mailpit](https://github.com/axllent/mailpit))
sur `localhost:1025` pour visualiser les emails.
```

- [ ] **Step 5: Commit**

```bash
git add tests/api/test_routes.py README.md
git commit -m "test(api): confirmation email bout-en-bout + doc notifications"
```

---

## Self-Review (effectué)

- **Couverture du spec :** Customer (T1) · Notification/outbox (T2) · ports (T3) · adapters in-memory (T4) · SMTP réel (T5) · enqueue best-effort + idempotence (T6) · dispatcher + retry + rendu (T7) · config/env/injection (T8) · worker daemon (T9) · intégration + doc (T10). Tous les éléments du spec sont couverts.
- **Précision sur le retry (levée d'ambiguïté du spec) :** un échec transitoire laisse la notification **PENDING** (`mark_retry`) tant que `attempts < max_attempts` ; elle passe **FAILED** (`mark_failed`, terminal) seulement à l'épuisement. `list_pending` ne renvoie que les PENDING → pas de renvoi des SENT/FAILED.
- **Cohérence des types :** `Notification.create(*, to_email, invoice_id, amount, psp_reference)`, méthodes `record_attempt`/`mark_sent`/`mark_retry`/`mark_failed`, `EmailNotifier.send(*, to, subject, body)`, `NotificationDispatcher.dispatch_pending() -> int`, `Dependencies` étendu — identiques d'une tâche à l'autre.
- **Compat ascendante :** `PaymentService` reçoit `customers`/`notifications` en kw-only optionnels ; `build_dependencies(gateway=..., retry_base_delay=...)` conserve sa signature → les 46 tests existants restent verts.
```
