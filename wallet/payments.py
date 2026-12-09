"""
Mobile-money flows for the three markets. Money only moves after the network confirms it.

* Kenya — M-Pesa (Safaricom Daraja STK push, paybill or till): the player gets a PIN prompt for the exact
  amount; Safaricom calls back (token-protected) and we also poll STK query, crediting the wallet exactly once.
  Withdrawals wait for staff, who send the money and mark it paid in the admin (until M-Pesa B2C is set up).
* Tanzania & Zambia — Airtel Money (USSD push + disbursements). Callbacks are never trusted on their own: we
  re-check the transaction with Airtel's status API. Withdrawals up to AIRTEL["AUTO_WITHDRAW_LIMIT"] (base units,
  scaled per country) are paid automatically; bigger ones wait for staff approval; failed payouts are refunded.

With DEMO_PAYMENTS on, every network is simulated and completes instantly.
"""
from __future__ import annotations

import dataclasses
import logging
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import transaction

from core import countries

from . import airtel, mpesa, services
from .models import MobilePayment, Transaction

log = logging.getLogger(__name__)
S = MobilePayment.Status


class PaymentError(Exception):
    pass


def _ref(prefix):
    return prefix + uuid.uuid4().hex[:14].upper()


def ready(country, provider) -> bool:
    """Is this network's API set up on the server? (Always true in demo mode.)"""
    if settings.DEMO_PAYMENTS:
        return True
    if provider == "mpesa":
        return mpesa.configured()
    if provider == "airtel":
        return airtel.configured(country.code)
    return True


def methods(country):
    """The country's payment methods, with deposits switched off on networks whose keys aren't set yet.
    M-Pesa withdrawals stay open: staff pay them by hand from the business account."""
    out = []
    for m in country.methods:
        ok = ready(country, m.provider)
        out.append(dataclasses.replace(m, deposits=m.deposits and ok,
                                       withdrawals=m.withdrawals and (ok or m.provider == "mpesa")))
    return out


def _method(user, key, direction):
    c = countries.for_user(user)
    usable = methods(c)
    m = next((m for m in usable if m.key == key), None) or next((m for m in usable if getattr(m, direction + "s")), None)
    if not m or not getattr(m, direction + "s"):
        raise PaymentError(f"{m.name if m else 'That method'} isn't available for {direction}s yet")
    return c, m


def pretty(country, number):
    n = number[-9:]
    return f"0{n[:3]} {n[3:6]} {n[6:]}"


# ---------------------------------------------------------------------------- deposits
def start_deposit(user, number, amount, method_key="") -> MobilePayment:
    c, m = _method(user, method_key, "deposit")
    msisdn = c.normalize(number)
    if not m.accepts(msisdn):
        raise PaymentError(f"That number isn't on {m.name}")
    mp = MobilePayment.objects.create(user=user, direction=MobilePayment.Direction.DEPOSIT, provider=m.provider,
                                      country=c.code, method=m.key, msisdn=msisdn, amount=services.money(amount),
                                      reference=_ref("DEP"))
    if settings.DEMO_PAYMENTS:
        _complete_deposit(mp.pk, "DEMO-" + mp.reference, "Demo payment")
    elif m.provider == "mpesa":
        try:
            res = mpesa.stk_push(msisdn, mp.amount, mp.reference, "Deposit")
        except mpesa.MpesaError as exc:
            log.warning("M-Pesa STK push failed: %s", exc)
            MobilePayment.objects.filter(pk=mp.pk).update(status=S.FAILED, message=str(exc)[:255])
        else:
            MobilePayment.objects.filter(pk=mp.pk).update(checkout_id=res["checkout_id"], message=res["message"][:255])
    else:
        try:
            res = airtel.request_payment(msisdn[-9:], mp.amount, mp.reference, f"{settings.SITE_NAME} deposit", c.code)
        except airtel.AirtelError as exc:
            log.warning("Airtel collection failed: %s", exc)
            MobilePayment.objects.filter(pk=mp.pk).update(status=S.FAILED, message=str(exc)[:255])
        else:
            MobilePayment.objects.filter(pk=mp.pk).update(message=(res.get("message") or "")[:255])
    mp.refresh_from_db()
    return mp


