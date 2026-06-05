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
