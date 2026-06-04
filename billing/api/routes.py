"""Routes REST. Couche fine : (dé)sérialise et délègue aux services.

Les erreurs métier remontent et sont mappées en codes HTTP par les
error handlers enregistrés dans app.py.
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from billing.api.serialization import (
    invoice_to_dict,
    parse_money,
    payment_to_dict,
)
from billing.config import Dependencies
from billing.domain.errors import InvoiceNotFound, ValidationError


def make_blueprint(deps: Dependencies) -> Blueprint:
    bp = Blueprint("billing", __name__)

    @bp.post("/invoices")
    def create_invoice():
        data = request.get_json(silent=True) or {}
        customer_id = data.get("customer_id")
        if not customer_id:
            raise ValidationError("customer_id requis")
        amount = parse_money(data)
        invoice = deps.invoice_service.create(customer_id=customer_id, amount=amount)
        return jsonify(invoice_to_dict(invoice)), 201

    @bp.get("/invoices/<invoice_id>")
    def get_invoice(invoice_id: str):
        invoice = deps.invoice_service.get(invoice_id)
        return jsonify(invoice_to_dict(invoice)), 200

    @bp.post("/invoices/<invoice_id>/charge")
    def charge_invoice(invoice_id: str):
        idempotency_key = request.headers.get("Idempotency-Key")
        if not idempotency_key:
            raise ValidationError("header Idempotency-Key requis")
        amount = parse_money(request.get_json(silent=True))
        payment = deps.payment_service.charge(
            invoice_id=invoice_id, idempotency_key=idempotency_key, amount=amount
        )
        return jsonify(payment_to_dict(payment)), 200

    @bp.get("/payments/<payment_id>")
    def get_payment(payment_id: str):
        payment = deps.payments.get(payment_id)
        if payment is None:
            raise InvoiceNotFound(f"paiement introuvable: {payment_id}")
        return jsonify(payment_to_dict(payment)), 200

    return bp
