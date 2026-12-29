from django.contrib.auth.models import User
from django.db import models
from django.db.models import Q


class Company(models.Model):
    preferences = models.JSONField(default=dict)
    name = models.CharField(max_length=120)
    pan = models.CharField(max_length=9, blank=True)
    address = models.CharField(max_length=180, blank=True)
    lock = models.DateField(null=True)
    vat = models.PositiveIntegerField(default=1300)  # basis points
    require_po = models.BooleanField(default=False)
    review_journals = models.BooleanField(default=False)


class Membership(models.Model):
    access = models.JSONField(default=dict)
    workspace = models.JSONField(default=dict)
    visited = models.DateTimeField(null=True)
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    company = models.ForeignKey(Company, on_delete=models.PROTECT)
    role = models.CharField(max_length=20)

    class Meta:
        unique_together = ("company", "user")


def book_memberships(user):
    return user.membership_set.filter(
        Q(access__requests_only__isnull=True) | Q(access__requests_only=False),
        role__in=("Owner", "Accountant", "Viewer", "Auditor"),
    )


class Owned(models.Model):
    company = models.ForeignKey(Company, on_delete=models.PROTECT)

    class Meta:
        abstract = True


class Account(Owned):
    revision = models.PositiveIntegerField(default=1)
    book = models.CharField(max_length=4, blank=True)
    group = models.CharField(max_length=70, blank=True)
    code = models.CharField(max_length=12)
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=20)

    class Meta:
        unique_together = (("company", "code"), ("company", "name"))


class Party(Owned):
    revision = models.PositiveIntegerField(default=1)
    credit_limit = models.PositiveBigIntegerField(null=True)
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=12)
    pan = models.CharField(max_length=9, blank=True)
    contact = models.CharField(max_length=120, blank=True)
    address = models.CharField(max_length=180, blank=True)

    class Meta:
        unique_together = ("company", "name")


class Product(Owned):
    revision = models.PositiveIntegerField(default=1)
    costing = models.CharField(max_length=8, default="average")
    variant = models.CharField(max_length=80, blank=True)
    units = models.JSONField(default=dict)
    minimum = models.PositiveBigIntegerField(default=0)
    mrp = models.PositiveBigIntegerField(default=0)
    buy = models.PositiveIntegerField(default=0)
    free = models.PositiveIntegerField(default=0)
    tracking = models.CharField(max_length=8, default="none")
    zero_rated = models.BooleanField(default=False)
    sku = models.CharField(max_length=40)
    name = models.CharField(max_length=120)
    unit = models.CharField(max_length=20)
    price = models.PositiveBigIntegerField()
    taxable = models.BooleanField()
    stock = models.BooleanField()
    reorder = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = ("company", "sku")


class Document(Owned):
    number = models.CharField(max_length=30)
    kind = models.CharField(max_length=20)
    day = models.DateField()
    due = models.DateField(null=True)
    party = models.ForeignKey(Party, null=True, on_delete=models.PROTECT)
    memo = models.CharField(max_length=350, blank=True)
    total = models.PositiveBigIntegerField()
    tax = models.PositiveBigIntegerField(default=0)
    data = models.JSONField(default=dict)
    author = models.ForeignKey(User, on_delete=models.PROTECT)
    reversal_of = models.OneToOneField(
        "self", null=True, on_delete=models.PROTECT, related_name="reversal"
    )
    source = models.OneToOneField(
        "self", null=True, on_delete=models.PROTECT, related_name="conversion"
    )

    class Meta:
        unique_together = ("company", "number")
        indexes = [models.Index(fields=["company", "day"])]


class Entry(models.Model):
    match_group = models.UUIDField(null=True, db_index=True)
    document = models.ForeignKey(Document, related_name="entries", on_delete=models.PROTECT)
    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    amount = models.BigIntegerField()  # positive debit, negative credit, in paisa
    cleared = models.DateField(null=True)

    class Meta:
        indexes = [
            models.Index(fields=["account", "document", "id"], name="ledger_account_document")
        ]
        constraints = [models.CheckConstraint(condition=~Q(amount=0), name="nonzero_entry")]


class Lot(Owned):
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    code = models.CharField(max_length=60)
    manufactured = models.DateField(null=True)
    expiry = models.DateField(null=True)

    class Meta:
        unique_together = ("product", "code")


class Movement(models.Model):
    lot = models.ForeignKey(Lot, on_delete=models.PROTECT, null=True)
    warehouse = models.CharField(max_length=60, default="Main")
    document = models.ForeignKey(Document, related_name="moves", on_delete=models.PROTECT)
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity = models.BigIntegerField()  # thousandths of a unit
    value = models.BigIntegerField()

    class Meta:
        indexes = [
            models.Index(fields=["product", "warehouse", "-document", "-id"], name="stock_layers")
        ]


