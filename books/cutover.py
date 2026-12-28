"""Build a read-only migration plan, then rebuild under execute's company lock."""

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass

from django.conf import settings
from django.core import signing
from django.db.models import Sum
from django.utils.timezone import localdate

from .engine import CHART, LIMIT, PREFIX, amount, field, pan, read_day, require
from .import_files import records
from .models import Account, Document, Entry, Lot, Movement, Party, Product, Warehouse

DETAIL_CODES = {"1100", "1200", "1400", "1500", "1510", "2000", "2400"}
TAX_CODES = {"1300", "1310", "2100", "2200"}
SALT = "books.cutover.v1"


def number(row, key, scale=100, *, blank=False):
    raw = row.get(key, "")
    if not raw and blank:
        return 0
    require(
        re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", raw),
        f"Enter a plain non-negative number for {key}.",
    )
    return amount(raw.replace(",", ""), scale)


def unique(items, key):
    require(key not in items, f"Duplicate or already in use • {key}.")


def dated(row, key):
    value = read_day(row.get(key))
    require(str(value) == row.get(key), f"Enter {key} as YYYY-MM-DD (AD).")
    return value


@dataclass
class Voucher:
    doc: Document
    lines: dict
    move: Movement | None


class Plan:
    def __init__(self, company, user, data):
        self.company = c = company
        self.user = user
        self.day = dated(data, "day")
        require(self.day <= localdate(), "Choose a cutover date through today.")
        self.source = field(data, "source", 50)
        self.accounts = {a.code: a for a in c.account_set.all()}
        self.names = {a.name.casefold() for a in self.accounts.values()}
        self.contacts = {p.name.casefold(): p for p in c.party_set.all()}
        self.items = {p.sku.upper(): p for p in c.product_set.all()}
        self.warehouses = {w.name.casefold(): w for w in c.warehouse_set.all()}
        self.new = {model: [] for model in (Account, Party, Product, Warehouse, Lot)}
        self.refs = set()
        self.locations = set()
        self.lots = {}
        if "stock" in data.get("files", {}):
            # An opening reversal retains the lot and its original dates.
            self.lots = {
                (lot.product.sku.upper(), lot.code): lot
                for lot in c.lot_set.select_related("product")
            }
        self.serials = set()
        self.vouchers = []
        self.counts = Counter()
        self.numbers = Counter()
        if set(data.get("files", {})) & {"balances", "stock", "bills", "advances", "assets"}:
            from django.db.models import Count

            self.numbers.update(dict(c.document_set.values_list("kind").annotate(n=Count("id"))))
        self.expected = {}
        self.mapping = data.get("files", {}).get("balances", {}).get("ledgers", {})
        require(
            isinstance(self.mapping, dict)
            and all(isinstance(v, str) for v in self.mapping.values()),
            "Check the ledger mapping.",
        )
        self.source_codes = set()
        self.details = Counter()
        self.samples = {}
        for sheet, at, row in records(data.get("files")):
            self.counts[sheet] += 1
            sample = self.samples.setdefault(sheet, [])
            if len(sample) < 3:
                sample.append(row)
            try:
                getattr(self, "read_" + sheet)(row)
            except ValueError as exc:
                raise ValueError(f"{at} • {exc}") from exc
        if self.vouchers or self.expected:
            require(self.mapping.keys() <= self.source_codes, "Remove unused ledger mappings.")
            # Compensated openings leave an audit trail and retain their original numbers.
            prior = c.document_set.all()
            undone = prior.filter(data__has_key="opening_undo")
            require(
                not c.lock
                and not prior.exclude(data__has_key="opening_undo")
                .exclude(pk__in=undone.values("reversal_of_id"))
                .exists(),
                "Opening balances need a company with no vouchers or period locks. Use a new company.",
            )
            if prior.exists():
                from django.db.models import Max

                require(
                    self.day >= prior.aggregate(d=Max("day"))["d"],
                    "Choose the same or a later cutover date after reversal.",
                )
            self.finish()
        self.summary = dict(
            day=str(self.day),
            source=self.source,
            counts=dict(self.counts),
            vouchers=len(self.vouchers),
            total=sum(v for v in self.expected.values() if v > 0),
            balances=[
                [code, self.accounts[code].name, value]
                for code, value in sorted(self.expected.items())
            ],
        )
        self.digest = hashlib.sha256(
            json.dumps(
                [c.pk, c.name, c.pan, c.review_journals, self.numbers, self.summary, data["files"]],
                sort_keys=True,
                ensure_ascii=False,
            ).encode()
        ).hexdigest()

    def read_accounts(self, row):
        code = field(row, "code", 12)
        require(re.fullmatch("[0-9]+", code), "Use a numeric account code.")
        unique(self.accounts, code)
        name = field(row, "name", 100)
        unique(self.names, name.casefold())
        kind = row["kind"].title()
        require(kind in CHART, "Choose Asset, Liability, Equity, Income or Expense.")
        book = row.get("book", "").lower()
        require(
            not book or (book in ("bank", "cash") and kind == "Asset"),
            "Only assets can use bank or cash books.",
        )
        obj = Account(
            company=self.company,
            name=name,
            code=code,
            kind=kind,
            group=field(row, "group", 70, False),
            book=book,
        )
        self.accounts[code] = obj
        self.names.add(name.casefold())
        self.new[Account].append(obj)

    def read_contacts(self, row):
        name = field(row, "name", 120)
        unique(self.contacts, name.casefold())
        kind = row["kind"].casefold()
        if kind in ("debtor", "debtors", "sundry debtors", "trade debtors", "customers"):
            kind = "customer"
        if kind in (
            "creditor",
            "creditors",
            "sundry creditors",
            "vendor",
            "trade creditors",
            "suppliers",
        ):
            kind = "supplier"
        require(kind in ("customer", "supplier"), "Choose customer or supplier.")
        limit = number(row, "limit") if row.get("limit") else None
        require(limit is None or kind == "customer", "Only customers can have a credit limit.")
        obj = Party(
            company=self.company,
            name=name,
            kind=kind,
            pan=pan(row),
            contact=field(row, "contact", 120, False),
            address=field(row, "address", 180, False),
            credit_limit=limit,
        )
        self.contacts[name.casefold()] = obj
        self.new[Party].append(obj)

    def read_items(self, row):
        sku = field(row, "sku", 40).upper()
        require(len(sku) <= 40, "SKU too long.")
        unique(self.items, sku)
        stock = row["stock"].lower()
        tax = row["taxable"].lower()
        require(
            stock in ("yes", "no") and tax in ("yes", "no", "zero"),
            "Use yes/no for stock and yes/no/zero for taxable.",
        )
        tracking = field(row, "tracking", 8, False).lower() or "none"
        require(
            tracking == "none" or (stock == "yes" and tracking in ("batch", "serial")),
            "Use none, batch or serial for stocked items. Services require none.",
        )
        reorder = number(row, "reorder", 1, blank=True)
        require(reorder <= 2147483647, "Reorder quantity out of range.")
        obj = Product(
            company=self.company,
            sku=sku,
            name=field(row, "name", 120),
            unit=field(row, "unit", 20),
            price=number(row, "price"),
            stock=stock == "yes",
            taxable=tax == "yes",
            zero_rated=tax == "zero",
            reorder=reorder,
            tracking=tracking,
        )
        self.items[sku] = obj
        self.new[Product].append(obj)

    def read_warehouses(self, row):
        name = field(row, "name", 60)
        unique(self.warehouses, name.casefold())
        obj = Warehouse(company=self.company, name=name)
        self.warehouses[name.casefold()] = obj
        self.new[Warehouse].append(obj)

    def voucher(self, kind, lines, memo, *, party=None, due=None, move=None, **extra):
        total = sum(v for v in lines.values() if v > 0)
        require(0 < total <= LIMIT and sum(lines.values()) == 0, "Invalid opening voucher total.")
        self.numbers[kind] += 1
        c = self.company
        info = dict(issuer=[c.name, c.pan, c.address], opening=True, **extra)
        if party:
            info["party"] = [party.name, party.pan, party.address]
        doc = Document(
            company=c,
            kind=kind,
            number=f"{PREFIX[kind]}-{self.numbers[kind]:05d}",
            day=self.day,
            due=due,
            party=party,
            memo=memo,
            total=total,
            author=self.user,
            data=info,
        )
        self.vouchers.append(Voucher(doc, lines, move))
        self.details.update(lines)

    def read_bills(self, row, advance=False):
        party = self.contacts.get(row["party"].casefold())
        require(
            party and party.name == row["party"],
            "Use the exact name of an imported or existing contact.",
        )
        ref = field(row, "reference", 60)
        key = (party.name, ref.casefold())
        unique(self.refs, key)
        self.refs.add(key)
        value = number(row, "amount")
        customer = party.kind == "customer"
        if advance:
            code, kind, due = ("2400" if customer else "1400"), "advance", None
            value *= -1 if customer else 1
        else:
            code, kind = ("1100", "sale") if customer else ("2000", "purchase")
            due = dated(row, "due")
            value *= 1 if customer else -1
        self.voucher(
            kind,
            {code: value, "3300": -value},
            "Opening " + kind,
            party=party,
            reference=ref,
            due=due,
        )

    def read_advances(self, row):
        self.read_bills(row, advance=True)

    def read_stock(self, row):
        sku = row["sku"].upper()
        item = self.items.get(sku)
        require(item and item.stock, f"Unknown or untracked SKU • {sku}.")
        warehouse = row["warehouse"]
        location = self.warehouses.get(warehouse.casefold())
        require(location and warehouse == location.name, "Use the exact warehouse name.")
        code = field(row, "lot", 60, False).upper()
        key = (sku, warehouse, code)
        unique(self.locations, key)
        self.locations.add(key)
        qty = number(row, "qty", 1000)
        value = number(row, "value")
        require(qty > 0 and value > 0, "Enter a positive quantity and total carrying value.")
        lot = None
        made = dated(row, "manufactured") if row.get("manufactured") else None
        expiry = dated(row, "expiry") if row.get("expiry") else None
        if item.tracking == "none":
            require(
                not code and not made and not expiry,
                "Enable tracking before importing lot details.",
            )
        else:
            require(
                code and len(code) <= 60 and not any(ch in code for ch in ",:"),
                "Enter one batch or serial code per row, without commas or colons.",
            )
            require(not made or made <= self.day, "Manufacture date exceeds cutover date.")
            require(not expiry or expiry >= self.day, "Cannot receive expired opening stock.")
            identity = (sku, code)
            if item.tracking == "serial":
                require(qty == 1000, "Enter one unit per serial number.")
                unique(self.serials, identity)
                self.serials.add(identity)
            lot = self.lots.get(identity)
            if lot:
                require(
                    (lot.manufactured, lot.expiry) == (made, expiry), "Existing batch dates differ."
                )
            else:
                lot = Lot(
                    company=self.company, product=item, code=code, manufactured=made, expiry=expiry
                )
                self.new[Lot].append(lot)
                self.lots[identity] = lot
        move = Movement(warehouse=warehouse, product=item, quantity=qty, value=value, lot=lot)
        self.voucher(
            "count",
            {"1200": value, "3300": -value},
            "Opening stock · " + sku,
            warehouse=warehouse,
            move=move,
        )

    def read_assets(self, row):
        ref = field(row, "reference", 60)
        key = (None, ref.casefold())
        unique(self.refs, key)
        self.refs.add(key)
        acquired = dated(row, "acquired")
        require(acquired <= self.day, "Acquisition must be on or before cutover.")
        cost = number(row, "cost")
        prior = number(row, "accumulated")
        residual = number(row, "residual")
        life = number(row, "months", 1)
        basis = cost - prior - residual
        require(
            cost and ((1 <= life <= 1200 and basis >= life) or life == basis == 0),
            "Check cost, accumulated depreciation, residual value and remaining months.",
        )
        self.voucher(
            "asset",
            {"1500": cost, "1510": -prior, "3300": prior - cost},
            field(row, "name", 120),
            acquired=str(acquired),
            reference=ref,
            accumulated=prior,
            life=life,
            residual=residual,
        )

    def read_balances(self, row):
        source = field(row, "code", 120)
        unique(self.source_codes, source)
        self.source_codes.add(source)
        code = self.mapping.get(source, source)
        account = self.accounts.get(code)
        require(
            account and account.kind in ("Asset", "Liability", "Equity") and code != "3300",
            f"Map {source} to a balance sheet code other than 3300 using Match ledgers.",
        )
        dr, cr = (number(row, k, blank=True) for k in ("debit", "credit"))
        require(bool(dr) != bool(cr), "Enter exactly one nonzero debit or credit.")
        if code in TAX_CODES or code == "2300":
            require(bool(dr) == (account.kind == "Asset"), f"Check the normal balance for {code}.")
        prior = self.expected.get(code, 0)
        require(prior * (dr - cr) >= 0, "Keep opposite balances on separate ledger codes.")
        require(abs(prior + dr - cr) <= LIMIT, "Combined balance exceeds the account limit.")
        self.expected[code] = prior + dr - cr

    def finish(self):
        require(self.expected, "Add the full opening trial balance including control totals.")
        diff = sum(self.expected.values())
        require(not diff, f"Trial balance difference (debit − credit) • NPR {diff / 100:,.2f}.")
        for code in sorted(DETAIL_CODES):
            target, actual = self.expected.get(code, 0), self.details[code]
            require(
                target == actual,
                f"{code} • Trial balance NPR {target / 100:,.2f}, details NPR {actual / 100:,.2f} (debit positive).",
            )
        lines = {k: v for k, v in self.expected.items() if k not in DETAIL_CODES}
        if self.details["3300"]:
            lines["3300"] = -self.details["3300"]
        if lines:
            self.voucher(
                "journal",
                lines,
                "Opening balances · " + str(self.day),
                opening_tax={k: v for k, v in lines.items() if k in TAX_CODES},
            )
        require(self.details == Counter(self.expected), "Opening accounts do not reconcile.")

    def save(self):
        for model, objects in self.new.items():
            model.objects.bulk_create(objects, batch_size=500)
        if not self.vouchers:
            return
        docs = [v.doc for v in self.vouchers]
        for doc in docs:
            doc.data["migration"] = self.digest
        Document.objects.bulk_create(docs, batch_size=250)
        entries, moves = [], []
        for voucher in self.vouchers:
            if voucher.move:
                voucher.move.document = voucher.doc
                moves.append(voucher.move)
            for code, value in voucher.lines.items():
                if value:
                    entries.append(
                        Entry(document=voucher.doc, account=self.accounts[code], amount=value)
                    )
        Entry.objects.bulk_create(entries, batch_size=500)
        Movement.objects.bulk_create(moves, batch_size=500)
        saved = (
            Entry.objects.filter(document__company=self.company)
            .values("account__code")
            .annotate(net=Sum("amount"))
        )
        require(
            {e["account__code"]: e["net"] for e in saved if e["net"]} == self.expected,
            "Saved ledger differs from preview. Import cancelled.",
        )


