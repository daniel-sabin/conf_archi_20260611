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
    """Racine des erreurs liées au paiement / PSP."""


class PSPDeclined(PaymentError):
    """Le PSP a refusé le paiement (carte refusée). Définitif -> 402."""


class PSPTransientError(PaymentError):
    """Erreur transitoire du PSP (timeout, 5xx). Retryable -> 502 si persistant."""
