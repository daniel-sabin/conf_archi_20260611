"""Erreurs métier du domaine billing.

Chaque erreur est mappée vers un code HTTP par la couche API.
"""


class BillingError(Exception):
    """Racine des erreurs métier."""


class ValidationError(BillingError):
    """Entrée invalide (montant, devise, etc.) -> 422."""


class InvoiceNotFound(BillingError):
    """Facture introuvable -> 404."""


class AlreadyPaid(BillingError):
    """Facture déjà payée ou dans un état non débitable -> 409."""


class PaymentError(BillingError):
    """Racine des erreurs liées au paiement / PSP.

    Lorsqu'elle est levée par l'orchestration d'un débit, `payment_id`
    référence le paiement (FAILED) déjà persisté. La couche d'idempotence,
    en bord d'application, s'en sert pour lier la clé à ce paiement : ainsi
    un rejeu renvoie le même résultat sans re-débiter. Le cœur métier, lui,
    ignore tout de cette clé.
    """

    def __init__(self, *args: object, payment_id: str | None = None) -> None:
        super().__init__(*args)
        self.payment_id = payment_id


class PSPDeclined(PaymentError):
    """Le PSP a refusé le paiement (carte refusée). Définitif -> 402."""


class PSPTransientError(PaymentError):
    """Erreur transitoire du PSP (timeout, 5xx). Retryable -> 502 si persistant."""
