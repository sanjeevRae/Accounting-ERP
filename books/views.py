import json
from datetime import timedelta
from io import BytesIO

import nepali_datetime as bs
from django.conf import settings
from django.contrib.auth import login, logout
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import render
from django.utils.timezone import localdate, localtime
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .checkpoint import available, checkpoint, scope
from .engine import create_company, execute, field, require
from .models import Evidence, book_memberships
from .security import authorized, enrollment, sign_in


@never_cache
def logo(request, pk):
    from .models import BillLayout

    if not authorized(request):
        raise Http404
    layout = BillLayout.objects.filter(
        pk=pk,
        company_id__in=(
            book_memberships(request.user) | request.user.membership_set.filter(role="Cashier")
        ).values("company_id"),
    ).first()
    if not layout or not layout.logo:
        raise Http404
    return FileResponse(BytesIO(layout.logo), content_type="image/png")


@never_cache
def evidence(request, pk):
    if not authorized(request):
        raise Http404
    file = (
        Evidence.objects.filter(
            pk=pk, company_id__in=book_memberships(request.user).values("company_id")
        )
        .select_related("document")
        .first()
    )
    if not file or (
        (
            file.document.kind in ("payroll", "staff_advance")
            or (
                file.document.reversal_of_id
                and file.document.reversal_of.kind in ("payroll", "staff_advance")
            )
        )
        and not request.user.membership_set.filter(company=file.company, role="Owner").exists()
    ):
        raise Http404
    return FileResponse(
        BytesIO(file.content),
        as_attachment=True,
        filename=file.name,
        content_type="application/octet-stream",
    )


@never_cache
def health(request):
    with connection.cursor() as cur:
        cur.execute("SELECT 1 FROM books_company LIMIT 1")
    return JsonResponse({"ready": True})


@never_cache
def home(request):
    if settings.DEMO and not request.user.is_authenticated:
        demo = User.objects.filter(username="demo", is_active=True).first()
        if demo:
            login(request, demo)
    return render(request, "index.html", {"demo": settings.DEMO})


def dates():
    today = localdate()
    nepali = bs.date.from_datetime_date(today)
    y = nepali.year - int(nepali.month < 4)
    fy = bs.date(y, 4, 1).to_datetime_date()
    return dict(
        today=today,
        bs=str(nepali),
        fy=fy,
        fyLabel=f"{y}/{(y + 1) % 100:02}",
        end=bs.date(y + 1, 4, 1).to_datetime_date() - timedelta(days=1),
    )


