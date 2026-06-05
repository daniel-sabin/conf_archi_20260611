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
