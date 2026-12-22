import pytest

from app import mail


class FakeSmtp:
    """Stands in for the mail server: records the login and the messages instead of sending."""

    def __init__(self, sent, host, port, timeout=None, context=None):
        self.sent = sent
        sent["server"] = (host, port)
        sent["checks_certificate"] = context is not None and context.check_hostname

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def login(self, user, password):
        self.sent["login"] = (user, password)

    def send_message(self, msg):
        self.sent["message"] = msg


@pytest.fixture
def sent(monkeypatch):
    sent = {}
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", lambda *args, **kwargs: FakeSmtp(sent, *args, **kwargs))
    return sent


def test_mail_goes_out_as_the_sender_with_the_password_from_settings(test_settings, sent):
    settings = test_settings.model_copy(update={"smtp_password": "app-password"})
    mail.mail_login(settings, "sam@example.com", "Verify your account", "Your code is 123456", "<b>123456</b>")

    assert sent["server"] == ("mail.onepieceauto.com.au", 465)
    assert sent["checks_certificate"]  # the password must not go to an impostor
    assert sent["login"] == (mail.SENDER, "app-password")
    msg = sent["message"]
    assert (msg["From"], msg["To"], msg["Subject"]) == (mail.SENDER, "sam@example.com", "Verify your account")
    plain, html = msg.iter_parts()
    assert plain.get_content().strip() == "Your code is 123456"
    assert html.get_content_type() == "text/html" and "<b>123456</b>" in html.get_content()


def test_plain_mail_has_no_html_part(test_settings, sent):
    settings = test_settings.model_copy(update={"smtp_password": "app-password"})
    mail.mail_login(settings, "sam@example.com", "Hello", "Just text")
    assert not sent["message"].is_multipart()


def test_no_password_means_no_mail(test_settings, sent):
    assert test_settings.smtp_password is None  # whatever .env has, tests start without it
    with pytest.raises(RuntimeError, match="SMTP_PASSWORD"):
        mail.mail_login(test_settings, "sam@example.com", "Hello", "Just text")
    assert sent == {}
