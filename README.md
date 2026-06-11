# Billing — débit de facture via PSP (mocké)

Système Python qui débite une facture à un client en encaissant un paiement
via un prestataire de paiement (PSP). Les appels PSP sont **mockés**.
Architecture hexagonale (ports & adapters), testée unitairement, exposée en
API REST (Flask).

## Architecture

```
billing/
  domain/      # cœur métier : Money, Invoice, Payment, erreurs (zéro dépendance)
  ports/       # interfaces : PaymentGateway, *Repository, IdempotencyStore
  adapters/    # implémentations : MockPaymentGateway, InMemory*Repository, InMemoryIdempotencyStore
  services/    # orchestration : InvoiceService, PaymentService (débit + retry),
               #   IdempotentChargeService (idempotence, en bord)
  api/         # Flask : app factory, routes, sérialisation, mapping erreurs->HTTP
  config.py    # composition root (assemble les dépendances)
```

Le domaine et les services ne dépendent que des **interfaces** de `ports/`.
On remplace le mock PSP par un vrai Stripe, ou l'in-memory par SQL, sans
toucher au métier : il suffit de fournir un autre adapter dans `config.py`.

## Robustesse

- **Idempotence** — une `Idempotency-Key` = un seul débit ; rejouer renvoie le
  résultat initial. C'est un *concern transverse* traité en bord d'application
  (`IdempotentChargeService` + `IdempotencyStore`) : le cœur métier, le port PSP
  et la persistance des paiements ignorent tout de cette clé. La clé
  d'idempotence du PSP, elle, est dérivée de l'id du paiement (sans lien avec
  celle du client).
- **Retry** — backoff exponentiel sur erreurs PSP *transitoires* uniquement ;
  un refus de carte n'est jamais retryé.
- **Transitions d'état** — facture `OPEN -> PAID` ; paiement
  `PENDING -> SUCCEEDED|FAILED`, persisté à chaque étape.
- **Observabilité** — logs structurés (`charge.started`, `charge.succeeded`,
  `charge.declined`, `charge.transient_error`, ...).

## Installation

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"   # ou : pip install flask pytest
```

## Lancer les tests

```bash
.venv/bin/python -m pytest          # 55 tests
```

## Lancer l'API

```bash
.venv/bin/python wsgi.py            # dev, http://127.0.0.1:5000
# prod : gunicorn 'wsgi:app'
```

## Endpoints

| Méthode | Route | Description |
|---|---|---|
| POST | `/invoices` | Créer une facture |
| GET | `/invoices/{id}` | Consulter une facture |
| POST | `/invoices/{id}/charge` | Débiter (header `Idempotency-Key` requis) |
| GET | `/payments/{id}` | Consulter un paiement |

### Codes d'erreur

| HTTP | Cas |
|---|---|
| 422 | Entrée invalide (montant, devise, clé d'idempotence manquante) |
| 404 | Facture / paiement introuvable |
| 409 | Facture déjà payée |
| 402 | Paiement refusé par le PSP |
| 502 | PSP indisponible après épuisement des retries |

## Exemple

```bash
# créer une facture de 49,90 €
curl -X POST localhost:5000/invoices \
  -H 'Content-Type: application/json' \
  -d '{"customer_id":"cust_42","amount_cents":4990,"currency":"EUR"}'

# débiter
curl -X POST localhost:5000/invoices/<INV_ID>/charge \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: abc' \
  -d '{"amount_cents":4990,"currency":"EUR"}'
```
