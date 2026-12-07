import json

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from core import phones

from . import payments, services
from .forms import DepositForm, WithdrawForm
from .models import MobilePayment, Transaction


def _initial_phone(user):
    number = getattr(getattr(user, "profile", None), "phone", "")
    return phones.pretty(number) if phones.is_airtel(number) else ""


@login_required
def deposit(request):
    form = DepositForm(request.POST or None, initial={"phone": _initial_phone(request.user)})
    if request.method == "POST" and form.is_valid():
        mp = payments.start_deposit(request.user, form.cleaned_data["phone"], form.cleaned_data["amount"])
        if mp.status == MobilePayment.Status.SUCCESS:
            messages.success(request, f"Deposit of {settings.CURRENCY} {mp.amount:,.2f} received from Airtel Money.")
            return redirect(request.POST.get("next") or "core:home")
        if mp.status == MobilePayment.Status.FAILED:
            form.add_error(None, "Airtel Money couldn't start the payment. Please try again in a moment.")
        else:
            return redirect("wallet:payment", ref=mp.reference)
    return render(request, "wallet/deposit.html", {
        "form": form, "quick_amounts": [20, 50, 100, 200, 500, 1000],
        "tax_rate": settings.TAX["DEPOSIT_TAX_PERCENT"], "authority": settings.TAX["AUTHORITY"]})


@login_required
def withdraw(request):
    form = WithdrawForm(request.POST or None, initial={"phone": _initial_phone(request.user)})
    if request.method == "POST" and form.is_valid():
        try:
            mp = payments.start_withdrawal(request.user, form.cleaned_data["phone"], form.cleaned_data["amount"])
        except services.InsufficientFunds:
            form.add_error("amount", "You don't have enough balance for this withdrawal.")
        else:
            text = {MobilePayment.Status.SUCCESS: "sent to your Airtel Money",
                    MobilePayment.Status.APPROVAL: "requested — large withdrawals are checked by our team first",
                    MobilePayment.Status.PENDING: "on its way to your Airtel Money",
                    MobilePayment.Status.FAILED: "could not be paid — the money is back in your wallet"}[mp.status]
            (messages.error if mp.status == MobilePayment.Status.FAILED else messages.success)(
                request, f"Withdrawal of {settings.CURRENCY} {mp.amount:,.2f} {text}.")
            return redirect("wallet:transactions")
    return render(request, "wallet/withdraw.html", {
        "form": form, "tax_rate": settings.TAX["WITHDRAWAL_TAX_PERCENT"], "authority": settings.TAX["AUTHORITY"]})


@login_required
def payment(request, ref):
    """'Approve on your phone' page; it polls payment_status until Airtel answers."""
    mp = get_object_or_404(MobilePayment, reference=ref, user=request.user)
    return render(request, "wallet/payment.html", {"mp": mp, "number": phones.pretty(mp.msisdn)})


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


@login_required
def transactions(request):
    qs = request.user.transactions.all()
    kind = request.GET.get("kind")
    if kind in Transaction.Kind.values:
        qs = qs.filter(kind=kind)
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "wallet/transactions.html", {"page": page, "kinds": Transaction.Kind.choices, "kind": kind})
