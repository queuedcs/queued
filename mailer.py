"""Ticket email notifications. Sends only when SMTP credentials are saved."""
from __future__ import annotations

import smtplib
import socket
import ssl
from email.message import EmailMessage

from config import CFG


def mail_configured() -> bool:
    return bool(CFG.get("SMTP_USER") and CFG.get("SMTP_APP_PASSWORD"))


def smtp_connect(host: str, port: int, timeout: int = 12) -> smtplib.SMTP:
    """Open an SMTP connection over IPv4 when available.

    The live host's IPv6 path to Gmail drops the connection during SMTP AUTH, so
    connect to an IPv4 address while keeping the real hostname for STARTTLS SNI
    and certificate verification.
    """
    addresses: list[str] = []
    try:
        for family, socktype, proto, _, sockaddr in socket.getaddrinfo(
            host, port, socket.AF_INET, socket.SOCK_STREAM
        ):
            ip = str(sockaddr[0])
            if ip not in addresses:
                addresses.append(ip)
    except OSError:
        addresses = []
    last: Exception | None = None
    for ip in addresses:
        try:
            conn = smtplib.SMTP(ip, port, timeout=timeout)
            conn._host = host
            return conn
        except (OSError, smtplib.SMTPException) as exc:
            last = exc
    if addresses and last is not None:
        raise last
    return smtplib.SMTP(host, port, timeout=timeout)


def send_mail(subject: str, body: str, to: str = "") -> bool:
    user = CFG.get("SMTP_USER", "")
    password = CFG.get("SMTP_APP_PASSWORD", "")
    recipient = to or CFG.get("SUPPORT_EMAIL", "") or user
    if not user or not password or not recipient:
        return False
    subject = " ".join(str(subject).split())[:160]
    msg = EmailMessage()
    msg["From"] = user
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)
    host = CFG.get("SMTP_HOST", "smtp.gmail.com")
    try:
        port = int(CFG.get("SMTP_PORT", "587") or 587)
    except ValueError:
        port = 587
    try:
        with smtp_connect(host, port, timeout=12) as s:
            s.starttls(context=ssl.create_default_context())
            s.login(user, password)
            s.send_message(msg)
        return True
    except Exception:
        return False


def support_ticket_mail(subject: str, body: str, steamid: str, ticket_id: str) -> bool:
    return send_mail(
        "[Queued ticket] " + subject,
        "SteamID: " + steamid + "\nTicket: " + ticket_id + "\n\n" + body,
    )
