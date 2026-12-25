"""Durable review queue. Each checkpoint is committed together with its vouchers."""

import base64
import csv
import hashlib
import json
from collections import Counter
from datetime import timedelta
from itertools import groupby
from uuid import UUID

from cryptography.fernet import InvalidToken
from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils.timezone import now

from .checkpoint import vault
from .conversion import as_csv, workbook
from .cutover import number
from .engine import field, require
from .history import HEADERS, replay
from .import_files import (
    ALIASES,
    MAX_BYTES,
    MAX_ROWS,
    inspect_file,
    normalized,
    reader_for,
    records,
)
from .models import Company, Entry, Event, ImportRun, Membership
from .profiles import PROFILES, ledger_matches
from .tally import vouchers

NAMES = {
    "id": ["voucher number", "voucher no", "vch no", "bill no", "invoice no", "source id"],
    "kind": ["voucher type", "vch type", "transaction type", "type"],
    "day": ["voucher date", "vch date", "bill date", "invoice date", "date"],
    "total": ["invoice total", "bill total", "net amount", "gross total", "voucher total"],
    "vat": ["vat amount", "tax amount"],
    "cash": ["bank code", "cash account", "payment ledger"],
    "account": ["ledger code", "account code"],
    "memo": ["narration", "remarks", "description"],
    "against": ["against ref", "original id", "bill reference"],
    "price": ["unit rate", "rate"],
    "party": ["contact name", "customer name", "account name"],
    "qty": ["billed qty"],
    "tds": ["tds amount"],
    "fx_rate": ["exchange rate"],
    "actual": ["actual npr"],
    "amount": ["allocated amount"],
}
KINDS = {
    "sales": "sale",
    "salesinvoice": "sale",
    "purchaseinvoice": "purchase",
    "salesreturn": "credit",
    "purchasereturn": "debit",
    "creditnote": "credit",
    "debitnote": "debit",
    "cashsale": "pos",
    "cashsales": "pos",
    "bankreceipt": "receipt",
    "bankpayment": "payment",
    "taxpayment": "tax_payment",
}


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def spreadsheet(c, text, source):
    names, reader = reader_for(text)
    mapping = {}
    profile = PROFILES.get(source, {})
    for name in HEADERS:
        candidates = [name, *NAMES.get(name, []), *ALIASES.get(name, [])]
        if name in ("sku", "warehouse", "qty", "party"):
            candidates.extend(profile.get(name, []))
        hits = [h for h in names if normalized(h) in {normalized(v) for v in candidates}]
        if name in names:
            hits = [name]
        require(len(hits) <= 1, f"Ambiguous {name} column. Use the template headings.")
        if hits:
            mapping[name] = hits[0]
    require(
        len(set(mapping.values())) == len(mapping),
        "Column matches multiple fields. Use template headings.",
    )
    missing = set(HEADERS[:5]) - mapping.keys()
    require(not missing, "Missing columns · " + ", ".join(sorted(missing)))
    unused = set(names) - set(mapping.values())
    require(
        not unused,
        "Review unrecognized columns before removing · " + ", ".join(sorted(unused))[:300],
    )
    match = ledger_matches(c)
    positions = {k: names.index(v) for k, v in mapping.items()}
    try:
        for i, line in enumerate(reader, 2):
            require(len(line) == len(names), f"History row {i} has the wrong number of columns.")
            row = {k: line[j].strip() for k, j in positions.items()}
            kind = normalized(row["kind"])
            row["kind"] = KINDS.get(kind, kind)
            if kind == "contra":
                row.update(kind="funds", purpose="Transfer")
            for k in ["account", "cash"] + (["destination"] if row["kind"] == "funds" else []):
                if row.get(k):
                    row[k] = match(row[k]) or row[k]
            yield row
    except csv.Error as exc:
        raise ValueError("Check history CSV quoting.") from exc


