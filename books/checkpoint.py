"""Unposted drafts belong to one membership. Posting and discard consume the request ID."""

import base64
import json
from uuid import UUID

from cryptography.fernet import Fernet
from django.db import transaction
from django.utils.crypto import salted_hmac
from django.utils.timezone import now

from .engine import field, require
from .models import Company, Draft, Event, Membership

DRAFTS = {
    "wip_start",
    "wip_finish",
    "reserve",
    "request_goods",
    "loan",
    "funds",
    "tax_payment",
    "sale",
    "purchase",
    "pos",
    "quote",
    "journal",
    "receipt",
    "payment",
    "expense",
    "asset",
    "party",
    "product",
    "account",
    "advance",
    "apply",
    "credit",
    "debit",
    "order",
    "produce",
    "transfer",
    "lead",
    "open_shift",
    "close_shift",
    "statement",
    "disposal",
    "fulfill",
}
PRIVATE = {
    "edit_product",
    "staff_advance",
    "scrap",
    "employee",
    "payroll",
    "budget",
    "project",
    "warehouse",
    "count",
    "opening",
    "schedule",
}


def device_key(m):
    return base64.urlsafe_b64encode(
        salted_hmac(
            "khata/device", f"{m.user_id}/{m.company_id}/{m.pk}/{m.role}", algorithm="sha256"
        ).digest()
    ).decode()


def vault(m):
    return Fernet(
        base64.urlsafe_b64encode(
            salted_hmac(
                "khata/draft", f"{m.user_id}/{m.company_id}/{m.pk}", algorithm="sha256"
            ).digest()
        )
    )


COUNTER_ACTIONS = {"pos", "open_shift", "close_shift"}


def allowed(m):
    if m.role == "Cashier":
        return COUNTER_ACTIONS
    return DRAFTS | PRIVATE if m.role == "Owner" else DRAFTS if m.role == "Accountant" else set()


def scope(m):
    return f"{m.user_id}-{m.company_id}-{m.pk}-{m.role}"


def available(m):
    cipher = vault(m)
    records = []
    for d in m.draft_set.filter(kind__in=allowed(m)).order_by("-revision"):
        records.append(json.loads(cipher.decrypt(bytes(d.encrypted))))
    return dict(
        drafts=records,
        draftKinds=sorted(allowed(m)),
        workspace=m.workspace,
        deviceKey=device_key(m),
        scope=f"{m.user_id}-{m.company_id}-{m.pk}-{m.role}",
    )


@transaction.atomic
def checkpoint(user, data):
    c = Company.objects.select_for_update().get(pk=data["cid"])
    m = Membership.objects.get(user=user, company=c)
    require(
        data.get("scope") == f"{user.pk}-{c.pk}-{m.pk}-{m.role}",
        "Access changed. Reload the workspace.",
    )
    require(not m.access.get("requests_only"), "Book access restricted.")
    mode = data["action"]
    if mode == "location":
        state = data["location"]
        require(isinstance(state, dict) and len(json.dumps(state)) < 2048, "Invalid workspace.")
        m.workspace = state
        m.visited = now()
        m.save(update_fields=["workspace", "visited"])
        return {}
    key = UUID(field(data, "key", 36))
    event = c.event_set.filter(key=key).first()
    if event:
        require(event.user == user, "Unavailable draft.")
        return {"done": True, "doc": event.result.get("doc")}
    if mode == "check_draft":
        return {}
    if mode == "discard":
        m.draft_set.filter(key=key).delete()
        Event.objects.create(company=c, user=user, key=key, message="Discarded unposted draft")
        return {"done": True}
    body = data["draft"]
    require(
        isinstance(body, dict) and body.get("key") == str(key) and body.get("kind") in allowed(m),
        "Invalid draft.",
    )
    raw = json.dumps(body).encode()
    require(
        len(raw) <= 750000
        and not any(
            k in raw.lower() for k in [b'"password":', b'"token":', b'"secret":', b'"file":']
        ),
        "Unsupported draft fields or size.",
    )
    revision = body["revision"]
    require(type(revision) is int and 0 < revision < 2**53, "Invalid draft revision.")
    draft = m.draft_set.filter(key=key).first()
    if draft and draft.revision > revision:
        return {"newer": True}
    require(draft or m.draft_set.count() < 25, "Finish or discard an existing draft first.")
    Draft.objects.update_or_create(
        membership=m,
        key=key,
        defaults=dict(kind=body["kind"], revision=revision, encrypted=vault(m).encrypt(raw)),
    )
    return {"saved": True}