def preview(membership, data):
    require(not membership.access.get("requests_only"), "Import unavailable.")
    require(not settings.DEMO and membership.role in ("Owner", "Accountant"), "Import unavailable.")
    plan = Plan(membership.company, membership.user, data)
    approve = data.get("action") == "import_approve"
    if approve:
        require(
            membership.role == "Accountant" and data.get("reviewed") == plan.digest,
            "Review the matching import before approval.",
        )
    return dict(
        **plan.summary,
        samples=plan.samples,
        digest=plan.digest,
        ticket=signing.dumps([membership.pk, plan.digest], salt=SALT)
        if approve or membership.role == "Owner"
        else None,
        review=bool(plan.vouchers and membership.company.review_journals),
    )


def signer(ticket, digest):
    try:
        pk, reviewed = signing.loads(ticket or "", salt=SALT, max_age=1800)
    except signing.BadSignature:
        raise ValueError("Preview the same files again. Review codes expire in 30 minutes.")
    require(reviewed == digest, "Files or company changed. Preview again.")
    return pk


def commit(company, user, data):
    require(not settings.DEMO, "Import unavailable.")
    plan = Plan(company, user, data)
    owner = signer(data.get("ticket"), plan.digest)
    require(
        company.membership_set.filter(pk=owner, user=user, role="Owner").exists(),
        "Preview as the company owner.",
    )
    reviewer = None
    if plan.vouchers and company.review_journals:
        pk = signer(data.get("approval"), plan.digest)
        reviewer = (
            company.membership_set.filter(pk=pk, role="Accountant", user__is_active=True)
            .exclude(user=user)
            .first()
        )
        require(
            reviewer and not reviewer.access.get("requests_only"),
            "Ask a separate accountant to review these files.",
        )
    plan.save()
    receipt = dict(
        source=plan.source,
        day=str(plan.day),
        counts=dict(plan.counts),
        vouchers=len(plan.vouchers),
        total=plan.summary["total"],
        digest=plan.digest,
        reviewer=reviewer.user.username if reviewer else None,
    )
    message = f"Imported {sum(plan.counts.values())} rows from {plan.source} · {plan.day} · {plan.digest[:12]}"
    if reviewer:
        message += f" · Reviewed by {reviewer.user.username}"
    return message, {"migration": receipt, "opening_accounts": plan.summary["balances"]}