def state(request, data):
    if not authorized(request):
        if settings.REQUIRE_MFA and authorized(request, enrolling=True):
            return {"enroll": True}
        return {"guest": True, "registration": not settings.PRODUCTION}
    user = request.user
    memberships = list(user.membership_set.select_related("company").order_by("id"))
    result = dict(
        username=user.username,
        mfa=bool(request.session.get("verified")),
        demo=settings.DEMO,
        companies=[dict(id=m.company_id, name=m.company.name) for m in memberships],
        **dates(),
    )
    from .security import devices

    result.update(devices(request))
    if not memberships:
        from .enterprise import portal_state

        result["portals"] = portal_state(user)
        return result
    recent = max(memberships, key=lambda x: x.visited.timestamp() if x.visited else 0)
    m = next((m for m in memberships if m.company_id == request.session.get("cid")), recent)
    from .ledger_view import AUTO_AFTER, desk

    view = data.get("view")
    limited = m.access.get("requests_only")
    if (limited and m.access.get("ledger_projects") and view != "requests") or (
        not limited
        and m.role != "Cashier"
        and (
            view == "ledger"
            or (
                view == "auto"
                and not data.get("scope")
                and not m.draft_set.exists()
                and m.company.document_set.all()[AUTO_AFTER : AUTO_AFTER + 1].exists()
            )
        )
    ):
        result.update(ledgerDesk=desk(m))
        return result
    if limited:
        c = m.company
        department = m.access.get("department", "")
        items = c.product_set.order_by("sku").values("id", "name", "sku", "unit")
        requests = c.approval_set.filter(kind="Requisition", author=user).order_by("-pk")
        result.update(
            requestDesk=dict(
                cid=c.pk,
                name=c.name,
                department=department,
                ledger=bool(m.access.get("ledger_projects")),
                items=list(items),
                requests=list(requests.values("id", "status", "decision", "details")[:100]),
            )
        )
        return result
    result["scope"] = scope(m)
    if m.role == "Cashier":
        result.update(available(m))
        result.update(counter_state(m))
        return result
    delta = data.get("scope") == result["scope"]
    after = int(data.get("after", 0)) if delta else 0
    require(0 <= after < 2**53, "Invalid cursor.")
    if not delta:
        result.update(available(m))
    c = m.company
    owner = m.role == "Owner"
    from .finance import finance_state

    result.update(finance_state(c, m.role))
    result["journalTemplates"] = (
        list(
            c.journaltemplate_set.filter(active=True)
            .order_by("name")
            .values("id", "name", "source_id", "author__username")
        )
        if m.role in ("Owner", "Accountant")
        else []
    )
    approvals = c.approval_set.order_by("-pk")
    if not owner:
        approvals = approvals.exclude(kind="Leave")
    result.update(
        preferences=c.preferences
        if owner
        else {
            k: v
            for k, v in c.preferences.items()
            if k not in ("budgets", "funds", "fund_policies", "automatic_interest", "reminders")
        },
        access=m.access,
        approvals=list(
            approvals.values(
                "id",
                "kind",
                "details",
                "status",
                "decision",
                "author__username",
                "reviewer__username",
            )
        ),
        jobs=list(c.job_set.filter(start__reversal__isnull=True).values()),
        holds=list(c.reservation_set.filter(status="Active", until__gte=localdate()).values()),
        series=list(c.series_set.values()),
        policies=list(c.taxpolicy_set.order_by("-effective").values()),
    )
    result["vatRates"] = list(c.vatrate_set.order_by("-effective").values("effective", "rate"))
    result.update(
        recipes=list(c.recipe_set.order_by("-id").values()),
        prices=list(c.pricerule_set.values()),
        cheques=list(c.cheque_set.order_by("due", "id").values()),
        lots=list(c.lot_set.values()),
        warehousesById=dict(c.warehouse_set.values_list("id", "name")),
        warehouses=list(c.warehouse_set.order_by("id").values_list("name", flat=True)),
        projects=list(c.project_set.values()),
        leads=list(c.lead_set.order_by("follow_up").values()),
        orders=list(
            c.order_set.order_by("-id").values(
                "id",
                "day",
                "party_id",
                "author__username",
                "reviewer__username",
                "status",
                "details",
                "voucher_id",
            )
        ),
        statements=list(c.statement_set.order_by("-day").values()),
        bankGroups=list(
            c.account_set.filter(entry__match_group__isnull=False).values_list(
                "entry__match_group", "entry__id", "entry__document_id"
            )
        ),
        shifts=list(
            c.shift_set.order_by("-id").values(
                "id",
                "cashier__username",
                "opening",
                "expected",
                "counted",
                "denominations",
                "ended",
                "started",
            )
        ),
        files=list(
            c.evidence_set.exclude(
                document__kind__in=["payroll", "staff_advance"] if not owner else []
            )
            .exclude(
                document__reversal_of__kind__in=["payroll", "staff_advance"] if not owner else []
            )
            .values("id", "name", "document_id")
        ),
        require_po=c.require_po,
    )
    result.update(
        company=dict(id=c.id, name=c.name, pan=c.pan, address=c.address, vat=c.vat, lock=c.lock),
        role=m.role,
    )
    if m.role == "Owner":
        result["mailEnabled"] = settings.MAIL_ENABLED
        if settings.MAIL_ENABLED:
            from .models import MailJob

            result["mailJobs"] = list(
                MailJob.objects.filter(party__company=c)
                .order_by("-id")
                .values("id", "state", "kind", "party_id", "invoice__number", "created")[:50]
            )
        result["layout"] = c.billlayout_set.values("id", "heading", "footer", "paper").last()
        result["attendance"] = [
            dict(r, bs_period=str(bs.date.from_datetime_date(r["day"]))[:7])
            for r in c.attendance_set.order_by("-day", "employee_id").values()
        ]
        result["members"] = list(c.membership_set.values("user__username", "role", "access"))
        result["links"] = list(
            c.portal_set.values("user__username", "employee_id", "party_id", "allowance", "monthly")
        )
        result["batches"] = [
            dict(
                id=e.pk,
                created=e.created,
                count=len(e.result["imported"]),
                digest=e.result["history"][:12],
            )
            for e in c.event_set.filter(result__has_key="imported")
            .exclude(
                pk__in=[
                    r["undone"]
                    for r in c.event_set.filter(result__has_key="undone").values_list(
                        "result", flat=True
                    )
                ]
            )
            .order_by("-id")[:20]
        ]
        result["imports"] = list(
            c.event_set.filter(result__has_key="migration")
            .order_by("-pk")
            .values_list("result__migration", flat=True)[:20]
        )
    result["budgets"] = list(c.budget_set.values())
    for key, manager in [
        ("staff", c.employee_set if owner else c.employee_set.none()),
        ("parties", c.party_set),
        ("items", c.product_set),
        ("accounts", c.account_set),
    ]:
        result[key] = list(manager.order_by("name").values())
    if owner:
        from .masters import can_rename

        for account in result["accounts"]:
            account["canRename"] = can_rename(account["code"])
    result["closings"] = [
        x["closed"]
        for x in c.event_set.filter(result__has_key="closed")
        .order_by("-id")
        .values_list("result", flat=True)
    ]
    result.update(audit_page(m))
    result.update(document_page(m, after))
    if after:
        from .models import Entry

        result["cleared"] = dict(
            Entry.objects.filter(
                document__company=c, document_id__lte=after, cleared__isnull=False
            ).values_list("id", "cleared")
        )
    return result