class Allocation(models.Model):
    payment = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="allocations")
    invoice = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="settlements")
    amount = models.PositiveBigIntegerField()

    class Meta:
        unique_together = ("payment", "invoice")


class Event(Owned):
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    created = models.DateTimeField(auto_now_add=True)
    message = models.CharField(max_length=500)
    key = models.UUIDField(null=True)
    digest = models.CharField(max_length=64, blank=True)
    result = models.JSONField(default=dict)

    class Meta:
        unique_together = ("company", "key")


class Budget(Owned):
    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    year = models.PositiveIntegerField()
    amount = models.PositiveBigIntegerField()

    class Meta:
        unique_together = ("company", "account", "year")


class Employee(Owned):
    revisions = models.JSONField(default=list)
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=120)
    department = models.CharField(max_length=80)
    salary = models.PositiveBigIntegerField()

    class Meta:
        unique_together = ("company", "code")


class AuthFactor(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    encrypted = models.BinaryField()
    counter = models.BigIntegerField()


class AccessAttempt(models.Model):
    username = models.CharField(max_length=100, db_index=True)
    ip = models.GenericIPAddressField(null=True)
    created = models.DateTimeField(auto_now_add=True, db_index=True)
    success = models.BooleanField()


class Warehouse(Owned):
    name = models.CharField(max_length=60)

    class Meta:
        unique_together = ("company", "name")


class Project(Owned):
    name = models.CharField(max_length=100)
    budget = models.PositiveBigIntegerField()

    class Meta:
        unique_together = ("company", "name")


class Lead(Owned):
    name = models.CharField(max_length=120)
    contact = models.CharField(max_length=120)
    value = models.PositiveBigIntegerField()
    follow_up = models.DateField()
    stage = models.CharField(max_length=20, default="New")
    customer = models.ForeignKey(Party, null=True, on_delete=models.PROTECT)


class Order(Owned):
    party = models.ForeignKey(Party, on_delete=models.PROTECT)
    author = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    reviewer = models.ForeignKey(User, on_delete=models.PROTECT, null=True, related_name="+")
    day = models.DateField()
    details = models.JSONField()
    status = models.CharField(max_length=20, default="Pending")
    voucher = models.OneToOneField(Document, null=True, on_delete=models.PROTECT)


class JournalRequest(Owned):
    first_approver = models.ForeignKey(User, on_delete=models.PROTECT, null=True, related_name="+")
    first_approved_at = models.DateTimeField(null=True)
    two_stage = models.BooleanField(default=False)
    author = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    reviewer = models.ForeignKey(User, on_delete=models.PROTECT, null=True, related_name="+")
    day = models.DateField()
    payload = models.JSONField()
    total = models.PositiveBigIntegerField()
    status = models.CharField(max_length=12, default="Pending")
    reason = models.CharField(max_length=250, blank=True)
    voucher = models.OneToOneField(Document, null=True, on_delete=models.PROTECT)


class Schedule(Owned):
    automatic = models.ForeignKey(User, null=True, on_delete=models.PROTECT)
    start = models.DateField()
    due = models.DateField(null=True)
    memo = models.CharField(max_length=250)
    debit = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    credit = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    total = models.PositiveBigIntegerField()
    months = models.PositiveSmallIntegerField()
    posted = models.PositiveSmallIntegerField(default=0)
    stopped = models.BooleanField(default=False)


class VatRate(Owned):
    effective = models.DateField()
    rate = models.PositiveIntegerField()

    class Meta:
        unique_together = ("company", "effective")


class Statement(Owned):
    match_group = models.UUIDField(null=True, db_index=True)
    bank = models.CharField(max_length=12, default="1010")
    reference = models.CharField(max_length=100)
    day = models.DateField()
    amount = models.BigIntegerField()
    entry = models.OneToOneField(Entry, null=True, on_delete=models.PROTECT)

    class Meta:
        unique_together = ("company", "bank", "reference")


class Shift(Owned):
    denominations = models.JSONField(default=dict)
    cashier = models.ForeignKey(User, on_delete=models.PROTECT)
    started = models.DateTimeField(auto_now_add=True)
    ended = models.DateTimeField(null=True)
    opening = models.PositiveBigIntegerField()
    counted = models.PositiveBigIntegerField(null=True)
    expected = models.BigIntegerField(null=True)


class Evidence(Owned):
    document = models.ForeignKey(Document, on_delete=models.PROTECT)
    name = models.CharField(max_length=120)
    content = models.BinaryField()
    digest = models.CharField(max_length=64)

    class Meta:
        unique_together = ("document", "digest")


class Draft(models.Model):
    membership = models.ForeignKey(Membership, on_delete=models.CASCADE)
    key = models.UUIDField()
    kind = models.CharField(max_length=24)
    revision = models.PositiveBigIntegerField()
    encrypted = models.BinaryField()
    changed = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("membership", "key")


class PriceRule(Owned):
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    tier = models.CharField(max_length=16)
    customer = models.ForeignKey(Party, null=True, on_delete=models.PROTECT)
    price = models.PositiveBigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["product", "tier"],
                condition=Q(customer__isnull=True),
                name="price_per_tier",
            ),
            models.UniqueConstraint(
                fields=["product", "customer"],
                condition=Q(customer__isnull=False),
                name="price_per_customer",
            ),
        ]


