"""
Seamless wallet for licensed live-dealer studios.

The studio streams its tables in an iframe (launch URL from LiveProvider.launch_url) and moves money
by calling us. Every studio has its own spec, so this is a generic, signed JSON protocol — when you sign
with a studio, map their field names onto `handle()` (usually a few lines).

    POST /live-casino/wallet/<provider code>/
    X-Signature: hex(HMAC_SHA256(secret, raw request body))      secret = env LIVE_PROVIDER_<CODE>_SECRET

    {"action": "balance",  "token": "..."}
    {"action": "debit",    "token": "...", "transaction_id": "t1", "round_id": "r9", "amount": "100.00"}
    {"action": "credit",   "token": "...", "transaction_id": "t2", "round_id": "r9", "amount": "195.00"}
    {"action": "rollback", "token": "...", "transaction_id": "t3", "ref_transaction_id": "t1"}

    -> {"status": "OK", "balance": "1234.50", "currency": "ZMW"}
       or {"status": "INSUFFICIENT_FUNDS" | "INVALID_TOKEN" | "INVALID_SIGNATURE" | "BET_LIMIT" | "BAD_REQUEST", ...}

Retries are safe: a repeated transaction_id returns OK without moving money twice. A rollback for a
debit we never saw is stored, so if that debit arrives late it is refused.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from core import countries
from wallet import services as wallet
from wallet.models import Transaction

from .models import LiveProvider, ProviderSession, ProviderTransaction

SESSION_HOURS = 12


def new_session(user, provider, table=None) -> ProviderSession:
    return ProviderSession.objects.create(token=secrets.token_urlsafe(32), user=user, provider=provider, table=table)


def launch_url(session: ProviderSession, request=None) -> str:
    lobby = request.build_absolute_uri("/live-casino/") if request else "/live-casino/"
    return session.provider.launch_url.format(
        token=session.token, game=(session.table.provider_game if session.table else ""),
        currency=countries.for_user(session.user).currency, lang="en", lobby=lobby)


def signature_ok(provider: LiveProvider, body: bytes, signature: str) -> bool:
    if not provider.secret:
        return False
    expected = hmac.new(provider.secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, (signature or "").strip().lower())


def _ok(user):
    return {"status": "OK", "balance": str(wallet.get_wallet(user).balance), "currency": countries.for_user(user).currency}


def _err(status, message=""):
    return {"status": status, "message": message}


def handle(provider: LiveProvider, body: bytes, signature: str) -> dict:
    if not provider.ready:
        return _err("PROVIDER_DISABLED")
    if not signature_ok(provider, body, signature):
        return _err("INVALID_SIGNATURE")
    try:
        data = json.loads(body or b"{}")
        action = data["action"]
    except (ValueError, KeyError, TypeError):
        return _err("BAD_REQUEST", "JSON body with an 'action' is required")

    session = ProviderSession.objects.filter(provider=provider, token=data.get("token", "")).select_related("user").first()
    if not session:
        return _err("INVALID_TOKEN")
    user = session.user
    fresh = session.last_seen >= timezone.now() - timedelta(hours=SESSION_HOURS)
    if action == "balance":
        if not fresh:
            return _err("INVALID_TOKEN", "Session expired")
        session.save(update_fields=["last_seen"])
        return _ok(user)

    tx_id = str(data.get("transaction_id", ""))[:100]
    if not tx_id:
        return _err("BAD_REQUEST", "transaction_id is required")
    try:
        amount = wallet.money(data.get("amount", "0"))
    except (InvalidOperation, TypeError, ValueError):
        return _err("BAD_REQUEST", "Invalid amount")
    if amount < 0:
        return _err("BAD_REQUEST", "Negative amount")

    try:
        with transaction.atomic():
            return _apply(provider, user, action, data, tx_id, amount, fresh)
    except IntegrityError:                                         # a concurrent retry won the race
        return _ok(user)


def _apply(provider, user, action, data, tx_id, amount, fresh):
    done = ProviderTransaction.objects.filter(provider=provider, transaction_id=tx_id).first()
    if done:                                                       # retry of something we already did
        if done.kind == ProviderTransaction.Kind.DEBIT and done.rolled_back and action == "debit":
            return _err("TRANSACTION_ROLLED_BACK")
        return _ok(user)
    ref_note = f"{provider.code}:{tx_id}"[:64]
    common = dict(provider=provider, transaction_id=tx_id, user=user,
                  round_id=str(data.get("round_id", ""))[:100], amount=amount)

    if action == "debit":
        if not fresh:
            return _err("INVALID_TOKEN", "Session expired")
        try:
            wallet.validate_stake(user, amount)
        except wallet.StakeError as exc:
            return _err("BET_LIMIT", str(exc))
        try:
            wtx = wallet.debit(user, amount, Transaction.Kind.LIVE_BET, reference=ref_note,
                               note=f"{provider.name} round {common['round_id']}")
        except wallet.InsufficientFunds:
            return _err("INSUFFICIENT_FUNDS")
        ProviderTransaction.objects.create(kind=ProviderTransaction.Kind.DEBIT, wallet_tx=wtx, **common)

    elif action == "credit":
        wtx = None
        if amount > 0:
            wtx = wallet.credit(user, amount, Transaction.Kind.LIVE_WIN, reference=ref_note,
                                note=f"{provider.name} round {common['round_id']}")
        ProviderTransaction.objects.create(kind=ProviderTransaction.Kind.CREDIT, wallet_tx=wtx, **common)

    elif action == "rollback":
        ref = str(data.get("ref_transaction_id", ""))[:100]
        original = ProviderTransaction.objects.select_for_update().filter(
            provider=provider, transaction_id=ref, kind=ProviderTransaction.Kind.DEBIT).first()
        wtx = None
        if original and not original.rolled_back:
            wtx = wallet.credit(user, original.amount, Transaction.Kind.LIVE_REFUND, reference=ref_note,
                                note=f"{provider.name} rollback {ref}")
            original.rolled_back = True
            original.save(update_fields=["rolled_back"])
        elif not original and ref:
            # tombstone: refuse this debit if it ever arrives after its rollback
            ProviderTransaction.objects.create(provider=provider, transaction_id=ref, user=user, rolled_back=True,
                                               kind=ProviderTransaction.Kind.DEBIT, round_id=common["round_id"])
        common["amount"] = original.amount if original else Decimal("0")
        ProviderTransaction.objects.create(kind=ProviderTransaction.Kind.ROLLBACK, wallet_tx=wtx,
                                           ref_transaction_id=ref, **common)
    else:
        return _err("BAD_REQUEST", f"Unknown action {action}")
    return _ok(user)