def audit_page(m, before=None):
    events = m.company.event_set.order_by("-id")
    if before:
        events = events.filter(id__lt=before)
    items = list(events.values("id", "created", "user__username", "message")[:101])
    return {
        "events": [
            dict(
                id=e["id"],
                time=localtime(e["created"]).strftime("%Y-%m-%d %H:%M"),
                user=e["user__username"],
                message=e["message"]
                if m.role == "Owner"
                or not e["message"].startswith(
                    (
                        "Revised pay",
                        "Added employee",
                        "Posted SAL-",
                        "Posted EMP-",
                        "Recorded attendance",
                    )
                )
                else "Payroll activity",
            )
            for e in items[:100]
        ],
        "moreEvents": len(items) > 100,
    }


def document_page(m, after):
    from functools import lru_cache

    from .models import Allocation, Entry, Movement

    @lru_cache(maxsize=256)
    def local_day(day):
        return str(bs.date.from_datetime_date(day))

    records = list(
        m.company.document_set.filter(pk__gt=after)
        .order_by("pk")
        .values(
            "id",
            "number",
            "kind",
            "day",
            "due",
            "party_id",
            "memo",
            "total",
            "tax",
            "data",
            "author__username",
            "reversal_of_id",
            "source_id",
        )[:251]
    )
    index = {}
    for d in records[:250]:
        d.update(
            bs=local_day(d["day"]),
            party=d.pop("party_id"),
            author=d.pop("author__username"),
            original=d.pop("reversal_of_id"),
            source=d.pop("source_id"),
            entries=[],
            moves=[],
            allocations=[],
        )
        if m.role != "Owner":
            d["data"].pop("credit_override", None)
        if m.role != "Owner" and (
            d["kind"] in ("payroll", "staff_advance")
            or d["data"].get("original", "").startswith(("SAL-", "EMP-"))
        ):
            d.update(memo="Payroll", data={"issuer": d["data"]["issuer"]})
        index[d["id"]] = d
    for pk, doc, account, value, clear in (
        Entry.objects.filter(document_id__in=index)
        .order_by("id")
        .values_list("id", "document_id", "account_id", "amount", "cleared")
    ):
        index[doc]["entries"].append(dict(id=pk, account=account, amount=value, cleared=clear))
    for doc, p, q, v, w, lot in Movement.objects.filter(document_id__in=index).values_list(
        "document_id", "product_id", "quantity", "value", "warehouse", "lot_id"
    ):
        index[doc]["moves"].append(
            dict(product=p, qty=q, value=v, warehouse=w, **({"lot": lot} if lot else {}))
        )
    for doc, bill, value in Allocation.objects.filter(payment_id__in=index).values_list(
        "payment_id", "invoice_id", "amount"
    ):
        index[doc]["allocations"].append(dict(invoice=bill, amount=value))
    return dict(docs=list(index.values()), more=len(records) > 250)