class Cheque(Owned):
    bill = models.ForeignKey(Document, on_delete=models.PROTECT)
    bank = models.ForeignKey(Account, on_delete=models.PROTECT)
    number = models.CharField(max_length=50)
    due = models.DateField()
    amount = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, default="Pending")
    settlement = models.OneToOneField(
        Document, on_delete=models.PROTECT, null=True, related_name="cheque_payment"
    )

    class Meta:
        unique_together = ("company", "bank", "number")


class SourceVoucher(Owned):
    reference = models.CharField(max_length=100)
    document = models.OneToOneField(Document, on_delete=models.PROTECT)

    class Meta:
        unique_together = ("company", "reference")


class Recipe(Owned):
    output = models.ForeignKey(Product, on_delete=models.PROTECT)
    version = models.PositiveIntegerField()
    quantity = models.PositiveBigIntegerField()
    materials = models.JSONField()

    class Meta:
        unique_together = ("output", "version")


class Attendance(Owned):
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT)
    day = models.DateField()
    status = models.CharField(max_length=15)
    overtime = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = ("employee", "day")


class BillLayout(Owned):
    heading = models.CharField(max_length=100, blank=True)
    footer = models.CharField(max_length=350, blank=True)
    paper = models.CharField(max_length=12)
    logo = models.BinaryField(blank=True)


class Reservation(Owned):
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT)
    party = models.ForeignKey(Party, on_delete=models.PROTECT)
    quantity = models.PositiveBigIntegerField()
    until = models.DateField()
    status = models.CharField(max_length=12, default="Active")
    sale = models.ForeignKey(Document, null=True, on_delete=models.PROTECT)

    class Meta:
        indexes = [
            models.Index(
                fields=["product", "warehouse", "status", "until"], name="active_reservations"
            )
        ]


class Job(Owned):
    name = models.CharField(max_length=120)
    start = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="+")
    finish = models.ForeignKey(Document, on_delete=models.PROTECT, null=True, related_name="+")
    output = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity = models.PositiveBigIntegerField()


class Approval(Owned):
    author = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=24)
    details = models.JSONField(default=dict)
    status = models.CharField(max_length=20, default="Pending")
    reviewer = models.ForeignKey(User, on_delete=models.PROTECT, null=True, related_name="+")
    decision = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)


