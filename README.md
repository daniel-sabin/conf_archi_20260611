# Billing — débit de facture via PSP (mocké)

Système Python qui débite une facture à un client en encaissant un paiement
via un prestataire de paiement (PSP). Les appels PSP sont **mockés**.
Architecture hexagonale (ports & adapters), testée unitairement, exposée en
API REST (Flask).

## Architecture

```
billing/
  domain/      # cœur métier : Money, Invoice, Payment, erreurs (zéro dépendance)
  ports/       # interfaces : PaymentGateway, *Repository
  adapters/    # implémentations : MockPaymentGateway, InMemory*Repository
  services/    # orchestration : InvoiceService, PaymentService (idempotence, retry)
  api/         # Flask : app factory, routes, sérialisation, mapping erreurs->HTTP
  config.py    # composition root (assemble les dépendances)
```

Le domaine et les services ne dépendent que des **interfaces** de `ports/`.
On remplace le mock PSP par un vrai Stripe, ou l'in-memory par SQL, sans
toucher au métier : il suffit de fournir un autre adapter dans `config.py`.

## Robustesse

- **Idempotence** — une `Idempotency-Key` = un seul débit ; rejouer renvoie le
  résultat initial.
- **Retry** — backoff exponentiel sur erreurs PSP *transitoires* uniquement ;
  un refus de carte n'est jamais retryé.
- **Transitions d'état** — facture `OPEN -> PAID` ; paiement
  `PENDING -> SUCCEEDED|FAILED`, persisté à chaque étape.
- **Observabilité** — logs structurés (`charge.started`, `charge.succeeded`,
  `charge.declined`, `charge.transient_error`, ...).
- **Notifications** — après un débit réussi, une confirmation est déposée dans un
  *outbox* puis envoyée par email (SMTP) par un worker hors requête ; l'échec
  d'envoi n'impacte jamais le débit, et le replay idempotent n'envoie pas de doublon.

## Installation

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"   # ou : pip install flask pytest
```

## Lancer les tests

```bash
.venv/bin/python -m pytest          # 46 tests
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

## Notifications (email de confirmation)

Après chaque débit réussi, `PaymentService` dépose une notification dans un outbox
(`NotificationRepository`). Un `NotificationDispatcher` l'envoie via SMTP, hors du
chemin requête (thread daemon démarré par `wsgi.py`). Best-effort : un échec SMTP
est retryé (jusqu'à `max_attempts`) sans jamais faire échouer le débit.

Configuration SMTP via l'environnement :

| Variable | Défaut | Rôle |
|---|---|---|
| `SMTP_HOST` | `localhost` | Hôte SMTP (ex. Mailpit en dev) |
| `SMTP_PORT` | `1025` | Port SMTP |
| `SMTP_FROM` | `billing@example.com` | Expéditeur |
| `SMTP_USERNAME` | _(vide)_ | Login (optionnel) |
| `SMTP_PASSWORD` | _(vide)_ | Mot de passe (optionnel) |
| `SMTP_USE_TLS` | `false` | STARTTLS (`true`/`false`) |

En dev, lancer un serveur SMTP de capture (ex. [Mailpit](https://github.com/axllent/mailpit))
sur `localhost:1025` pour visualiser les emails.
