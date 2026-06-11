"""Store d'idempotence in-memory thread-safe.

Implémente le port IdempotencyStore. C'est l'index `clé -> payment_id` qui
vivait auparavant *dans* le repository de paiements ; isolé ici, il sort la
notion de clé d'idempotence du domaine et de la persistance des paiements.
Remplaçable par une table SQL (avec contrainte d'unicité sur la clé) via la
même interface.
"""

from __future__ import annotations

import threading

from billing.ports.idempotency import IdempotencyStore


class InMemoryIdempotencyStore(IdempotencyStore):
    def __init__(self) -> None:
        self._by_key: dict[str, str] = {}
        self._lock = threading.RLock()

    def get(self, key: str) -> str | None:
        with self._lock:
            return self._by_key.get(key)

    def bind(self, key: str, payment_id: str) -> None:
        with self._lock:
            # premier lien gagne (idempotent)
            self._by_key.setdefault(key, payment_id)