@require_POST
@never_cache
def api(request):
    try:
        data = json.loads(request.body)
        require(isinstance(data, dict), "Invalid request.")
        action = data.get("action")
        if action == "state":
            return JsonResponse(state(request, data))
        if action == "logout":
            if request.user.is_authenticated:
                request.user.device_set.filter(identifier=request.session.get("device")).update(
                    revoked=True
                )
            logout(request)
        elif action in ("login", "register"):
            require(not settings.DEMO, "Use a private installation to sign in.")
            name = field(data, "username", 100)
            password = data.get("password")
            require(
                isinstance(password, str) and 0 < len(password) <= 256, "Enter a valid password."
            )
            if action == "register":
                require(
                    not settings.PRODUCTION,
                    "Contact the administrator to create an account.",
                )
                user = User(username=name)
                user.full_clean(exclude=["password"])
                validate_password(password, user)
                with transaction.atomic():
                    require(not settings.PRODUCTION, "Registration closed.")
                    user.set_password(password)
                    user.save()
                    create_company(user, data)
            else:
                user = sign_in(request, name, password, data.get("token"))
            verified = request.session.pop("verified", None)
            login(request, user)
            request.session["verified"] = verified

        else:
            require(
                authorized(request, enrolling=action in ("begin_mfa", "confirm_mfa")),
                "Session expired. Reload to sign in.",
            )
            if action in ("insights", "material_plan"):
                from .insights import insights
                from .inventory import material_plan

                m = (
                    book_memberships(request.user)
                    .select_related("company")
                    .get(company_id=data["cid"])
                )
                require(data.get("scope") == scope(m), "Access changed. Reload the workspace.")
                return JsonResponse(
                    material_plan(m, data) if action == "material_plan" else insights(m, data)
                )
            if action == "compare_close":
                from .validation import compare

                m = (
                    book_memberships(request.user)
                    .select_related("company")
                    .get(company_id=data["cid"], role="Owner")
                )
                return JsonResponse(compare(m.company, data))
            if action == "ledger_page":
                from .ledger_view import ledger

                membership = request.user.membership_set.select_related("company").get(
                    company_id=data["cid"]
                )
                return JsonResponse(ledger(membership, data))
            if action == "leave":
                from .enterprise import leave

                return JsonResponse(leave(request.user, data))
            if action == "revoke":
                from .models import Device

                require(
                    Device.objects.filter(pk=data["id"], user=request.user)
                    .exclude(identifier=request.session.get("device"))
                    .update(revoked=True),
                    "Select another login.",
                )
                return JsonResponse({})
            if action == "fiscal_worksheet":
                from .worksheets import worksheet

                m = request.user.membership_set.get(company_id=data["cid"], role="Owner")
                return JsonResponse(worksheet(m.company, data))
            if action == "valuation_preview":
                from .valuation import calculate

                m = request.user.membership_set.get(company_id=data["cid"], role="Owner")
                return JsonResponse(calculate(m.company, data))
            if action == "branch_banks":
                from .branches import banks

                return JsonResponse({"banks": banks(request.user, data["cid"])})
            if action == "branch_history":
                from .enterprise import worksheets

                return JsonResponse(worksheets(request.user, data))
            if action == "combined":
                from .enterprise import combined

                return JsonResponse(combined(request.user, data))
            if action in (
                "import_save",
                "import_queue",
                "import_status",
                "import_lines",
                "import_start",
                "import_step",
                "import_pause",
                "import_discard",
                "import_sign",
                "import_restore",
                "import_retry",
            ):
                from .import_jobs import handle

                return JsonResponse(handle(request.user, data))
            if action == "opening_report":
                from .cutover import comparison

                m = book_memberships(request.user).get(company_id=data["cid"], role="Owner")
                return JsonResponse(comparison(m.company, field(data, "digest", 64)))
            if action in ("history_preview", "history_approve"):
                from .history import preview

                return JsonResponse(preview(request.user, data))
            if action == "calendar":
                try:
                    if data.get("bs"):
                        y, m, d = map(int, field(data, "bs", 10).split("-"))
                        when = bs.date(y, m, d).to_datetime_date()
                    else:
                        from .engine import read_day

                        when = read_day(data.get("ad"))
                    return JsonResponse(
                        {"ad": str(when), "bs": str(bs.date.from_datetime_date(when))}
                    )
                except (ValueError, OverflowError, IndexError, AssertionError):
                    raise ValueError("Check the calendar date.")
            if action == "change_password":
                from django.contrib.auth import update_session_auth_hash

                from .models import AccessAttempt
                from .security import check_limit

                require(not settings.DEMO, "Use a private account.")
                ip = check_limit(request, request.user.username)
                if not request.user.check_password(data.get("password", "")):
                    AccessAttempt.objects.create(
                        ip=ip, username=request.user.username, success=False
                    )
                    raise ValueError("Invalid current password.")
                new = data.get("new_password")
                require(
                    isinstance(new, str)
                    and 0 < len(new) <= 256
                    and new == data.get("repeat_password")
                    and new != data.get("password"),
                    "Enter and repeat a different password.",
                )
                validate_password(new, request.user)
                request.user.set_password(new)
                request.user.save(update_fields=["password"])
                update_session_auth_hash(request, request.user)
                return JsonResponse({})
            if action == "loan_schedule":
                from .loans import schedule

                m = (
                    book_memberships(request.user)
                    .select_related("company")
                    .get(company_id=data["cid"])
                )
                require(not m.access.get("requests_only"), "Book access restricted.")
                require(data.get("loan") or m.role in ("Owner", "Accountant"), "Read-only account.")
                return JsonResponse(schedule(m.company, data))
            if action in (
                "import_schema",
                "import_columns",
                "import_preview",
                "import_approve",
                "import_ledgers",
            ):
                from .cutover import preview
                from .import_files import SCHEMAS, inspect_file, records

                m = request.user.membership_set.select_related("company").get(
                    company_id=data["cid"], role__in=["Owner", "Accountant"]
                )
                require(not settings.DEMO, "Use a private company for imports.")
                require(not m.access.get("requests_only"), "Book access restricted.")
                if action == "import_schema":
                    return JsonResponse(SCHEMAS)
                if action == "import_ledgers":
                    from .profiles import ledger_matches

                    match = ledger_matches(m.company, opening=True)
                    ledgers = [
                        field(r, "code", 120)
                        for _, _, r in records({"balances": data["files"]["balances"]})
                    ]
                    return JsonResponse(
                        dict(ledgers=ledgers, suggestions={k: match(k) for k in ledgers})
                    )
                if action == "import_columns":
                    if data.get("format"):
                        from .conversion import convert

                        converted = convert(data)
                        return JsonResponse({**converted, **inspect_file({**data, **converted})})
                    return JsonResponse(inspect_file(data))
                return JsonResponse(preview(m, data))
            if action == "closing_preview":
                from .finance import closing_preview

                m = request.user.membership_set.select_related("company").get(
                    company_id=data["cid"], role="Owner"
                )
                return JsonResponse(closing_preview(m.company))
            if action == "portfolio":
                from .reports import portfolio

                return JsonResponse(portfolio(request.user, data))
            if action in (
                "history",
                "audit",
                "account_book",
                "review_desk",
                "period_summary",
                "confirmation_preview",
                "period_history",
            ):
                membership = (
                    book_memberships(request.user)
                    .select_related("company")
                    .get(company_id=data["cid"])
                )
                require(
                    not membership.access.get("requests_only")
                    and data.get("scope") == scope(membership),
                    "Access changed. Reload the workspace.",
                )
                if action in ("period_summary", "period_history", "confirmation_preview"):
                    from .periods import confirmation, files, summary, windows

                    if action == "confirmation_preview":
                        return JsonResponse(confirmation(membership, data))
                    if action == "period_history":
                        from .engine import fetch
                        from .models import PeriodFile

                        windows(membership, data)
                        record = fetch(PeriodFile, membership.company, data["id"])
                        return JsonResponse(record.report)
                    return JsonResponse(
                        dict(report=summary(membership, data), files=files(membership, data))
                    )
                if action == "review_desk":
                    from .review import desk

                    return JsonResponse(desk(membership, data))
                if action == "account_book":
                    from .registers import account_book

                    return JsonResponse(account_book(membership, data))
                return JsonResponse(
                    audit_page(membership, data["before"])
                    if action == "audit"
                    else document_page(membership, data["after"])
                )
            if action in ("checkpoint", "check_draft", "discard", "location"):
                return JsonResponse(checkpoint(request.user, data))
            if action in ("begin_mfa", "confirm_mfa"):
                return JsonResponse(enrollment(request, data))
            if action == "company":
                require(not request.user.portal_set.exists(), "Use a separate bookkeeping account.")
                c = create_company(request.user, data)
                request.session["cid"] = c.id
            elif action == "switch":
                request.session["cid"] = request.user.membership_set.get(
                    company_id=data["cid"]
                ).company_id
            else:
                require(data.get("cid") is not None, "Choose a company.")
                return JsonResponse(execute(request.user, data["cid"], data))
        return JsonResponse({})
    except ValidationError as exc:
        error = " ".join(exc.messages)
    except IntegrityError:
        error = "Duplicate record. Check the name, reference or code."
    except ObjectDoesNotExist:
        error = "Record unavailable or access denied."
    except (ValueError, TypeError, KeyError, OverflowError, AttributeError) as exc:
        error = str(exc) if type(exc) is ValueError else "Check the submitted fields."
    return JsonResponse({"error": error}, status=400)