class Portal(Owned):
    monthly = models.BooleanField(default=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    employee = models.ForeignKey(Employee, null=True, on_delete=models.PROTECT)
    party = models.ForeignKey(Party, null=True, on_delete=models.PROTECT)
    allowance = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = ("company", "user")


class Device(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    identifier = models.CharField(max_length=64, unique=True)
    agent = models.CharField(max_length=180)
    ip = models.GenericIPAddressField(null=True)
    created = models.DateTimeField(auto_now_add=True)
    seen = models.DateTimeField(auto_now_add=True)
    revoked = models.BooleanField(default=False)


class TaxPolicy(Owned):
    effective = models.DateField()
    name = models.CharField(max_length=80)
    rules = models.JSONField()

    class Meta:
        unique_together = ("company", "effective", "name")


class Series(Owned):
    name = models.CharField(max_length=60)
    prefix = models.CharField(max_length=8)
    next_number = models.PositiveIntegerField()

    class Meta:
        unique_together = (("company", "name"), ("company", "prefix"))


class MailJob(models.Model):
    """Store references only. Read balances and permissions again at dispatch."""

    key = models.CharField(max_length=120, unique=True)
    created = models.DateTimeField(auto_now_add=True)
    kind = models.CharField(max_length=16)
    state = models.CharField(max_length=16, default="queued", db_index=True)
    recipient = models.EmailField()
    party = models.ForeignKey(Party, on_delete=models.PROTECT, null=True)
    invoice = models.ForeignKey(Document, on_delete=models.PROTECT, null=True)
    attempt = models.ForeignKey(AccessAttempt, on_delete=models.CASCADE, null=True)
    author = models.ForeignKey(User, on_delete=models.PROTECT, null=True)


class ImportRun(Owned):
    """Bounded encrypted files for a cutover draft or reviewed history replay."""

    owner = models.ForeignKey(Membership, on_delete=models.CASCADE, related_name="import_runs")
    key = models.UUIDField(unique=True)
    mode = models.CharField(max_length=16)
    source = models.CharField(max_length=50)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)
    state = models.CharField(max_length=16, db_index=True)
    encrypted = models.BinaryField(default=bytes)
    digest = models.CharField(max_length=64)
    total = models.PositiveIntegerField(default=0)
    done = models.PositiveIntegerField(default=0)
    version = models.PositiveBigIntegerField(default=0)
    report = models.JSONField(default=dict)
    reviewer = models.ForeignKey(Membership, on_delete=models.SET_NULL, null=True, related_name="+")
    approved = models.DateTimeField(null=True)
    error = models.CharField(max_length=450, blank=True)


class VoucherReview(models.Model):
    document = models.OneToOneField(Document, on_delete=models.PROTECT, related_name="review")
    status = models.CharField(max_length=12)
    revision = models.PositiveIntegerField(default=0)
    last_file = models.PositiveBigIntegerField(default=0)
    reversal = models.PositiveBigIntegerField(default=0)


class ReviewNote(models.Model):
    review = models.ForeignKey(VoucherReview, on_delete=models.PROTECT, related_name="notes")
    author = models.ForeignKey(User, on_delete=models.PROTECT)
    role = models.CharField(max_length=20)
    created = models.DateTimeField(auto_now_add=True)
    decision = models.CharField(max_length=12)
    note = models.CharField(max_length=1000)
    revision = models.PositiveIntegerField()
    last_file = models.PositiveBigIntegerField()
    reversal = models.PositiveBigIntegerField()

    class Meta:
        unique_together = ("review", "revision")


class JournalTemplate(Owned):
    name = models.CharField(max_length=80)
    source = models.ForeignKey(Document, on_delete=models.PROTECT)
    author = models.ForeignKey(User, on_delete=models.PROTECT)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "name"], condition=Q(active=True), name="active_template_name"
            )
        ]


class PeriodFile(Owned):
    start = models.DateField()
    end = models.DateField()
    author = models.ForeignKey(User, on_delete=models.PROTECT)
    created = models.DateTimeField(auto_now_add=True)
    stage = models.CharField(max_length=12)
    revision = models.PositiveBigIntegerField()
    report = models.JSONField()
    note = models.CharField(max_length=500)
    prepared = models.OneToOneField(
        "self", null=True, on_delete=models.PROTECT, related_name="decision"
    )

    class Meta:
        indexes = [models.Index(fields=["company", "end", "start"])]


class BalanceCheck(Owned):
    party = models.ForeignKey(Party, on_delete=models.PROTECT)
    day = models.DateField()
    author = models.ForeignKey(User, on_delete=models.PROTECT)
    created = models.DateTimeField(auto_now_add=True)
    balance = models.BigIntegerField()
    answer = models.BigIntegerField(null=True)
    note = models.CharField(max_length=350)
    request = models.OneToOneField(
        "self", null=True, on_delete=models.PROTECT, related_name="reply"
    )

    class Meta:
        indexes = [models.Index(fields=["company", "day", "party"])]


class BranchWorksheet(Owned):
    author = models.ForeignKey(User, on_delete=models.PROTECT)
    created = models.DateTimeField(auto_now_add=True)
    title = models.CharField(max_length=100)
    start = models.DateField()
    end = models.DateField()
    branches = models.JSONField()
    eliminations = models.TextField()
    report = models.JSONField()

    class Meta:
        indexes = [models.Index(fields=["company", "author", "-id"])]


class ReportLayout(models.Model):
    membership = models.ForeignKey(Membership, on_delete=models.CASCADE)
    name = models.CharField(max_length=80)
    sections = models.JSONField()

    class Meta:
        unique_together = ("membership", "name")


class Workpaper(Owned):
    """Append-only finding, disclosure, request or dated follow-up."""

    author = models.ForeignKey(User, on_delete=models.PROTECT)
    created = models.DateTimeField(auto_now_add=True)
    root = models.ForeignKey("self", null=True, on_delete=models.PROTECT, related_name="updates")
    kind = models.CharField(max_length=16)
    start = models.DateField()
    end = models.DateField()
    due = models.DateField(null=True)
    note = models.TextField()
    document = models.ForeignKey(Document, null=True, on_delete=models.PROTECT)
    account = models.ForeignKey(Account, null=True, on_delete=models.PROTECT)
    party = models.ForeignKey(Party, null=True, on_delete=models.PROTECT)

    class Meta:
        indexes = [models.Index(fields=["company", "end", "root"])]