def chunks(c, data, source):
    fmt = data.get("format")
    if fmt in ("xml", "xlsx"):
        raw = field(data, "encoded", MAX_BYTES * 4 // 3)
        content = base64.b64decode(raw, validate=True)
        if fmt == "xml":
            require(source.startswith("Tally"), "Select a Tally profile for XML.")
            rows = vouchers(c, content)
        else:
            rows = spreadsheet(c, workbook(content)["text"], source)
    else:
        rows = spreadsheet(c, data.get("text"), source)
    batches = []
    block = []
    seen = set()
    n = 0

    def flush():
        batches.append(as_csv([HEADERS, *block]))
        block.clear()

    for ref, group in groupby(rows, key=lambda r: r["id"].upper()):
        require(
            0 < len(ref) <= 100 and ref not in seen,
            "Use unique voucher IDs with consecutive lines.",
        )
        seen.add(ref)
        lines = []
        for row in group:
            require(
                not lines or row["id"] == lines[0][0], "Use identical source IDs on every line."
            )
            n += 1
            require(
                n <= MAX_ROWS and len(lines) < 100 and all(len(v) <= 350 for v in row.values()),
                "Use up to 5,000 rows, 100 lines per voucher and 350 characters per field.",
            )
            lines.append([row.get(h, "") for h in HEADERS])
        if block and ((len(seen) - 1) % 50 == 0 or len(block) + len(lines) > 500):
            flush()
        block.extend(lines)
    if block:
        flush()
    require(
        batches and sum(len(b.encode()) for b in batches) <= 3_000_000,
        "No voucher lines or converted data exceeds 3 MB.",
    )
    return batches


def closing(c, text):
    if not text:
        return None
    info = inspect_file(dict(sheet="balances", text=text))
    match = ledger_matches(c)
    totals = Counter()
    for _, at, row in records({"balances": {"text": text, "mapping": info["mapping"]}}):
        k = match(row["code"])
        require(k, f"{at} · Unmatched account {row['code'][:80]}.")
        dr, cr = [number(row, key, blank=True) for key in ("debit", "credit")]
        require(bool(dr) != bool(cr), f"{at} · Supply one positive debit or credit.")
        totals[k] += dr - cr
    require(not sum(totals.values()), "Source closing trial balance must balance.")
    return dict(totals)


def balances(c):
    return {
        k: v
        for k, v in Entry.objects.filter(document__company=c)
        .values_list("account__code")
        .annotate(net=Sum("amount"))
        if v
    }


def encrypted(m, value):
    return vault(m).encrypt(json.dumps(value, ensure_ascii=False).encode())


def contents(run):
    try:
        value = json.loads(vault(run.owner).decrypt(bytes(run.encrypted)))
    except InvalidToken as exc:
        raise ValueError("Cannot read the saved files. Verify the installation key.") from exc
    require(digest([run.source, value]) == run.digest, "Checkpoint changed. Upload again.")
    return value


def version(c):
    return c.event_set.order_by("-id").values_list("id", flat=True).first() or 0


def describe(run, detail=False):
    info = dict(
        id=run.pk,
        mode=run.mode,
        source=run.source,
        state=run.state,
        total=run.total,
        done=run.done,
        updated=run.updated,
        error=run.error,
        owner=run.owner.user.username,
        approved=bool(run.approved),
        digest=run.digest,
    )
    if detail:
        info["report"] = {} if run.state == "running" else run.report
    return info


def access(m):
    require(
        not settings.DEMO
        and m.user.is_active
        and m.role in ("Owner", "Accountant")
        and not m.access.get("requests_only"),
        "Import unavailable.",
    )


def get_run(m, pk):
    run = (
        ImportRun.objects.select_related("owner__user")
        .defer("encrypted")
        .get(pk=pk, company=m.company)
    )
    require(
        run.owner_id == m.pk
        or (m.role == "Accountant" and run.state == "review" and run.report.get("review")),
        "Import unavailable.",
    )
    return run


def enqueue(m, data):
    source = field(data, "source", 50)
    mode = data["mode"]
    require(mode in ("draft", "history"), "Select import type.")
    c = m.company
    if mode == "draft":
        value = data["payload"]
        require(
            isinstance(value, dict)
            and isinstance(value.get("files"), dict)
            and value.get("source") == source
            and len(json.dumps(value, ensure_ascii=False).encode()) <= 2_500_000,
            "Check opening files and source.",
        )
        total = 0
    else:
        require(m.role == "Owner", "Only an owner can queue history.")
        value = dict(batches=chunks(c, data, source), closing=closing(c, data.get("closing")))
        total = len(value["batches"])
    key = UUID(field(data, "key", 36))
    checksum = digest([source, value])
    prior = m.import_runs.filter(key=key).first()
    if prior:
        require(prior.digest == checksum and prior.mode == mode, "Upload identifier reused.")
        return describe(prior)
    require(
        m.import_runs.exclude(state__in=["complete", "discarded"]).count() < 10,
        "Finish or discard a saved import first.",
    )
    run = ImportRun.objects.create(
        company=c,
        owner=m,
        mode=mode,
        source=source,
        key=key,
        digest=checksum,
        encrypted=encrypted(m, value),
        state="draft" if mode == "draft" else "checking",
        total=total,
    )
    return describe(run)


def check_owner(run):
    access(run.owner)
    require(
        run.owner.company_id == run.company_id and run.owner.role == "Owner",
        "Owner access changed.",
    )


def validate(run):
    c = run.company
    data = contents(run)
    expected = data["closing"]
    marks = []
    rows = []
    run.version = version(c)
    # Let cross-batch settlements see their invoices. Roll back the entire trial.
    with transaction.atomic():
        for text in data["batches"]:
            report = replay(c, run.owner.user, dict(text=text, source=run.source))
            rows.extend(report["vouchers"])
            marks.append(digest([report["vouchers"], report["movements"]]))
        projected = balances(c)
        transaction.set_rollback(True)
    before = balances(c)
    codes = sorted(set(before) | set(projected) | set(expected or {}))
    run.report = dict(
        vouchers=rows,
        checks=marks,
        review=c.review_journals,
        compared=expected is not None,
        accounts=[
            [
                k,
                before.get(k, 0),
                projected.get(k, 0),
                expected.get(k, 0) if expected is not None else None,
            ]
            for k in codes
        ],
        matches=expected is None or all(projected.get(k, 0) == expected.get(k, 0) for k in codes),
    )
    run.report["revision"] = digest([run.digest, run.version, run.report])
    run.state = "review" if run.report["matches"] else "mismatch"
    run.approved = run.reviewer = None


def review_valid(run):
    if run.company.review_journals:
        require(
            run.approved
            and run.reviewer
            and run.reviewer.company_id == run.company_id
            and run.reviewer.role == "Accountant"
            and run.reviewer.user_id != run.owner.user_id,
            "Obtain separate accountant approval.",
        )
        access(run.reviewer)


def post_chunk(run):
    c = run.company
    require(
        version(c) == run.version,
        "Books changed. Reconcile completed batches before starting another import.",
    )
    review_valid(run)
    data = contents(run)
    text = data["batches"][run.done]
    report = replay(c, run.owner.user, dict(text=text, source=run.source))
    require(
        digest([report["vouchers"], report["movements"]]) == run.report["checks"][run.done],
        "Posting differs from preview.",
    )
    ids = list(
        c.sourcevoucher_set.filter(reference__in=[v[0].upper() for v in report["vouchers"]])
        .order_by("document_id")
        .values_list("document_id", flat=True)
    )
    run.done += 1
    event = Event.objects.create(
        company=c,
        user=run.owner.user,
        message=f"History import #{run.pk} · {run.source} · {run.done}/{run.total} · {len(ids)} vouchers",
        result=dict(imported=ids, history=report["digest"], run=run.pk, reviewer=run.reviewer_id),
    )
    run.version = event.pk
    if run.done == run.total:
        actual = balances(c)
        require(
            actual == {k: target for k, _, target, _ in run.report["accounts"] if target},
            "Posted balances differ from preview.",
        )
        run.state = "complete"
        run.encrypted = b""


def step(pk):
    try:
        with transaction.atomic():
            cid = ImportRun.objects.values_list("company_id", flat=True).get(pk=pk)
            c = Company.objects.select_for_update().get(pk=cid)
            run = ImportRun.objects.select_for_update().get(pk=pk, company=c)
            if run.state not in ("checking", "running"):
                return
            check_owner(run)
            run.company = c
            if run.state == "checking":
                validate(run)
            else:
                post_chunk(run)
            run.error = ""
            if run.state == "running":
                run.save(update_fields=["updated", "done", "version", "error"])
            else:
                run.save()
    except (ValueError, ObjectDoesNotExist, IntegrityError) as exc:
        reason = (
            str(exc)
            if type(exc) is ValueError
            else "Review duplicate records, missing references or access."
        )
        ImportRun.objects.filter(pk=pk, state__in=["checking", "running"]).update(
            state="failed", error=reason[:450]
        )


def handle(user, data):
    action = data["action"]
    m = Membership.objects.select_related("company", "user").get(user=user, company_id=data["cid"])
    access(m)
    if action == "import_queue":
        items = m.import_runs.exclude(state="discarded").order_by("-pk")
        reviews = (
            m.company.importrun_set.filter(state="review", report__review=True).exclude(owner=m)
            if m.role == "Accountant"
            else []
        )
        return dict(
            jobs=[
                describe(r)
                for r in [
                    *items.select_related("owner__user").defer("encrypted", "report")[:30],
                    *reviews[:20],
                ]
            ]
        )
    if action == "import_status":
        return describe(get_run(m, data["id"]), True)
    if action == "import_lines":
        from .history import parse

        run = get_run(m, data["id"])
        require(run.state in ("review", "mismatch", "paused"), "Review an unposted or paused job.")
        batch = int(data["batch"])
        require(0 <= batch < run.total, "Choose a valid batch.")
        rows = parse(contents(run)["batches"][batch])
        return dict(rows=rows)
    if action == "import_step":
        run = get_run(m, data["id"])
        require(
            run.owner_id == m.pk
            and m.role == "Owner"
            and (run.total == 1 or run.state == "running"),
            "Use the background worker to check larger imports.",
        )
        step(run.pk)
        return {}
    with transaction.atomic():
        c = Company.objects.select_for_update().get(pk=m.company_id)
        m = c.membership_set.get(pk=m.pk, user=user)
        access(m)
        if action == "import_save":
            return enqueue(m, data)
        run = get_run(m, data["id"])
        if action == "import_restore":
            require(run.state == "draft", "Select a saved opening.")
            return dict(payload=contents(run))
        if run.owner_id != m.pk:
            require(
                action == "import_sign"
                and data.get("revision") == run.report["revision"]
                and version(c) == run.version,
                "Review the current preview.",
            )
            run.reviewer = m
            run.approved = now()
        elif action == "import_discard":
            require(
                run.state not in ("complete", "running", "discarded"),
                "Pause before discarding a pending job.",
            )
            run.encrypted = b""
            run.state = "discarded"
            run.report = {}
        elif action == "import_pause":
            require(run.state == "running", "Select an active job.")
            run.state = "paused"
        elif action == "import_start":
            check_owner(run)
            require(
                run.state in ("review", "paused", "failed")
                and run.report.get("matches")
                and data.get("revision") == run.report["revision"]
                and version(c) == run.version,
                "Review the matching preview. Books may have changed.",
            )
            review_valid(run)
            require(
                not run.approved or run.done or now() - run.approved < timedelta(minutes=30),
                "Ask the accountant to renew approval.",
            )
            run.state = "running"
        elif action == "import_retry":
            require(
                run.state in ("failed", "review", "mismatch") and not run.done,
                "Only an unposted job can be rechecked.",
            )
            run.state = "checking"
            run.report = {}
            run.reviewer = run.approved = None
        else:
            raise ValueError("Invalid import operation.")
        run.error = ""
        run.save()
        return describe(run)
