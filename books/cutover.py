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
from .models import Account, Document, Entry, Movement, Party, Product, Warehouse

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
        self.new = {model: [] for model in (Account, Party, Product, Warehouse)}
        self.refs = set()
        self.locations = set()
        self.vouchers = []
        self.counts = Counter()
        self.numbers = Counter()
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
            require(
                not c.lock and not c.document_set.exists(),
                "Opening balances need a company with no vouchers or period locks. Use a new company.",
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
                [c.pk, c.name, c.pan, c.review_journals, self.summary, data["files"]],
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
        if kind in ("debtor", "sundry debtors"):
            kind = "customer"
        if kind in ("creditor", "sundry creditors", "vendor"):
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
        key = (sku, warehouse)
        unique(self.locations, key)
        self.locations.add(key)
        qty = number(row, "qty", 1000)
        value = number(row, "value")
        require(qty > 0 and value > 0, "Enter a positive quantity and total carrying value.")
        require(
            item.tracking == "none",
            "Tracked opening quantities need lot details. Use an untracked opening SKU.",
        )
        move = Movement(warehouse=warehouse, product=item, quantity=qty, value=value)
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
            company.membership_set.filter(pk=pk, role="Accountant").exclude(user=user).first()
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
    return message, {"migration": receipt}