@never_cache
def vouchers(request, cid):
    """Authenticated cursor feed or streamed voucher register workbook."""
    from django.http import HttpResponseNotAllowed

    if request.method != "GET":
        return HttpResponseNotAllowed(["GET"])
    if not authorized(request):
        return JsonResponse({"error": "Sign in first."}, status=401)
    m = book_memberships(request.user).filter(company_id=cid).select_related("company").first()
    if not m or m.access.get("requests_only"):
        raise Http404
    try:
        after = int(request.GET.get("after", "0"))
        require(0 <= after < 2**53, "Invalid cursor.")
    except ValueError:
        return JsonResponse({"error": "Invalid cursor."}, status=400)
    if request.GET.get("format") != "xlsx":
        return JsonResponse(document_page(m, after))
    from tempfile import SpooledTemporaryFile

    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell

    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Register")
    sheet.append(["Voucher", "AD", "BS", "Kind", "Party", "NPR", "Tax NPR", "Reversal of ID"])
    while True:
        page = document_page(m, after)
        for d in page["docs"]:
            cells = []
            for value in [
                d["number"],
                d["day"],
                d["bs"],
                d["kind"],
                (d["data"].get("party") or [""])[0],
                d["total"] / 100,
                d["tax"] / 100,
                d["original"],
            ]:
                cell = WriteOnlyCell(sheet, value=value)
                if isinstance(value, str):
                    cell.data_type = "s"
                cells.append(cell)
            sheet.append(cells)
            after = d["id"]
        if not page["more"]:
            break
    output = SpooledTemporaryFile(max_size=1024 * 1024)
    workbook.save(output)
    output.seek(0)
    return FileResponse(output, as_attachment=True, filename=f"vouchers-{cid}.xlsx")


