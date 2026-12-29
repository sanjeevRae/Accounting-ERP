"""Opt-in mail. Never wait for SMTP while holding the accounting transaction."""

from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db.models import Q, Sum
from django.utils.timezone import localdate, now

from .engine import fetch, require
from .models import Company, Document, MailJob, Party


def configure(c, user, data):
    if data["action"] == "mail_invoice":
        d = fetch(Document, c, data.get("id"))
        require(
            settings.MAIL_ENABLED
            and d.kind == "sale"
            and d.party
            and not hasattr(d, "reversal")
            and d.data.get("lines"),
            "Choose an active sales invoice with items.",
        )
        require(d.party.contact == data.get("recipient"), "Review the customer's email again.")
        validate_email(d.party.contact)
        MailJob.objects.create(
            kind="invoice",
            key=f"invoice-{d.pk}-{data['key']}",
            recipient=d.party.contact,
            author=user,
            invoice=d,
            party=d.party,
        )
        return f"Queued email copy of {d.number}"
    p = fetch(Party, c, data.get("party"))
    rules = c.preferences.setdefault("reminders", {})
    if data.get("enabled") == "yes":
        require(
            settings.MAIL_ENABLED and p.kind == "customer" and p.contact == data.get("recipient"),
            "Confirm the customer email address.",
        )
        validate_email(p.contact)
        rules[str(p.pk)] = dict(author=user.pk, email=p.contact)
        action = "Enabled"
    else:
        rules.pop(str(p.pk), None)
        MailJob.objects.filter(party=p, kind="reminder", state="queued").update(state="cancelled")
        action = "Disabled"
    c.save(update_fields=["preferences"])
    return f"{action} weekly reminders for {p.name}"


def outstanding(p):
    return (
        p.document_set.filter(kind="sale", due__lt=localdate(), reversal__isnull=True)
        .annotate(
            paid=Sum(
                "settlements__amount",
                filter=Q(settlements__payment__reversal__isnull=True),
                default=0,
            )
        )
        .order_by("due", "pk")
    )


def schedule_reminders():
    today = localdate()
    for c in Company.objects.filter(preferences__has_key="reminders").iterator():
        rules = c.preferences["reminders"]
        for p in c.party_set.filter(pk__in=list(rules), kind="customer").iterator():
            rule = rules[str(p.pk)]
            if (
                p.contact != rule["email"]
                or p.mailjob_set.filter(
                    kind="reminder", created__gte=now() - timedelta(days=7)
                ).exists()
            ):
                continue
            if any(d.total > d.paid for d in outstanding(p).only("total").iterator()):
                MailJob.objects.get_or_create(
                    key=f"reminder-{p.pk}-{today}",
                    defaults=dict(
                        kind="reminder", party=p, author_id=rule["author"], recipient=p.contact
                    ),
                )


def npr(value):
    sign = "-" if value < 0 else ""
    return f"NPR {sign}{abs(value) // 100:,}.{abs(value) % 100:02d}"


def message(job):
    if job.kind == "login":
        if job.recipient != settings.SECURITY_MAIL:
            return
        a = job.attempt
        return (
            "Khata sign-in from a new address",
            f"Account {a.username} signed in from {a.ip} at {a.created.isoformat()}. If unexpected, revoke the session and review account access.",
        )
    p = job.party
    c = p.company
    if (
        p.contact != job.recipient
        or not c.membership_set.filter(
            user_id=job.author_id, role="Owner", user__is_active=True
        ).exists()
    ):
        return
    if job.kind == "reminder":
        if c.preferences.get("reminders", {}).get(str(p.pk)) != dict(
            author=job.author_id, email=job.recipient
        ):
            return
        lines = [
            f"{d.number} · due {d.due} · {npr(d.total - d.paid)}"
            for d in outstanding(p).only("number", "due", "total").iterator()
            if d.total > d.paid
        ]
        if not lines:
            return
        return "Payment reminder", "\n".join(
            [
                c.name,
                p.name,
                "Outstanding invoices",
                *lines,
                "Please contact us about any payments already made.",
            ]
        )
    d = p.document_set.filter(pk=job.invoice_id, kind="sale", reversal__isnull=True).first()
    if not d:
        return
    lines = [
        f"{r['name']} · {r['qty'] / 1000:g} {r['unit']} · {npr(r['net'] + r['tax'])}"
        for r in d.data["lines"]
    ]
    if d.data.get("rounding"):
        lines.append("Rounding " + npr(d.data["rounding"]))
    issuer = d.data["issuer"]
    return f"Invoice copy {d.number}", "\n".join(
        [
            issuer[0],
            f"PAN {issuer[1]} · {issuer[2]}",
            d.data["party"][0],
            f"Invoice copy {d.number} · issued {d.day} · due {d.due}",
            *lines,
            f"VAT included {npr(d.tax)}",
            f"Total {npr(d.total)}",
        ]
    )


def deliver(limit):
    # Claim before network I/O. A crash after SMTP accepts the message must not
    # cause the next run to automatically send a second copy.
    failed = 0
    ids = list(
        MailJob.objects.filter(state="queued").order_by("pk").values_list("pk", flat=True)[:limit]
    )
    for pk in ids:
        if not MailJob.objects.filter(pk=pk, state="queued").update(state="sending"):
            continue
        job = MailJob.objects.select_related("party__company", "attempt").get(pk=pk)
        try:
            content = message(job)
            if content:
                validate_email(job.recipient)
                state = (
                    "accepted"
                    if send_mail(*content, settings.DEFAULT_FROM_EMAIL, [job.recipient]) == 1
                    else "failed"
                )
            else:
                state = "cancelled"
        except Exception:
            # SMTP exceptions may contain personal data or server credentials.
            state = "failed"
        failed += int(state == "failed")
        MailJob.objects.filter(pk=pk).update(state=state)
    return failed