@transaction.atomic
def _complete_deposit(pk, provider_ref="", message=""):
    mp = MobilePayment.objects.select_for_update().get(pk=pk)
    if mp.status != S.PENDING:
        return mp                                    # already credited / failed: never twice
    m = countries.get(mp.country).method(mp.method)
    note = f"{m.name if m else 'Mobile money'} {pretty(mp.country, mp.msisdn)}" + (" (demo)" if settings.DEMO_PAYMENTS else "")
    dep, _tax, _net = services.deposit_with_tax(mp.user, mp.amount, reference=mp.reference, note=note)
    mp.status, mp.provider_ref, mp.message, mp.transaction = S.SUCCESS, provider_ref[:64], message[:255], dep
    mp.save(update_fields=["status", "provider_ref", "message", "transaction", "updated_at"])
    from accounts.services import reward_referrer_on_first_deposit
    reward_referrer_on_first_deposit(mp.user)
    return mp


def _fail(mp, message):
    MobilePayment.objects.filter(pk=mp.pk, status=S.PENDING).update(status=S.FAILED, message=(message or "Declined")[:255])
    mp.refresh_from_db()
    return mp


def refresh_deposit(mp: MobilePayment) -> MobilePayment:
    """Ask the network how a pending deposit went (waiting page, callbacks, reconcile command)."""
    if mp.status != S.PENDING or settings.DEMO_PAYMENTS:
        return mp
    if mp.provider == "mpesa":
        if not mp.checkout_id:
            return mp
        try:
            res = mpesa.stk_query(mp.checkout_id)
        except mpesa.MpesaError as exc:
            log.warning("M-Pesa query failed for %s: %s", mp.reference, exc)
            return mp
        if res["status"] == "paid":
            return _complete_deposit(mp.pk, mp.provider_ref or mp.checkout_id, res["message"])
        if res["status"] == "failed":
            return _fail(mp, res["message"])
        return mp
    try:
        res = airtel.payment_status(mp.reference, mp.country)
    except airtel.AirtelError as exc:
        log.warning("Airtel status check failed for %s: %s", mp.reference, exc)
        return mp
    if res["status"] == airtel.SUCCESS:
        return _complete_deposit(mp.pk, res.get("airtel_money_id") or "", res.get("message") or "")
    if res["status"] == airtel.FAILED:
        return _fail(mp, res.get("message"))
    return mp


def mpesa_callback(payload: dict) -> MobilePayment | None:
    """Safaricom's STK result (the view has already checked the callback token)."""
    cb = mpesa.parse_callback(payload)
    mp = MobilePayment.objects.filter(provider="mpesa", checkout_id=cb["checkout_id"]).first() if cb["checkout_id"] else None
    if mp is None or mp.status != S.PENDING:
        return mp
    if not cb["paid"]:
        return _fail(mp, cb["message"])
    try:
        paid = Decimal(str(cb["amount"]))
    except Exception:
        paid = Decimal(0)
    if paid < mp.amount:                              # never credit more than was actually paid
        log.error("M-Pesa paid %s for %s expecting %s", paid, mp.reference, mp.amount)
        return _fail(mp, f"Paid {paid} but {mp.amount} was expected — contact support")
    return _complete_deposit(mp.pk, cb["receipt"], cb["message"])


# ---------------------------------------------------------------------------- withdrawals
def start_withdrawal(user, number, amount, method_key="") -> MobilePayment:
    c, m = _method(user, method_key, "withdrawal")
    msisdn = c.normalize(number)
    if not m.accepts(msisdn):
        raise PaymentError(f"That number isn't on {m.name}")
    with transaction.atomic():
        tx, _tax, net = services.withdraw_with_tax(user, amount, reference=_ref("WDR"), phone=pretty(c.code, msisdn),
                                                   method=m.name)
        mp = MobilePayment.objects.create(user=user, direction=MobilePayment.Direction.WITHDRAWAL, provider=m.provider,
                                          country=c.code, method=m.key, msisdn=msisdn, amount=net,
                                          reference=tx.reference, transaction=tx)
    if settings.DEMO_PAYMENTS:
        _finish_withdrawal(mp.pk, True, "DEMO-" + mp.reference, "Demo payout")
    elif m.provider == "airtel" and mp.amount <= c.money(settings.AIRTEL["AUTO_WITHDRAW_LIMIT"]):
        send_withdrawal(mp)
    else:                                             # M-Pesa (until B2C) and large Airtel payouts: staff approve
        MobilePayment.objects.filter(pk=mp.pk).update(status=S.APPROVAL)
    mp.refresh_from_db()
    return mp


