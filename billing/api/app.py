"""Application factory Flask.

Branche le blueprint et mappe les erreurs métier vers des codes HTTP.
"""

from __future__ import annotations

import logging
import threading
import time

from flask import Flask, jsonify

from billing.api.routes import make_blueprint
from billing.config import Dependencies, build_dependencies
from billing.services.notification_dispatcher import NotificationDispatcher
from billing.domain.errors import (
    AlreadyPaid,
    InvoiceNotFound,
    PSPDeclined,
    PSPTransientError,
    ValidationError,
)

# (exception métier -> code HTTP)
ERROR_STATUS = [
    (ValidationError, 422),
    (InvoiceNotFound, 404),
    (AlreadyPaid, 409),
    (PSPDeclined, 402),
    (PSPTransientError, 502),
]


def create_app(deps: Dependencies | None = None, *, start_worker: bool = False) -> Flask:
    app = Flask(__name__)
    deps = deps or build_dependencies()
    app.register_blueprint(make_blueprint(deps))
    _register_error_handlers(app)
    if start_worker:
        _start_notification_worker(deps.dispatcher)
    return app


def _start_notification_worker(
    dispatcher: NotificationDispatcher, interval: float = 2.0
) -> threading.Thread:
    log = logging.getLogger("billing.notifier")

    def loop() -> None:
        while True:
            try:
                dispatcher.dispatch_pending()
            except Exception:  # noqa: BLE001 — le worker ne doit jamais mourir
                log.exception("notification.worker_error")
            time.sleep(interval)

    thread = threading.Thread(target=loop, name="notification-worker", daemon=True)
    thread.start()
    log.info("notification.worker_started", extra={"interval": interval})
    return thread


def _register_error_handlers(app: Flask) -> None:
    def make_handler(status: int):
        def handler(exc: Exception):
            return jsonify({"error": type(exc).__name__, "message": str(exc)}), status

        return handler

    for exc_type, status in ERROR_STATUS:
        app.register_error_handler(exc_type, make_handler(status))

    @app.errorhandler(Exception)
    def handle_unexpected(exc: Exception):
        logging.getLogger("billing.api").exception("unhandled error")
        return jsonify({"error": "InternalError", "message": "erreur interne"}), 500