@never_cache
def workpapers(request, cid):
    from .review import ROLES, period, workbook

    if request.method != "GET":
        from django.http import HttpResponseNotAllowed

        return HttpResponseNotAllowed(["GET"])
    if not authorized(request):
        raise Http404
    try:
        start, end = period(request.GET)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    with transaction.atomic():
        if connection.vendor == "postgresql" and not connection.savepoint_ids:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        m = (
            book_memberships(request.user)
            .select_related("company")
            .filter(company_id=cid, role__in=ROLES)
            .first()
        )
        if not m:
            raise Http404
        file = workbook(m, start, end)
    return FileResponse(file, as_attachment=True, filename=f"review-{cid}-{start}-{end}.xlsx")


def counter_state(m):
    """Whitelist counter data. Never serialize company books, customer lists or inventory costs."""
    from .operations import expected_cash

    c = m.company
    shift = c.shift_set.filter(cashier=m.user, ended=None).first()
    receipts = c.document_set.filter(author=m.user, kind="pos", data__counter=True).order_by("-pk")
    if shift:
        receipts = receipts.filter(data__shift=shift.pk)
    docs = []
    for d in receipts.values(
        "id", "number", "day", "total", "tax", "memo", "kind", "data", "reversal__id"
    )[:50]:
        d.update(
            bs=str(bs.date.from_datetime_date(d["day"])),
            author=m.user.username,
            reversed=d.pop("reversal__id"),
            entries=[],
            moves=[],
            allocations=[],
        )
        docs.append(d)
    return dict(
        company=dict(id=c.id, name=c.name, vat=c.vat),
        access={},
        role=m.role,
        docs=docs,
        more=False,
        accounts=list(
            c.account_set.filter(book__in=("cash", "bank")).values("id", "code", "book", "name")
        ),
        items=list(
            c.product_set.filter(price__gt=0)
            .order_by("name")
            .values(
                "id", "name", "sku", "price", "units", "unit", "taxable", "tracking", "buy", "free"
            )
        ),
        vatRates=list(c.vatrate_set.order_by("-effective").values("effective", "rate")),
        warehouses=list(c.warehouse_set.order_by("id").values_list("name", flat=True)),
        shifts=[
            dict(
                id=shift.pk,
                cashier__username=m.user.username,
                opening=shift.opening,
                expected=expected_cash(shift),
            )
        ]
        if shift
        else [],
        parties=[],
        projects=[],
        holds=[],
        prices=[],
    )
