"""PSP mocké.

Simule un prestataire de paiement (type Stripe) pour le développement et les
tests. Configurable pour forcer succès, refus, ou erreurs transitoires.
À terme : remplacé par un adapter Stripe réel implémentant le même port.
"""

from __future__ import annotations

import threading
import uuid

from billing.domain.errors import PSPDeclined, PSPTransientError
from billing.domain.models import Money
from billing.ports.psp import ChargeResult, PaymentGateway


class MockPaymentGateway(PaymentGateway):
    """Implémentation factice du port PaymentGateway.

    behavior:
      - "succeed" (défaut) : retourne un ChargeResult.
      - "decline" : lève toujours PSPDeclined.
    transient_failures:
      - nombre de PSPTransientError levées avant de réussir (simule un PSP
        instable que le retry du service doit absorber).
    """

    def __init__(self, behavior: str = "succeed", transient_failures: int = 0) -> None:
        self._behavior = behavior
        self._transient_remaining = transient_failures
        self._lock = threading.Lock()
        self.call_count = 0

    def charge(
        self, *, amount: Money, customer_id: str, idempotency_key: str
    ) -> ChargeResult:
        with self._lock:
            self.call_count += 1
            if self._transient_remaining > 0:
                self._transient_remaining -= 1
                raise PSPTransientError("PSP momentanément indisponible")
            if self._behavior == "decline":
                raise PSPDeclined("paiement refusé par le PSP")
            return ChargeResult(psp_reference=f"ch_{uuid.uuid4().hex[:24]}")
