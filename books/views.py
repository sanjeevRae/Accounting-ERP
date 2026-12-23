import json
from datetime import timedelta

import nepali_datetime as bs
from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.shortcuts import render
from django.utils.timezone import localdate, localtime
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .engine import create_company, execute, field, require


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


def state(request):
    if not request.user.is_authenticated:
        return {"guest": True}
    user = request.user
    memberships = list(user.membership_set.select_related("company").order_by("id"))
    result = dict(
        username=user.username,
        demo=settings.DEMO,
        companies=[dict(id=m.company_id, name=m.company.name) for m in memberships],
        **dates(),
    )
    if not memberships:
        return result
    m = next((m for m in memberships if m.company_id == request.session.get("cid")), memberships[0])
    c = m.company
    result.update(
        company=dict(id=c.id, name=c.name, pan=c.pan, address=c.address, vat=c.vat, lock=c.lock),
        role=m.role,
    )
    if m.role == "Owner":
        result["members"] = list(c.membership_set.values("user__username", "role"))
    result["budgets"] = list(c.budget_set.values())
    for key, manager in [
        ("staff", c.employee_set),
        ("parties", c.party_set),
        ("items", c.product_set),
        ("accounts", c.account_set),
    ]:
        result[key] = list(manager.order_by("name").values())
    result["events"] = [
        dict(
            time=localtime(e.created).strftime("%Y-%m-%d %H:%M"),
            user=e.user.username,
            message=e.message,
        )
        for e in c.event_set.select_related("user").order_by("-id")
    ]
    docs = []
    for d in (
        c.document_set.select_related("author")
        .prefetch_related("entries", "moves", "allocations")
        .order_by("-day", "-id")
    ):
        docs.append(
            dict(
                id=d.id,
                number=d.number,
                kind=d.kind,
                day=d.day,
                due=d.due,
                party=d.party_id,
                bs=str(bs.date.from_datetime_date(d.day)),
                memo=d.memo,
                total=d.total,
                tax=d.tax,
                data=d.data,
                author=d.author.username,
                original=d.reversal_of_id,
                source=d.source_id,
                entries=[
                    dict(id=e.id, account=e.account_id, amount=e.amount, cleared=e.cleared)
                    for e in d.entries.all()
                ],
                moves=[
                    dict(product=v.product_id, qty=v.quantity, value=v.value) for v in d.moves.all()
                ],
                allocations=[
                    dict(invoice=a.invoice_id, amount=a.amount) for a in d.allocations.all()
                ],
            )
        )
    result["docs"] = docs
    return result


@require_POST
@never_cache
def api(request):
    try:
        data = json.loads(request.body)
        require(isinstance(data, dict), "Invalid request.")
        action = data.get("action")
        if action == "state":
            return JsonResponse(state(request))
        if action == "logout":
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
                    not settings.PRODUCTION or not User.objects.exists(),
                    "Contact the administrator to create an account.",
                )
                user = User(username=name)
                user.full_clean(exclude=["password"])
                validate_password(password, user)
                with transaction.atomic():
                    require(
                        not settings.PRODUCTION or not User.objects.exists(), "Registration closed."
                    )
                    user.set_password(password)
                    user.save()
                    create_company(user, data)
            else:
                user = authenticate(request, username=name, password=password)
                require(user is not None, "Invalid username or password.")
            login(request, user)
        else:
            require(request.user.is_authenticated, "Session expired. Reload to sign in.")
            if action == "company":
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
