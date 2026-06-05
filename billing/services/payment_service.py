"""Orchestration du débit d'une facture.

Responsabilités :
  - idempotence (une idempotency_key = un débit),
  - vérifications métier (facture existe, débitable, montant cohérent),
  - appel PSP avec retry sur erreurs transitoires uniquement,
  - transitions d'état et persistance,
  - logging structuré.

Ne dépend que des ports (PSP, repositories) : testable sans Flask ni réseau.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable

from billing.domain.errors import (
    InvoiceNotFound,
    PSPDeclined,
    PSPTransientError,
    ValidationError,
)
from billing.domain.models import Money, Notification, Payment
from billing.ports.psp import PaymentGateway
from billing.ports.repository import (
    CustomerRepository,
    InvoiceRepository,
    NotificationRepository,
    PaymentRepository,
)

logger = logging.getLogger("billing.payment")


@dataclass(frozen=True)
class RetryPolicy:
    """Politique de retry pour les erreurs transitoires du PSP.

    base_delay est multiplié par 2^(tentative-1) (backoff exponentiel).
    sleep est injectable pour neutraliser l'attente dans les tests.
    """

    max_attempts: int = 3
    base_delay: float = 0.2
    sleep: Callable[[float], None] = time.sleep

    def delay_for(self, attempt: int) -> float:
        return self.base_delay * (2 ** (attempt - 1))


class PaymentService:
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

    def charge(self, invoice_id: str, idempotency_key: str, amount: Money) -> Payment:
        if not idempotency_key:
            raise ValidationError("idempotency_key requise")

        # 1. Idempotence : rejouer renvoie le résultat initial sans re-débiter.
        existing = self._payments.get_by_idempotency_key(idempotency_key)
        if existing is not None:
            logger.info(
                "charge.idempotent_replay",
                extra={"payment_id": existing.id, "idempotency_key": idempotency_key},
            )
            return existing

        # 2. Vérifications métier.
        invoice = self._invoices.get(invoice_id)
        if invoice is None:
            raise InvoiceNotFound(f"facture introuvable: {invoice_id}")
        if amount != invoice.amount:
            raise ValidationError(
                "le montant débité ne correspond pas au montant de la facture"
            )
        invoice.mark_paid()  # lève AlreadyPaid si la facture n'est pas OPEN

        # 3. Création du paiement PENDING, persisté avant l'appel PSP.
        payment = Payment.create(
            invoice_id=invoice.id, idempotency_key=idempotency_key, amount=amount
        )
        self._payments.add(payment)
        logger.info(
            "charge.started",
            extra={"payment_id": payment.id, "invoice_id": invoice.id},
        )

        # 4. Appel PSP avec retry sur erreurs transitoires uniquement.
        payment = self._charge_with_retry(payment, invoice.customer_id)

        # 5. Succès : marquer la facture payée.
        self._invoices.save(invoice.mark_paid())
        logger.info(
            "charge.succeeded",
            extra={
                "payment_id": payment.id,
                "invoice_id": invoice.id,
                "psp_reference": payment.psp_reference,
                "attempts": payment.attempts,
            },
        )

        # 6. Confirmation : dépose une intention de notification (best-effort).
        self._enqueue_confirmation(invoice, payment)
        return payment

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
                    extra={
                        "invoice_id": invoice.id,
                        "customer_id": invoice.customer_id,
                    },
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

    def _charge_with_retry(self, payment: Payment, customer_id: str) -> Payment:
        last_transient: PSPTransientError | None = None
        for attempt in range(1, self._retry.max_attempts + 1):
            payment = payment.record_attempt()
            try:
                result = self._gateway.charge(
                    amount=payment.amount,
                    customer_id=customer_id,
                    idempotency_key=payment.idempotency_key,
                )
            except PSPTransientError as exc:
                last_transient = exc
                logger.warning(
                    "charge.transient_error",
                    extra={
                        "payment_id": payment.id,
                        "attempt": attempt,
                        "max_attempts": self._retry.max_attempts,
                    },
                )
                if attempt < self._retry.max_attempts:
                    self._retry.sleep(self._retry.delay_for(attempt))
                continue
            except PSPDeclined:
                payment = payment.mark_failed()
                self._payments.save(payment)
                logger.warning(
                    "charge.declined",
                    extra={"payment_id": payment.id, "attempt": attempt},
                )
                raise

            payment = payment.mark_succeeded(psp_reference=result.psp_reference)
            self._payments.save(payment)
            return payment

        # Retries épuisés sur erreur transitoire.
        payment = payment.mark_failed()
        self._payments.save(payment)
        logger.error(
            "charge.exhausted_retries",
            extra={"payment_id": payment.id, "attempts": payment.attempts},
        )
        assert last_transient is not None
        raise last_transient
