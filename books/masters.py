"""Company-scoped master changes under execute's company lock."""

from .engine import CHART, fetch, field, pan, require
from .models import Account, MailJob, Party


def check_revision(record, data):
    require(
        str(data.get("revision")) == str(record.revision), "Record changed. Reload before saving."
    )


def change_fields(record, fields):
    changes = {
        name: [getattr(record, name), value]
        for name, value in fields.items()
        if value != getattr(record, name)
    }
    require(changes, "No changes to save.")
    for name, (_, value) in changes.items():
        setattr(record, name, value)
    record.revision += 1
    record.save(update_fields=[*changes, "revision"])
    return dict(id=record.pk, changes=changes)


def contact(c, data):
    editing = data["action"] == "edit_party"
    p = fetch(Party, c, data.get("party")) if editing else None
    kind = p.kind if p else data.get("kind")
    require(kind in ("customer", "supplier"), "Invalid party type.")
    if p:
        check_revision(p, data)
        require(data.get("kind", kind) == kind, "Contact type cannot be changed.")
        require(
            all(k in data for k in ("contact", "address", "pan")), "Submit the full contact form."
        )
    name = field(data, "name", 120)
    require(
        not c.party_set.filter(name__iexact=name).exclude(pk=p.pk if p else None).exists(),
        "This contact name is already in use.",
    )
    values = dict(
        name=name,
        pan=pan(data),
        contact=field(data, "contact", 120, False),
        address=field(data, "address", 180, False),
    )
    if not p:
        p = c.party_set.create(kind=kind, **values)
        return "Added " + kind + " " + name, {"id": p.pk}
    result = change_fields(p, values)
    message = f"Edited {kind} #{p.pk} · " + ", ".join(result["changes"])
    if "contact" in result["changes"]:
        # Never carry consent or unsent mail to a different recipient.
        if c.preferences.get("reminders", {}).pop(str(p.pk), None):
            c.save(update_fields=["preferences"])
            message += " · reminders disabled"
        cancelled = MailJob.objects.filter(party=p, state="queued").update(state="cancelled")
        if cancelled:
            message += f" · cancelled {cancelled} queued messages"
    return message, result


def group_path(data):
    group = field(data, "group", 70, False)
    parts = [part.strip() for part in group.split("/")]
    require(not group or all(parts), "Enter a group name at every level.")
    return "/".join(parts)


def can_rename(code):
    return code.isdigit() and not any(code in codes for codes in CHART.values())


def edit_account(c, data):
    account = fetch(Account, c, data.get("id"))
    check_revision(account, data)
    require(
        all(
            data.get(k, getattr(account, k)) == getattr(account, k)
            for k in ("book", "kind", "code")
        ),
        "Account code, class and register are fixed.",
    )
    name = field(data, "name", 100)
    require(
        name == account.name or can_rename(account.code),
        "Built-in ledger names are fixed. Only their reporting group can change.",
    )
    require(
        not c.account_set.exclude(pk=account.pk).filter(name__iexact=name).exists(),
        "This ledger name is already in use.",
    )
    require("group" in data, "Submit the full ledger form.")
    result = change_fields(account, dict(name=name, group=group_path(data)))
    return f"Edited ledger {account.code} · " + ", ".join(result["changes"]), result


def check_credit(party, total, data, info, owner):
    from django.db.models import Sum

    from .models import Entry

    override = data.get("credit_override")
    limit = party.credit_limit
    if limit is None:
        require(not override, "Credit limit changed. Reload the invoice.")
        return
    outstanding = (
        Entry.objects.filter(document__party=party, account__code="1100").aggregate(
            value=Sum("amount")
        )["value"]
        or 0
    )
    excess = outstanding + total - limit
    if excess <= 0:
        require(not override, "Balance changed. Review and post without an override.")
        return
    require(
        override, "Credit limit exceeded. Record a receipt or ask the owner to review the limit."
    )
    require(owner, "Only an owner can authorize a credit exception.")
    require(
        isinstance(override, dict)
        and override.get("party") == party.pk
        and override.get("limit") == limit
        and override.get("outstanding") == outstanding
        and override.get("total") == total,
        "Credit exposure changed. Reload and review the invoice.",
    )
    info["credit_override"] = dict(
        limit=limit, outstanding=outstanding, excess=excess, reason=field(override, "reason", 200)
    )
