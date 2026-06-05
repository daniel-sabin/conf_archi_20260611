from billing.adapters.smtp_notifier import SmtpEmailNotifier
from billing.config import build_dependencies
from billing.services.notification_dispatcher import NotificationDispatcher
from tests.fakes import FakeNotifier


def test_build_dependencies_wires_notifications():
    deps = build_dependencies(retry_base_delay=0.0)
    assert deps.customers is not None
    assert deps.notifications is not None
    assert isinstance(deps.dispatcher, NotificationDispatcher)
    # transport SMTP réel par défaut
    assert isinstance(deps.notifier, SmtpEmailNotifier)


def test_build_dependencies_accepts_injected_notifier():
    fake = FakeNotifier()
    deps = build_dependencies(notifier=fake, retry_base_delay=0.0)
    assert deps.notifier is fake
