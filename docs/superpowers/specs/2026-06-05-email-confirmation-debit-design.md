# Confirmation de débit par email — outbox + SMTP

## Contexte

Le système débite une facture via PSP (mocké) en architecture hexagonale
(`domain` / `ports` / `adapters` / `services` / `api`). Aujourd'hui, après un
débit réussi, aucune confirmation n'est envoyée au client.

On veut envoyer un **vrai** email de confirmation après chaque débit réussi,
sans dégrader la robustesse du chemin de débit existant (idempotence, retry,
transitions d'état).

## Décisions d'architecture

| Décision | Choix | Raison |
|---|---|---|
| Source de l'email client | `CustomerRepository` (port + adapter) | L'`Invoice` ne porte qu'un `customer_id` ; un repo dédié garde le métier propre et extensible. |
| Échec d'envoi | Best-effort | Le débit a déjà réussi côté PSP ; un échec d'email ne doit jamais faire échouer la requête ni rejouer le débit. |
| Transport | SMTP via stdlib (`smtplib` + `email`) | Aucune nouvelle dépendance ; compatible Gmail / SES SMTP / Mailpit en dev. |
| Dispatch | Outbox + worker asynchrone | Sort l'appel réseau bloquant du chemin requête ; permet retry sans latence sur le débit. |
| Runtime du worker | Thread daemon in-process | **Conséquence assumée** de la persistance in-memory : l'outbox vit dans le process Flask, donc le worker doit y vivre aussi. Le passage à un `NotificationRepository` SQL est ce qui débloquerait un worker séparé. Le port est conçu pour ça ; on ne le réalise pas (YAGNI). |

## Flux

1. `PaymentService.charge()` débite comme aujourd'hui (idempotence, retry, état).
2. Après succès PSP **et** facture marquée payée, étape **best-effort** :
   - résoudre `CustomerRepository.get(invoice.customer_id)` ;
   - si client/email absent → `logger.warning("notification.skipped_no_customer")`, on s'arrête ;
   - sinon → `notifications.add(Notification.create(...))` (écriture outbox locale, rapide).
   - Toute exception de cette étape est avalée et loggée (`notification.enqueue_failed`) : la requête reste **200**.
3. Un `NotificationDispatcher` tourne hors requête (thread daemon) : lit les `PENDING`,
   rend sujet/corps, envoie via `EmailNotifier`, marque `SENT` ou `FAILED`.

**Idempotence préservée** : sur replay idempotent, `charge()` fait `return existing`
à l'étape 1, avant l'enqueue → aucun email en double.

## Composants

### Domaine — `billing/domain/models.py`

- `Customer(id: str, email: str)` — frozen ; `email` non vide (sinon `ValidationError`).
- `NotificationStatus(str, Enum)` : `PENDING`, `SENT`, `FAILED`.
- `Notification` (entrée outbox), frozen :
  - champs : `id`, `kind` (défaut `"payment_confirmation"`), `to_email`,
    `invoice_id`, `amount: Money`, `psp_reference: str`, `status`, `attempts`,
    `last_error: str | None`, `created_at`, `updated_at`.
  - `create(*, to_email, invoice_id, amount, psp_reference) -> Notification` (status `PENDING`, attempts `0`).
  - `record_attempt() -> Notification` (attempts + 1, `updated_at`).
  - `mark_sent() -> Notification` (status `SENT`).
  - `mark_failed(error: str) -> Notification` (status `FAILED`, `last_error`).

Le domaine ne connaît ni SMTP, ni le rendu du contenu.

### Ports

- `billing/ports/repository.py` :
  - `CustomerRepository` : `get(customer_id) -> Customer | None`.
  - `NotificationRepository` : `add(n)`, `get(id) -> Notification | None`,
    `save(n)` (upsert), `list_pending(limit: int) -> list[Notification]`.
- `billing/ports/notifier.py` (nouveau) :
  - `EmailNotifier.send(*, to: str, subject: str, body: str) -> None` — transport brut,
    lève en cas d'échec d'envoi.

### Adapters

- `billing/adapters/memory_repo.py` :
  - `InMemoryCustomerRepository` (seed possible via constructeur pour les tests/dev).
  - `InMemoryNotificationRepository` : stockage dict ; `list_pending` renvoie les
    `PENDING` triés par `created_at` (limités).
- `billing/adapters/smtp_notifier.py` (nouveau) :
  - `SmtpEmailNotifier(host, port, from_addr, *, username=None, password=None, use_tls=True, connection_factory=None)`.
  - `send` construit un `email.message.EmailMessage` (From/To/Subject/body texte) et
    l'envoie via la connexion. `connection_factory` (défaut `smtplib.SMTP`) est
    **injectable** pour tester la construction du message sans réseau.

### Services

- `billing/services/payment_service.py` :
  - `PaymentService.__init__` reçoit en plus `customers: CustomerRepository` et
    `notifications: NotificationRepository`.
  - Nouvelle méthode privée `_enqueue_confirmation(invoice, payment)` appelée après succès,
    entièrement protégée par try/except loggué.
- `billing/services/notification_dispatcher.py` (nouveau) :
  - `NotificationDispatcher(notifications, notifier, *, max_attempts=3, batch_size=20)`.
  - `dispatch_pending() -> int` : pour chaque `PENDING` (jusqu'à `batch_size`),
    `record_attempt`, rend sujet/corps (présentation locale), `notifier.send`,
    puis `mark_sent` ; sur exception → `mark_failed(str(exc))` (reste reprenable tant
    que `attempts < max_attempts`, sinon abandon définitif). Renvoie le nombre d'envois réussis.
  - Le **rendu** du contenu (sujet + corps : montant formaté, id facture, référence PSP)
    vit ici — c'est de la présentation, hors domaine.
  - `run_forever(interval, *, sleep, stop)` (optionnel) pour le thread de polling.

### Runtime / API — `billing/api/app.py`

- `create_app(deps=None, *, start_worker=False)` : si `start_worker`, démarre un
  thread daemon qui appelle `dispatch_pending()` en boucle (intervalle court).
  Par défaut **désactivé** (les tests pilotent `dispatch_pending()` à la main).
- `wsgi.py` lance avec `start_worker=True`.

### Composition — `billing/config.py`

`build_dependencies` instancie `InMemoryCustomerRepository`,
`InMemoryNotificationRepository`, un `SmtpEmailNotifier` (paramètres/env, argument
`notifier=` injectable comme `gateway=`), le `PaymentService` (avec customers +
notifications) et un `NotificationDispatcher`. Le `Dependencies` dataclass expose
`customers`, `notifications`, `notifier`, `dispatcher`.

Config SMTP lue depuis l'environnement (avec défauts dev) :
`SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_USE_TLS`,
`SMTP_FROM`.

## Gestion d'erreurs

- Enqueue (`charge`) : best-effort, jamais fatal pour le débit.
- Client introuvable / sans email : loggé, aucune notif créée.
- Envoi SMTP : échec → `mark_failed` + `last_error` ; reretenté au prochain passage
  tant que `attempts < max_attempts` ; au-delà, reste `FAILED` sans nouvel essai.
- Aucun renvoi des notifications déjà `SENT`.

## Logging (logs structurés, cohérents avec l'existant)

`notification.enqueued`, `notification.skipped_no_customer`,
`notification.enqueue_failed`, `notification.sent`, `notification.send_failed`,
`notification.giving_up`.

## Tests

### Unitaires — domaine
- `Customer` rejette un email vide.
- `Notification` : `create` (PENDING/attempts 0), `record_attempt`, `mark_sent`, `mark_failed`.

### Unitaires — `PaymentService` (avec `FakeNotifier`/repos in-memory)
- débit réussi → une notif `PENDING` enquêuée, bon `to_email` + montant + `psp_reference` ;
- refus PSP (`PSPDeclined`) → **aucune** notif ;
- retries épuisés (`PSPTransientError`) → **aucune** notif ;
- replay idempotent → **aucune seconde** notif ;
- client introuvable → débit réussit, **aucune** notif, log `skipped_no_customer` ;
- `notifications.add` qui lève → débit réussit quand même (best-effort).

### Unitaires — `NotificationDispatcher`
- `PENDING` → `SENT` après envoi, `dispatch_pending` renvoie 1 ;
- notifier qui lève → `FAILED` + `last_error`, `attempts` incrémenté ;
- reprise : un `FAILED` sous `max_attempts` est repris ; au-delà → abandon (plus d'envoi) ;
- les `SENT` ne sont jamais renvoyés ;
- `batch_size` respecté.

### Unitaires — `SmtpEmailNotifier`
- via `connection_factory` factice : `EmailMessage` bien formé (From/To/Subject/body),
  `starttls`/`login` appelés selon config, `send_message` invoqué — sans réseau réel.

### Intégration API (`tests/api/test_routes.py`)
- `POST /invoices/{id}/charge` réussi puis `dispatcher.dispatch_pending()` →
  le `FakeNotifier` a reçu un email au bon destinataire ; réponse HTTP inchangée (200).

## Hors périmètre (YAGNI)

- Persistance SQL de l'outbox et worker en process séparé.
- Templates HTML / multi-langue / pièces jointes (PDF de facture).
- Boîte de réception / suivi d'ouverture / webhooks de délivrabilité.
- Notifications autres que la confirmation de débit (le champ `kind` laisse la porte ouverte).
