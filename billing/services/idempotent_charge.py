"""Idempotence d'un débit : un concern transverse, en bord d'application.

Décore `PaymentService` sans que celui-ci ne sache rien d'une clé : une clé
déjà vue renvoie le paiement initial sans re-débiter ; sinon on délègue le
débit puis on lie la clé au paiement produit (succès *ou* échec définitif).

La clé d'idempotence n'existe que :
  - à l'entrée (la route HTTP lit le header `Idempotency-Key`),
  - et ici (ce service + son `IdempotencyStore`).
Le domaine, le repository de paiements et le port PSP l'ignorent totalement.
La clé reste une `str` opaque : remplacer le header HTTP par un id de message
de file ou un job batch ne changerait rien sous cette frontière.
"""

from __future__ import annotations

import logging

from billing.domain.errors import PaymentError, ValidationError
from billing.domain.models import Money, Payment
from billing.ports.idempotency import IdempotencyStore
from billing.ports.repository import PaymentRepository
from billing.services.payment_service import PaymentService

logger = logging.getLogger("billing.payment")


class IdempotentChargeService:
    def __init__(
        self,
        charges: PaymentService,
        store: IdempotencyStore,
        payments: PaymentRepository,
    ) -> None:
        self._charges = charges
        self._store = store
        self._payments = payments

    def charge(
        self, *, idempotency_key: str, invoice_id: str, amount: Money
    ) -> Payment:
        if not idempotency_key:
            raise ValidationError("idempotency_key requise")

        # Rejeu : la clé est déjà liée -> renvoyer le paiement initial.
        bound = self._store.get(idempotency_key)
        if bound is not None:
            logger.info("charge.idempotent_replay", extra={"payment_id": bound})
            return self._payments.get(bound)

        try:
            payment = self._charges.charge(invoice_id=invoice_id, amount=amount)
        except PaymentError as exc:
            # Échec définitif (refus / retries épuisés) : un paiement FAILED a
            # été persisté. On lie la clé pour qu'un rejeu renvoie cet échec
            # sans relancer un débit. Les erreurs de validation (montant,
            # facture absente) ne créent pas de paiement -> pas de lien, le
            # rejeu re-valide normalement.
            if exc.payment_id is not None:
                self._store.bind(idempotency_key, exc.payment_id)
            raise

        self._store.bind(idempotency_key, payment.id)
        return payment
