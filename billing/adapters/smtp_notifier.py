"""Adapter SMTP réel (stdlib) du port EmailNotifier.

Construit un email texte et l'envoie via smtplib. La fabrique de connexion est
injectable pour tester la construction du message sans serveur SMTP.
À configurer via l'environnement (voir billing/config.py).
"""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from typing import Callable

from billing.ports.notifier import EmailNotifier

logger = logging.getLogger("billing.notifier")


class SmtpEmailNotifier(EmailNotifier):
    def __init__(
        self,
        host: str,
        port: int,
        from_addr: str,
        *,
        username: str | None = None,
        password: str | None = None,
        use_tls: bool = True,
        connection_factory: Callable[[], smtplib.SMTP] | None = None,
    ) -> None:
        self._host = host
        self._port = port
        self._from = from_addr
        self._username = username
        self._password = password
        self._use_tls = use_tls
        self._connect = connection_factory or (lambda: smtplib.SMTP(host, port))

    def send(self, *, to: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"] = self._from
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)

        conn = self._connect()
        try:
            if self._use_tls:
                conn.starttls()
            if self._username:
                conn.login(self._username, self._password)
            conn.send_message(msg)
        finally:
            conn.quit()
