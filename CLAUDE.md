# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commandes

```bash
# Setup
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Tests (toute la suite)
.venv/bin/python -m pytest

# Un seul fichier / une seule classe / un seul test
.venv/bin/python -m pytest tests/unit/test_payment_service.py
.venv/bin/python -m pytest tests/unit/test_payment_service.py::TestIdempotency
.venv/bin/python -m pytest tests/unit/test_payment_service.py::TestIdempotency::test_same_key_does_not_double_charge

# API en dev (http://127.0.0.1:5000, démarre le worker de notifications)
.venv/bin/python wsgi.py
# Prod : gunicorn 'wsgi:app'
```

Il n'y a pas de linter/formatter configuré dans le projet.

## Architecture — hexagonale (ports & adapters)

Système de débit de facture via PSP (mocké), exposé en API REST Flask. La règle structurante : **le domaine et les services ne dépendent que des interfaces de `ports/`**, jamais d'une implémentation concrète. On remplace le mock PSP par Stripe, ou l'in-memory par SQL, en fournissant un autre adapter dans `config.py` — sans toucher au métier.

```
billing/
  domain/      cœur métier : Money, Invoice, Payment, Customer, Notification, erreurs (zéro dépendance externe)
  ports/       interfaces : PaymentGateway, EmailNotifier, *Repository
  adapters/    implémentations : MockPaymentGateway, SmtpEmailNotifier, InMemory*Repository
  services/    orchestration : PaymentService, InvoiceService, NotificationDispatcher
  api/         Flask : app factory, routes, sérialisation, mapping erreurs→HTTP
  config.py    composition root — le SEUL endroit qui assemble les implémentations concrètes
```

**Sens des dépendances :** `api` → `services` → `ports` ← `adapters`. Le domaine n'importe rien des couches supérieures. `config.build_dependencies()` instancie les adapters et les injecte dans les services ; les tests injectent des doublures par les mêmes points (`gateway=`, `notifier=`).

### Flux de débit (`PaymentService.charge`)

1. **Idempotence** — une `idempotency_key` = un seul débit ; un replay renvoie le paiement initial sans re-débiter (court-circuit en tête de `charge`, avant tout effet de bord).
2. Vérifications métier (facture existe, débitable, montant cohérent).
3. Paiement `PENDING` persisté **avant** l'appel PSP.
4. **Retry** à backoff exponentiel sur erreurs PSP *transitoires* uniquement (`PSPTransientError`) ; un refus (`PSPDeclined`) n'est jamais retryé.
5. Succès → facture `OPEN→PAID`, paiement `PENDING→SUCCEEDED`.
6. **Confirmation email** déposée dans l'outbox (voir ci-dessous).

### Notifications — outbox + worker

L'email de confirmation n'est **pas** envoyé dans le chemin requête. `charge` dépose une `Notification` (`PENDING`) dans le `NotificationRepository` (outbox) en **best-effort** : toute erreur d'enqueue est loggée mais ne fait jamais échouer un débit déjà réussi, et le replay idempotent n'enquêue pas de doublon. Un `NotificationDispatcher` (thread daemon démarré par `create_app(start_worker=True)`, jamais en test) lit les `PENDING` hors requête et envoie via `EmailNotifier`. Retry : un échec transitoire reste `PENDING` (repris au passage suivant) jusqu'à `max_attempts`, puis `FAILED` (terminal). Conséquence assumée de la persistance in-memory : outbox et worker vivent dans le même process ; un `NotificationRepository` SQL débloquerait un worker séparé.

## Conventions

- **Entités du domaine = dataclasses `frozen`** ; toute mutation passe par une méthode qui retourne une nouvelle instance via `replace` (ex. `invoice.mark_paid()`, `payment.mark_succeeded(...)`, `notification.mark_sent()`). Pas de mutation en place.
- Identifiants et horodatages via les helpers `_new_id(prefix)` / `_now()` de `domain/models.py` (préfixes : `inv_`, `pay_`, `ntf_`).
- **Argent** : toujours `Money` (centimes, entier strictement positif, devise dans `SUPPORTED_CURRENCIES`). Jamais de float.
- **Erreurs métier** : sous-classes de `BillingError` dans `domain/errors.py`. Le mapping erreur→code HTTP est centralisé dans `api/app.py` (`ERROR_STATUS`) ; les routes laissent remonter les exceptions plutôt que de gérer les codes elles-mêmes. Une nouvelle erreur métier → ajouter la classe + l'entrée dans `ERROR_STATUS`.
- **Logs structurés** : `logger.info("event.name", extra={...})` avec des noms d'événement en `domaine.evenement` (ex. `charge.succeeded`, `notification.enqueued`).
- **Repos in-memory** : `dict` protégé par `threading.RLock` (le worker tourne dans un autre thread).
- **Tests** : doublures injectées par les ports ; `RetryPolicy(base_delay=0.0, sleep=lambda _: None)` pour neutraliser l'attente ; le dispatcher est piloté à la main (`dispatch_pending()`) plutôt que via le thread. Doublures partagées dans `tests/fakes.py`.
- Ajout d'une dépendance optionnelle à un service : la passer en **kw-only avec défaut `None`** pour préserver la compat ascendante des appels existants (cf. `customers`/`notifications` de `PaymentService`).

## Endpoints

| Méthode | Route | Notes |
|---|---|---|
| POST | `/invoices` | crée une facture |
| GET | `/invoices/{id}` | |
| POST | `/invoices/{id}/charge` | header `Idempotency-Key` requis |
| GET | `/payments/{id}` | |

Codes : 422 entrée invalide · 404 introuvable · 409 facture déjà payée · 402 paiement refusé · 502 PSP indisponible après retries.

## Notes

- Le worker SMTP se configure par variables d'environnement (`SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_USE_TLS`) ; défauts orientés dev (Mailpit sur `localhost:1025`, sans TLS).
- Les specs et plans d'implémentation vivent dans `docs/superpowers/` (ce dossier est ignoré par le `.gitignore` global de l'utilisateur — utiliser `git add -f` pour les versionner).
