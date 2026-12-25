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


def check_limit(request, name):
    ip = request.META.get("REMOTE_ADDR")
    if getattr(settings, "SECURE_PROXY_SSL_HEADER", None):
        import ipaddress

        try:
            ip = str(ipaddress.ip_address(request.META.get("HTTP_X_REAL_IP", ip)))
        except ValueError:
            pass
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
        AccessAttempt.objects.create(ip=ip, username=name, success=user is not None)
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
    factor = AuthFactor.objects.filter(user=request.user).values_list("pk", flat=True).first()
    if factor:
        return request.session.get("verified") == factor
    return enrolling or not settings.REQUIRE_MFA
