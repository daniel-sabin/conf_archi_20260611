"""Doublures de test partagées."""

from __future__ import annotations

from billing.ports.notifier import EmailNotifier


class FakeNotifier(EmailNotifier):
    """Enregistre les emails envoyés ; peut simuler des échecs d'envoi.

    fail_times : nombre d'échecs avant de réussir.
    fail_forever : échoue à chaque appel.
    """

    def __init__(self, fail_times: int = 0, fail_forever: bool = False) -> None:
        self.sent: list[dict] = []
        self._fail_times = fail_times
        self._fail_forever = fail_forever

    def send(self, *, to: str, subject: str, body: str) -> None:
        if self._fail_forever or self._fail_times > 0:
            self._fail_times -= 1
            raise RuntimeError("smtp indisponible")
        self.sent.append({"to": to, "subject": subject, "body": body})
