import json
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from core import countries

from . import mpesa, payments, services
from .forms import DepositForm, WithdrawForm
from .models import MobilePayment, Transaction

log = logging.getLogger(__name__)


def _initial_phone(user):
    number = getattr(getattr(user, "profile", None), "phone", "")
    c = countries.for_user(user)
    return payments.pretty(c.code, number) if number.startswith(c.dial) else ""


def _method_name(mp):
    m = countries.get(mp.country).method(mp.method)
    return m.name if m else "mobile money"


@login_required
def deposit(request):
    c = countries.for_user(request.user)
    form = DepositForm(request.POST or None, user=request.user, initial={"phone": _initial_phone(request.user)})
    if request.method == "POST" and form.is_valid():
        try:
            mp = payments.start_deposit(request.user, form.cleaned_data["phone"], form.cleaned_data["amount"],
                                        form.cleaned_data["method"])
        except (payments.PaymentError, ValueError) as exc:
            form.add_error(None, str(exc))
        else:
            if mp.status == MobilePayment.Status.SUCCESS:
                messages.success(request, f"Deposit of {c.fmt(mp.amount)} received via {_method_name(mp)}.")
                return redirect(request.POST.get("next") or "core:home")
            if mp.status == MobilePayment.Status.FAILED:
                form.add_error(None, f"{_method_name(mp)} couldn't start the payment. Please try again in a moment.")
            else:
                return redirect("wallet:payment", ref=mp.reference)
    return render(request, "wallet/deposit.html", {
        "form": form, "quick_amounts": [c.money(x).normalize() for x in (20, 50, 100, 200, 500, 1000)],
        "tax_rate": c.deposit_tax, "authority": c.tax_authority, "methods": form.methods,
        "open": any(getattr(m, form.direction + "s") for m in form.methods)})


@login_required
def withdraw(request):
    c = countries.for_user(request.user)
    form = WithdrawForm(request.POST or None, user=request.user, initial={"phone": _initial_phone(request.user)})
    if request.method == "POST" and form.is_valid():
        try:
            mp = payments.start_withdrawal(request.user, form.cleaned_data["phone"], form.cleaned_data["amount"],
                                           form.cleaned_data["method"])
        except services.InsufficientFunds:
            form.add_error("amount", "You don't have enough balance for this withdrawal.")
        except (payments.PaymentError, ValueError) as exc:
            form.add_error(None, str(exc))
        else:
            name = _method_name(mp)
            text = {MobilePayment.Status.SUCCESS: f"sent to your {name}",
                    MobilePayment.Status.APPROVAL: f"requested — our team sends it to your {name} shortly",
                    MobilePayment.Status.PENDING: f"on its way to your {name}",
                    MobilePayment.Status.FAILED: "could not be paid — the money is back in your wallet"}[mp.status]
            (messages.error if mp.status == MobilePayment.Status.FAILED else messages.success)(
                request, f"Withdrawal of {c.fmt(mp.amount)} {text}.")
            return redirect("wallet:transactions")
    return render(request, "wallet/withdraw.html", {
        "form": form, "tax_rate": c.withdrawal_tax, "authority": c.tax_authority, "methods": form.methods,
        "open": any(getattr(m, form.direction + "s") for m in form.methods)})


@login_required
def payment(request, ref):
    """'Approve on your phone' page; it polls payment_status until Airtel answers."""
    mp = get_object_or_404(MobilePayment, reference=ref, user=request.user)
    return render(request, "wallet/payment.html", {"mp": mp, "number": payments.pretty(mp.country, mp.msisdn),
                                                   "method": _method_name(mp)})


@login_required
def payment_status(request, ref):
    mp = payments.refresh(get_object_or_404(MobilePayment, reference=ref, user=request.user))
    return JsonResponse({"status": mp.status, "message": mp.message,
                         "balance": str(services.get_wallet(request.user).balance)})


@csrf_exempt
@require_POST
def airtel_callback(request):
    """Airtel's result notification. Never trusted on its own: we look the transaction up and re-check its
    status with Airtel before any money moves, so a forged callback can't credit anything."""
    try:
        tx = (json.loads(request.body or b"{}").get("transaction") or {})
    except ValueError:
        return JsonResponse({"status": "bad request"}, status=400)
    mp = MobilePayment.objects.filter(reference=str(tx.get("id", ""))[:40]).first()
    if mp:
        payments.refresh(mp)
    return JsonResponse({"status": "received"})


@csrf_exempt
@require_POST
def mpesa_callback(request):
    """Safaricom's STK result. Refused unless it carries our secret token, so nobody can fake a 'paid' message."""
    token = mpesa.cfg()["CALLBACK_TOKEN"]
    if not token or request.GET.get("t") != token:
        log.warning("M-Pesa callback rejected: %s", "MPESA_CALLBACK_TOKEN not set" if not token else "wrong token")
        return JsonResponse({"ResultCode": 1, "ResultDesc": "Rejected"}, status=403)
    try:
        payload = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"ResultCode": 1, "ResultDesc": "Bad request"}, status=400)
    mp = payments.mpesa_callback(payload)
    log.warning("M-Pesa callback for %s: %s", getattr(mp, "reference", "unknown payment"), getattr(mp, "status", "-"))
    return JsonResponse({"ResultCode": 0, "ResultDesc": "Accepted"})


@login_required
def transactions(request):
    qs = request.user.transactions.all()
    kind = request.GET.get("kind")
    if kind in Transaction.Kind.values:
        qs = qs.filter(kind=kind)
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "wallet/transactions.html", {"page": page, "kinds": Transaction.Kind.choices, "kind": kind})
