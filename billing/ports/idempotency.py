"""Port (interface) de la dé-duplication par clé d'idempotence.

L'idempotence est un *concern transverse* en bord d'application : elle ne fait
pas partie du cœur métier (débiter une facture). Ce port enregistre seulement
le lien `clé -> paiement déjà produit`, pour qu'un rejeu renvoie le résultat
initial sans re-débiter.

La clé est volontairement opaque (une `str`) : le store ignore d'où elle vient
(header HTTP `Idempotency-Key`, message d'une file, job batch, ...).
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class IdempotencyStore(ABC):
    @abstractmethod
    def get(self, key: str) -> str | None:
        """Renvoie l'id du paiement déjà lié à `key`, ou None si inconnue."""

    @abstractmethod
    def bind(self, key: str, payment_id: str) -> None:
        """Lie `key` au paiement produit.

        Idempotent : le premier lien gagne ; un nouvel appel avec la même clé
        ne réécrit pas le lien existant.
        """
