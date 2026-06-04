"""Application factory Flask.

Branche le blueprint et mappe les erreurs métier vers des codes HTTP.
"""

from __future__ import annotations

import logging

from flask import Flask, jsonify

from billing.api.routes import make_blueprint
from billing.config import Dependencies, build_dependencies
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


def create_app(deps: Dependencies | None = None) -> Flask:
    app = Flask(__name__)
    deps = deps or build_dependencies()
    app.register_blueprint(make_blueprint(deps))
    _register_error_handlers(app)
    return app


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