def comparison(company, digest):
    """Compare immutable import entries with reviewed source totals, showing any drift separately."""
    event = company.event_set.get(result__migration__digest=digest)
    docs = company.document_set.filter(data__migration=digest)
    expected = {k: v for k, _, v in event.result.get("opening_accounts", [])}

    def totals(q):
        return {k: v for k, v in q.values_list("account__code").annotate(total=Sum("amount")) if v}

    posted = totals(Entry.objects.filter(document__in=docs))
    current = totals(Entry.objects.filter(document__company=company))
    rows = [
        [k, expected.get(k, 0), posted.get(k, 0), current.get(k, 0)]
        for k in sorted(expected.keys() | posted.keys() | current.keys())
    ]
    reversed_count = docs.filter(reversal__isnull=False).count()
    valid = (
        bool(expected)
        and posted == expected
        and docs.count() == event.result["migration"]["vouchers"]
    )
    eligible = (
        valid
        and not reversed_count
        and not company.lock
        and not company.event_set.filter(pk__gt=event.pk).exists()
        and posted == current
    )
    return dict(
        rows=rows,
        available=bool(expected),
        matches=valid,
        eligible=eligible,
        reversed=reversed_count,
    )


def rollback(company, user, data):
    """Only an untouched financial opening may be unwound as a unit. Keep every source document."""
    digest = field(data, "digest", 64)
    require(
        not settings.DEMO and comparison(company, digest)["eligible"],
        "Only the latest untouched opening can be reversed. Check locks, later activity and the original receipt.",
    )
    reason = field(data, "memo", 200)
    docs = company.document_set.filter(data__migration=digest).order_by("-id")
    require(
        not Entry.objects.filter(document__in=docs, cleared__isnull=False).exists()
        and not docs.filter(settlements__isnull=False).exists(),
        "Resolve dependent payments and clearance first.",
    )
    base = company.document_set.filter(kind="reversal").count()
    originals = list(docs)
    undo = [
        Document(
            company=company,
            author=user,
            number=f"{PREFIX['reversal']}-{base + n:05d}",
            kind="reversal",
            day=d.day,
            reversal_of=d,
            party_id=d.party_id,
            memo=reason,
            total=d.total,
            tax=d.tax,
            data=dict(issuer=d.data["issuer"], original=d.number, opening_undo=digest),
        )
        for n, d in enumerate(originals, 1)
    ]
    Document.objects.bulk_create(undo, batch_size=250)
    targets = {d.reversal_of_id: d.pk for d in undo}
    entries = Entry.objects.filter(document__in=docs).values_list(
        "document_id", "account_id", "amount"
    )
    Entry.objects.bulk_create(
        [
            Entry(document_id=targets[doc], account_id=account, amount=-amount)
            for doc, account, amount in entries
        ],
        batch_size=500,
    )
    moves = Movement.objects.filter(document__in=docs)
    Movement.objects.bulk_create(
        [
            Movement(
                document_id=targets[m.document_id],
                warehouse=m.warehouse,
                product_id=m.product_id,
                lot_id=m.lot_id,
                quantity=-m.quantity,
                value=-m.value,
            )
            for m in moves
        ],
        batch_size=500,
    )
    require(
        not Entry.objects.filter(document__company=company)
        .values("account_id")
        .annotate(net=Sum("amount"))
        .exclude(net=0)
        .exists(),
        "Opening reversal does not balance.",
    )
    require(
        not Movement.objects.filter(document__company=company)
        .values("product_id", "warehouse", "lot_id")
        .annotate(q=Sum("quantity"), v=Sum("value"))
        .exclude(q=0, v=0)
        .exists(),
        "Opening stock reversal does not balance.",
    )
    return f"Reversed opening {digest[:12]} · {reason}", dict(
        opening_undone=digest, count=len(undo)
    )
