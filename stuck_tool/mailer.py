"""Sending email. Off unless EMAIL_ENABLED=true.

DryRunMailer (default) records messages and sends nothing.
SmtpMailer reads its settings from environment variables only:
    SMTP_HOST, SMTP_PORT (default 587; 465 = SSL), SMTP_USER, SMTP_PASSWORD, SMTP_FROM
Credentials never appear in repr(), error messages or logs: errors are mapped
to fixed plain-English messages that name the variable, never its value.
"""
import os
import smtplib
import ssl
from email.message import EmailMessage as MimeMessage
from typing import List, Mapping, Optional

from stuck_tool.emails import EmailMessage


class MailerError(Exception):
    """The message was NOT sent. str(error) is safe to show the user."""


class DryRunMailer:
    name = "dry_run"

    def __init__(self) -> None:
        self.messages: List[EmailMessage] = []

    def send(self, msg: EmailMessage) -> None:
        self.messages.append(msg)


class SmtpMailer:
    name = "smtp"

    def __init__(self, host: str, port: int, user: Optional[str], password: Optional[str], from_addr: str,
                 timeout: float = 20.0) -> None:
        self.host, self.port, self.from_addr, self.timeout = host, port, from_addr, timeout
        self._user, self._password = user, password

    def __repr__(self) -> str:
        return f"SmtpMailer(port={self.port}, login={'yes' if self._user else 'no'})"

    __str__ = __repr__

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "SmtpMailer":
        host = env.get("SMTP_HOST", "").strip()
        from_addr = env.get("SMTP_FROM", "").strip()
        if not host:
            raise MailerError("Email is turned on (EMAIL_ENABLED=true), but SMTP_HOST is not set.")
        if not from_addr:
            raise MailerError("Email is turned on (EMAIL_ENABLED=true), but SMTP_FROM is not set.")
        port_text = env.get("SMTP_PORT", "587").strip() or "587"
        if not port_text.isdigit():
            raise MailerError("SMTP_PORT must be a number, for example 587.")
        return cls(host, int(port_text), env.get("SMTP_USER") or None, env.get("SMTP_PASSWORD") or None, from_addr)

    def _mime(self, msg: EmailMessage) -> MimeMessage:
        m = MimeMessage()
        m["From"] = self.from_addr
        m["To"] = msg.to
        m["Subject"] = msg.subject
        m.set_content(msg.text)
        m.add_alternative(msg.html, subtype="html")
        return m

    def send(self, msg: EmailMessage) -> None:
        mime = self._mime(msg)
        try:
            if self.port == 465:
                server = smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout,
                                          context=ssl.create_default_context())
            else:
                server = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
            with server as s:
                if self.port != 465:
                    s.ehlo()
                    if s.has_extn("starttls"):
                        s.starttls(context=ssl.create_default_context())
                        s.ehlo()
                    elif self._user:   # never send the password over an unencrypted connection
                        raise MailerError("The mail server does not offer STARTTLS, so the login was not sent. "
                                          "Use port 465 (SSL) or a server that supports STARTTLS. "
                                          "The email was not sent.")
                if self._user:
                    s.login(self._user, self._password or "")
                s.send_message(mime)
        except smtplib.SMTPAuthenticationError:
            raise MailerError("The mail server refused the login. Check SMTP_USER and SMTP_PASSWORD.") from None
        except smtplib.SMTPRecipientsRefused:
            raise MailerError(f"The mail server refused the address {msg.to}.") from None
        except smtplib.SMTPSenderRefused:
            raise MailerError("The mail server refused the from address (SMTP_FROM).") from None
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, ConnectionError, TimeoutError, OSError):
            raise MailerError("Could not keep a connection to the mail server (check SMTP_HOST and SMTP_PORT). "
                              "The email was not sent.") from None
        except smtplib.SMTPException as e:
            raise MailerError(f"The mail server returned an error ({type(e).__name__}). "
                              "The email was not sent.") from None


def email_enabled(env: Mapping[str, str] = os.environ) -> bool:
    return env.get("EMAIL_ENABLED", "").strip().lower() == "true"


def mailer_from_env(env: Mapping[str, str] = os.environ):
    """DryRunMailer unless EMAIL_ENABLED=true. May raise MailerError if SMTP settings are missing."""
    return SmtpMailer.from_env(env) if email_enabled(env) else DryRunMailer()
