"""Port (interface) vers un prestataire de paiement (PSP).

Le domaine/service dépend de cette abstraction, jamais d'un PSP concret.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from billing.domain.models import Money


@dataclass(frozen=True)
class ChargeResult:
    """Résultat d'un débit accepté par le PSP."""

    psp_reference: str


class PaymentGateway(ABC):
    """Contrat d'un PSP capable de débiter un client.

    Implémentations :
      - succès -> retourne un ChargeResult
      - refus définitif -> lève PSPDeclined
      - incident transitoire -> lève PSPTransientError (retryable)
    """

    @abstractmethod
    def charge(self, *, amount: Money, customer_id: str, idempotency_key: str) -> ChargeResult:
        ...