def send_withdrawal(mp: MobilePayment) -> MobilePayment:
    """Pay a pending / approved Airtel withdrawal through the network."""
    if mp.provider != "airtel":
        raise PaymentError("Only Airtel withdrawals can be sent automatically — pay M-Pesa by hand and mark it paid")
    with transaction.atomic():
        locked = MobilePayment.objects.select_for_update().get(pk=mp.pk)
        if locked.status not in (S.PENDING, S.APPROVAL) or locked.provider_ref:
            return locked
        locked.status = S.PENDING
        locked.save(update_fields=["status", "updated_at"])
    try:
        res = airtel.disburse(mp.msisdn[-9:], mp.amount, mp.reference, f"{settings.SITE_NAME} withdrawal", mp.country)
    except airtel.AirtelError as exc:
        log.warning("Airtel disbursement failed for %s: %s", mp.reference, exc)
        return _finish_withdrawal(mp.pk, False, "", str(exc))
    return _apply_disbursement(mp.pk, res)


def mark_paid_manually(mp: MobilePayment, receipt="") -> MobilePayment:
    """Staff sent the money themselves (e.g. M-Pesa from the business account) — close the withdrawal as paid."""
    return _finish_withdrawal(mp.pk, True, receipt or "MANUAL", "Paid by staff")


def refresh_withdrawal(mp: MobilePayment) -> MobilePayment:
    if mp.status != S.PENDING or settings.DEMO_PAYMENTS or mp.provider != "airtel":
        return mp
    try:
        res = airtel.disbursement_status(mp.reference, mp.country)
    except airtel.AirtelError as exc:
        log.warning("Airtel disbursement status failed for %s: %s", mp.reference, exc)
        return mp
    return _apply_disbursement(mp.pk, res)


def _apply_disbursement(pk, res):
    if res.get("status") == airtel.SUCCESS:
        return _finish_withdrawal(pk, True, res.get("airtel_money_id") or "", res.get("message") or "")
    if res.get("status") == airtel.FAILED:
        return _finish_withdrawal(pk, False, "", res.get("message") or "Airtel declined the payout")
    MobilePayment.objects.filter(pk=pk).update(provider_ref=(res.get("airtel_money_id") or "")[:64],
                                               message=(res.get("message") or "In progress")[:255])
    return MobilePayment.objects.get(pk=pk)


@transaction.atomic
def _finish_withdrawal(pk, ok, provider_ref, message):
    mp = MobilePayment.objects.select_for_update().get(pk=pk)
    if mp.status in (S.SUCCESS, S.FAILED):
        return mp
    if ok:
        Transaction.objects.filter(pk=mp.transaction_id).update(status=Transaction.Status.COMPLETED)
        mp.status = S.SUCCESS
    else:
        services.refund_withdrawal(mp.transaction)          # money back to the wallet, tax voided
        mp.status = S.FAILED
    mp.provider_ref, mp.message = provider_ref[:64], message[:255]
    mp.save(update_fields=["status", "provider_ref", "message", "updated_at"])
    return mp


def reconcile_user(user):
    """Re-check this player's recent pending deposits (at most every 20s per player). Runs on page loads, so a
    paid deposit is credited even if Safaricom's callback never arrives and no cron job is running."""
    from datetime import timedelta

    from django.core.cache import cache
    from django.utils import timezone
    if settings.DEMO_PAYMENTS or not cache.add(f"recon:{user.pk}", 1, 20):
        return
    pending = MobilePayment.objects.filter(user=user, direction=MobilePayment.Direction.DEPOSIT, status=S.PENDING,
                                           created_at__gte=timezone.now() - timedelta(days=3))
    for mp in pending[:5]:
        try:
            refresh_deposit(mp)
        except Exception:                               # never break a page because a network check failed
            log.exception("Reconcile failed for %s", mp.reference)


def refresh(mp: MobilePayment) -> MobilePayment:
    return refresh_deposit(mp) if mp.direction == MobilePayment.Direction.DEPOSIT else refresh_withdrawal(mp)
