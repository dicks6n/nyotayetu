"""
Airtel Money flows. Money only moves after Airtel confirms it:

* Deposit: create a pending MobilePayment → USSD push → the player enters their PIN → Airtel calls back
  (or we poll) → we re-check the status with Airtel → credit the wallet exactly once.
* Withdrawal: debit the wallet (pending) → disburse automatically up to AIRTEL["AUTO_WITHDRAW_LIMIT"], above
  that after staff approval → on success mark it paid, on failure refund the player.

With DEMO_PAYMENTS on, Airtel is simulated and everything completes instantly.
"""
from __future__ import annotations

import logging
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import transaction

from core import phones

from . import airtel, services
from .models import MobilePayment, Transaction

log = logging.getLogger(__name__)
S = MobilePayment.Status


def _ref(prefix):
    return prefix + uuid.uuid4().hex[:14].upper()


# ---------------------------------------------------------------------------- deposits
def start_deposit(user, number, amount) -> MobilePayment:
    mp = MobilePayment.objects.create(user=user, direction=MobilePayment.Direction.DEPOSIT,
                                      msisdn=phones.normalize(number), amount=services.money(amount),
                                      reference=_ref("DEP"))
    if settings.DEMO_PAYMENTS:
        _complete_deposit(mp.pk, "DEMO-" + mp.reference, "Demo payment")
        mp.refresh_from_db()
        return mp
    try:
        res = airtel.request_payment(phones.msisdn(number), mp.amount, mp.reference, f"{settings.SITE_NAME} deposit")
    except airtel.AirtelError as exc:
        log.warning("Airtel collection failed: %s", exc)
        MobilePayment.objects.filter(pk=mp.pk).update(status=S.FAILED, message=str(exc)[:255])
        mp.refresh_from_db()
        return mp
    MobilePayment.objects.filter(pk=mp.pk).update(message=(res.get("message") or "")[:255])
    mp.refresh_from_db()
    return mp


@transaction.atomic
def _complete_deposit(pk, provider_ref="", message=""):
    mp = MobilePayment.objects.select_for_update().get(pk=pk)
    if mp.status != S.PENDING:
        return mp                                    # already credited / failed: never twice
    note = f"Airtel Money {phones.pretty(mp.msisdn)}" + (" (demo)" if settings.DEMO_PAYMENTS else "")
    dep, _tax, _net = services.deposit_with_tax(mp.user, mp.amount, reference=mp.reference, note=note)
    mp.status, mp.provider_ref, mp.message, mp.transaction = S.SUCCESS, provider_ref[:64], message[:255], dep
    mp.save(update_fields=["status", "provider_ref", "message", "transaction", "updated_at"])
    from accounts.services import reward_referrer_on_first_deposit
    reward_referrer_on_first_deposit(mp.user)
    return mp


def refresh_deposit(mp: MobilePayment) -> MobilePayment:
    """Ask Airtel how a pending deposit went (used by callbacks, the waiting page and the reconcile command)."""
    if mp.status != S.PENDING or settings.DEMO_PAYMENTS:
        return mp
    try:
        res = airtel.payment_status(mp.reference)
    except airtel.AirtelError as exc:
        log.warning("Airtel status check failed for %s: %s", mp.reference, exc)
        return mp
    if res["status"] == airtel.SUCCESS:
        return _complete_deposit(mp.pk, res.get("airtel_money_id") or "", res.get("message") or "")
    if res["status"] == airtel.FAILED:
        MobilePayment.objects.filter(pk=mp.pk, status=S.PENDING).update(status=S.FAILED,
                                                                         message=(res.get("message") or "Declined")[:255])
    mp.refresh_from_db()
    return mp


# ---------------------------------------------------------------------------- withdrawals
def start_withdrawal(user, number, amount) -> MobilePayment:
    with transaction.atomic():
        tx, _tax, net = services.withdraw_with_tax(user, amount, reference=_ref("WDR"), phone=phones.pretty(number))
        mp = MobilePayment.objects.create(user=user, direction=MobilePayment.Direction.WITHDRAWAL,
                                          msisdn=phones.normalize(number), amount=net, reference=tx.reference,
                                          transaction=tx)
    if settings.DEMO_PAYMENTS:
        _finish_withdrawal(mp.pk, True, "DEMO-" + mp.reference, "Demo payout")
    elif mp.amount <= Decimal(str(settings.AIRTEL["AUTO_WITHDRAW_LIMIT"])):
        send_withdrawal(mp)
    else:
        MobilePayment.objects.filter(pk=mp.pk).update(status=S.APPROVAL)
    mp.refresh_from_db()
    return mp


def send_withdrawal(mp: MobilePayment) -> MobilePayment:
    """Pay a pending / approved withdrawal through Airtel."""
    with transaction.atomic():
        locked = MobilePayment.objects.select_for_update().get(pk=mp.pk)
        if locked.status not in (S.PENDING, S.APPROVAL) or locked.provider_ref:
            return locked
        locked.status = S.PENDING
        locked.save(update_fields=["status", "updated_at"])
    try:
        res = airtel.disburse(phones.msisdn(mp.msisdn), mp.amount, mp.reference, f"{settings.SITE_NAME} withdrawal")
    except airtel.AirtelError as exc:
        log.warning("Airtel disbursement failed for %s: %s", mp.reference, exc)
        return _finish_withdrawal(mp.pk, False, "", str(exc))
    return _apply_disbursement(mp.pk, res)


def refresh_withdrawal(mp: MobilePayment) -> MobilePayment:
    if mp.status != S.PENDING or settings.DEMO_PAYMENTS:
        return mp
    try:
        res = airtel.disbursement_status(mp.reference)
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


def refresh(mp: MobilePayment) -> MobilePayment:
    return refresh_deposit(mp) if mp.direction == MobilePayment.Direction.DEPOSIT else refresh_withdrawal(mp)
