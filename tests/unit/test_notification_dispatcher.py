from billing.adapters.memory_repo import InMemoryNotificationRepository
from billing.domain.models import Money, Notification, NotificationStatus
from billing.services.notification_dispatcher import NotificationDispatcher
from tests.fakes import FakeNotifier


def _repo_with_pending(n=1):
    repo = InMemoryNotificationRepository()
    created = []
    for i in range(n):
        ntf = Notification.create(
            to_email=f"client{i}@example.com",
            invoice_id=f"inv_{i}",
            amount=Money(1500),
            psp_reference=f"ch_{i}",
        )
        repo.add(ntf)
        created.append(ntf)
    return repo, created


class TestDispatch:
    def test_sends_pending_and_marks_sent(self):
        repo, [ntf] = _repo_with_pending(1)
        notifier = FakeNotifier()
        dispatcher = NotificationDispatcher(repo, notifier)

        count = dispatcher.dispatch_pending()

        assert count == 1
        assert notifier.sent[0]["to"] == "client0@example.com"
        assert "ch_0" in notifier.sent[0]["body"]
        assert repo.get(ntf.id).status is NotificationStatus.SENT

    def test_sent_notifications_not_resent(self):
        repo, [ntf] = _repo_with_pending(1)
        notifier = FakeNotifier()
        dispatcher = NotificationDispatcher(repo, notifier)
        dispatcher.dispatch_pending()
        count = dispatcher.dispatch_pending()
        assert count == 0
        assert len(notifier.sent) == 1

    def test_transient_failure_stays_pending_then_retried(self):
        repo, [ntf] = _repo_with_pending(1)
        notifier = FakeNotifier(fail_times=1)
        dispatcher = NotificationDispatcher(repo, notifier, max_attempts=3)

        # 1er passage : échoue, reste PENDING avec last_error, attempts=1
        assert dispatcher.dispatch_pending() == 0
        after_first = repo.get(ntf.id)
        assert after_first.status is NotificationStatus.PENDING
        assert after_first.attempts == 1
        assert after_first.last_error == "smtp indisponible"

        # 2e passage : réussit
        assert dispatcher.dispatch_pending() == 1
        assert repo.get(ntf.id).status is NotificationStatus.SENT

    def test_gives_up_after_max_attempts(self):
        repo, [ntf] = _repo_with_pending(1)
        notifier = FakeNotifier(fail_forever=True)
        dispatcher = NotificationDispatcher(repo, notifier, max_attempts=2)

        dispatcher.dispatch_pending()  # attempt 1 -> PENDING
        dispatcher.dispatch_pending()  # attempt 2 -> FAILED (terminal)
        failed = repo.get(ntf.id)
        assert failed.status is NotificationStatus.FAILED
        assert failed.attempts == 2

        # plus jamais repris
        assert dispatcher.dispatch_pending() == 0

    def test_respects_batch_size(self):
        repo, _ = _repo_with_pending(5)
        notifier = FakeNotifier()
        dispatcher = NotificationDispatcher(repo, notifier, batch_size=2)
        assert dispatcher.dispatch_pending() == 2
