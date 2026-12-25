"""Password throttling and optional authenticator verification."""

import base64
import hashlib
import time
from datetime import timedelta

import pyotp
from cryptography.fernet import Fernet
from django.conf import settings
from django.contrib.auth import authenticate
from django.db import transaction
from django.utils.timezone import now

from .engine import require
from .models import AccessAttempt, AuthFactor


def vault():
    key = hashlib.sha256(("khata/totp/" + settings.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def valid(factor, token):
    counter = int(time.time()) // 30
    if not isinstance(token, str) or not token.isascii() or not token.isdigit() or len(token) != 6:
        return False
    totp = pyotp.TOTP(vault().decrypt(bytes(factor.encrypted)).decode())
    if counter <= factor.counter or not totp.verify(token, for_time=counter * 30):
        return False
    factor.counter = counter
    return True


def client_ip(request):
    ip = request.META.get("REMOTE_ADDR")
    if getattr(settings, "SECURE_PROXY_SSL_HEADER", None):
        import ipaddress

        try:
            ip = str(ipaddress.ip_address(request.META.get("HTTP_X_REAL_IP", ip)))
        except ValueError:
            pass
    return ip


def check_limit(request, name):
    ip = client_ip(request)
    failures = AccessAttempt.objects.filter(
        success=False, created__gt=now() - timedelta(minutes=10)
    )
    require(
        failures.filter(username=name).count() < 6 and failures.filter(ip=ip).count() < 40,
        "Too many failed attempts. Try again after ten minutes.",
    )
    return ip


def sign_in(request, name, password, token):
    ip = check_limit(request, name)
    user = authenticate(request, username=name, password=password)
    with transaction.atomic():
        if user:
            factor = AuthFactor.objects.select_for_update().filter(user=user).first()
            if factor:
                if valid(factor, token):
                    factor.save(update_fields=["counter"])
                    request.session["verified"] = factor.pk
                else:
                    user = None
        attempt = AccessAttempt.objects.create(ip=ip, username=name, success=user is not None)
        if user and settings.MAIL_ENABLED and settings.SECURITY_MAIL and ip:
            from .models import MailJob

            if (
                not AccessAttempt.objects.filter(
                    username=name, ip=ip, success=True, created__gte=now() - timedelta(days=30)
                )
                .exclude(pk=attempt.pk)
                .exists()
            ):
                MailJob.objects.create(
                    key=f"login-{attempt.pk}",
                    kind="login",
                    attempt=attempt,
                    recipient=settings.SECURITY_MAIL,
                )
    require(user, "Invalid credentials or authenticator code.")
    return user


def enrollment(request, data):
    user = request.user
    require(
        not settings.DEMO and not AuthFactor.objects.filter(user=user).exists(),
        "Enrollment unavailable.",
    )
    ip = check_limit(request, user.username)
    if data["action"] == "begin_mfa":
        if not user.check_password(data.get("password", "")):
            AccessAttempt.objects.create(ip=ip, username=user.username, success=False)
            raise ValueError("Invalid password.")
        secret = pyotp.random_base32()
        request.session["setup"] = [vault().encrypt(secret.encode()).decode(), time.time()]
        return {"secret": secret}
    pending = request.session.get("setup")
    require(pending and time.time() - pending[1] < 300, "Start enrollment again.")
    factor = AuthFactor(user=user, encrypted=pending[0].encode(), counter=-1)
    if not valid(factor, data.get("token")):
        AccessAttempt.objects.create(ip=ip, username=user.username, success=False)
        raise ValueError("Invalid or expired authenticator code.")
    factor.save()
    del request.session["setup"]
    request.session.cycle_key()
    request.session["verified"] = factor.pk
    return {}


def authorized(request, *, enrolling=False):
    if not request.user.is_authenticated:
        return False
    if not settings.DEMO and not active_device(request):
        from django.contrib.auth import logout

        logout(request)
        return False
    factor = AuthFactor.objects.filter(user=request.user).values_list("pk", flat=True).first()
    if factor:
        return request.session.get("verified") == factor
    return enrolling or not settings.REQUIRE_MFA


def active_device(request):
    import secrets

    from .models import Device

    token = request.session.get("device")
    if not token:
        token = secrets.token_urlsafe(32)
        request.session["device"] = token
        Device.objects.create(
            user=request.user,
            identifier=token,
            agent=request.META.get("HTTP_USER_AGENT", "")[:180],
            ip=client_ip(request),
        )
        return True
    record = Device.objects.filter(user=request.user, identifier=token, revoked=False).first()
    if not record or (now() - record.seen).total_seconds() > settings.IDLE_MINUTES * 60:
        return False
    if (now() - record.seen).total_seconds() > 30:
        Device.objects.filter(pk=record.pk).update(seen=now())
    return True


def devices(request):
    rows = request.user.device_set.filter(
        revoked=False, seen__gte=now() - timedelta(minutes=settings.IDLE_MINUTES)
    ).order_by("-seen")
    return dict(
        devices=[
            dict(
                id=r.pk,
                current=r.identifier == request.session.get("device"),
                agent=r.agent,
                ip=r.ip,
                seen=r.seen,
            )
            for r in rows[:50]
        ],
        attempts=list(
            AccessAttempt.objects.filter(username=request.user.username)
            .order_by("-pk")
            .values("ip", "created", "success")[:10]
        ),
    )


def scan(content):
    """ClamAV INSTREAM over a local Unix socket. Fail closed when configured."""
    import socket
    import struct

    if not settings.CLAMD_SOCKET:
        return
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as agent:
            agent.settimeout(5)
            agent.connect(settings.CLAMD_SOCKET)
            agent.sendall(b"zINSTREAM\x00")
            for offset in range(0, len(content), 65536):
                block = content[offset : offset + 65536]
                agent.sendall(struct.pack(">I", len(block)) + block)
            agent.sendall(bytes(4))
            with agent.makefile("rb") as result:
                reply = result.read(len(b"stream: OK\x00"))
    except OSError:
        raise ValueError("Scanner unavailable. Attachment blocked.")
    require(reply == b"stream: OK\x00", "Attachment rejected by scanner.")
