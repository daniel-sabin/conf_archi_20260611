from billing.adapters.smtp_notifier import SmtpEmailNotifier


class FakeSMTP:
    def __init__(self):
        self.calls = []
        self.sent_messages = []

    def starttls(self):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append(("login", user, password))

    def send_message(self, msg):
        self.calls.append("send_message")
        self.sent_messages.append(msg)

    def quit(self):
        self.calls.append("quit")


def test_send_builds_and_sends_message():
    fake = FakeSMTP()
    notifier = SmtpEmailNotifier(
        host="h", port=25, from_addr="billing@example.com",
        use_tls=False, connection_factory=lambda: fake,
    )

    notifier.send(to="a@b.com", subject="Sujet", body="Corps")

    msg = fake.sent_messages[0]
    assert msg["From"] == "billing@example.com"
    assert msg["To"] == "a@b.com"
    assert msg["Subject"] == "Sujet"
    assert msg.get_content().strip() == "Corps"
    assert "send_message" in fake.calls
    assert "quit" in fake.calls
    assert "starttls" not in fake.calls  # use_tls=False


def test_send_uses_tls_and_login_when_configured():
    fake = FakeSMTP()
    notifier = SmtpEmailNotifier(
        host="h", port=587, from_addr="billing@example.com",
        username="u", password="p", use_tls=True,
        connection_factory=lambda: fake,
    )

    notifier.send(to="a@b.com", subject="S", body="B")

    assert "starttls" in fake.calls
    assert ("login", "u", "p") in fake.calls


def test_quit_called_even_if_send_fails():
    class BoomSMTP(FakeSMTP):
        def send_message(self, msg):
            raise RuntimeError("boom")

    fake = BoomSMTP()
    notifier = SmtpEmailNotifier(
        host="h", port=25, from_addr="f@x.com", use_tls=False,
        connection_factory=lambda: fake,
    )
    try:
        notifier.send(to="a@b.com", subject="S", body="B")
    except RuntimeError:
        pass
    assert "quit" in fake.calls
