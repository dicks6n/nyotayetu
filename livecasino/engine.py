"""
Shared-round engine for the in-house live tables (same lazy, wall-clock design as Aviator).

Each round:
    BETTING    (table.betting_seconds)       players place / change chips
    REVEALING  (rules.reveal(result) s)      the wheel spins / cards are dealt; no more bets
    RESULT     (LIVE_CASINO["RESULT_SECONDS"]) winners shown, then the next round starts

Provably fair: the result comes from HMAC_SHA256(server_seed, "<table>:<round>:<cursor>") floats.
sha256(server_seed) is shown while betting is open; the seed is published once the round is over.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from casino import fair
from core import countries
from wallet import services as wallet
from wallet.models import Transaction

from . import games
from .models import LiveBet, LiveRound, LiveTable

CFG = settings.LIVE_CASINO


class LiveError(Exception):
    pass


# ---------------------------------------------------------------------------- rounds
def compute_result(table: LiveTable, server_seed: str, sequence: int) -> dict:
    rules = games.RULES[table.game]
    return rules["draw"](fair.floats(server_seed, table.slug, sequence, rules["floats"]))


def _new_round(table, sequence, now) -> LiveRound:
    seed = secrets.token_hex(32)
    result = compute_result(table, seed, sequence)
    closes = now + timedelta(seconds=table.betting_seconds)
    settles = closes + timedelta(seconds=games.RULES[table.game]["reveal"](result))
    return LiveRound.objects.create(
        table=table, sequence=sequence, server_seed=seed, seed_hash=hashlib.sha256(seed.encode()).hexdigest(),
        result=result, betting_ends_at=closes, settles_at=settles,
        next_round_at=settles + timedelta(seconds=CFG["RESULT_SECONDS"]))


def current_round(table: LiveTable, now=None) -> LiveRound:
    now = now or timezone.now()
    latest = table.rounds.order_by("-sequence").first()
    if latest and now < latest.next_round_at:
        if latest.phase(now) == "result" and not latest.settled:
            settle(latest)
        return latest
    if latest and not latest.settled:
        settle(latest)
    try:
        with transaction.atomic():
            return _new_round(table, (latest.sequence + 1) if latest else 1, now)
    except IntegrityError:            # another request opened it at the same moment
        return table.rounds.order_by("-sequence").first()


def settle(rnd: LiveRound) -> int:
    """Pay every bet in a finished round exactly once. Returns the number of bets settled."""
    with transaction.atomic():
        if not LiveRound.objects.filter(pk=rnd.pk, settled=False).update(settled=True):
            return 0
        rules = games.RULES[rnd.table.game]
        bets = list(rnd.bets.select_related("user").select_for_update())
        per_user: dict = {}
        for bet in bets:
            mult = rules["returns"](bet.spot, rnd.result)
            bet.payout = wallet.money(bet.amount * mult)
            bet.status = (LiveBet.Status.PUSH if mult == 1 else LiveBet.Status.WON if mult > 1 else LiveBet.Status.LOST)
            per_user.setdefault(bet.user, Decimal("0"))
            per_user[bet.user] += bet.payout
        LiveBet.objects.bulk_update(bets, ["payout", "status"])
        for user, total in per_user.items():
            total = min(total, wallet.cap(user, CFG["MAX_WIN"]))
            if total > 0:
                wallet.credit(user, total, Transaction.Kind.LIVE_WIN, reference=f"LV{rnd.pk}",
                              note=f"{rnd.table.name} #{rnd.sequence}")
        rnd.settled = True
        return len(bets)


# ---------------------------------------------------------------------------- betting
@transaction.atomic
def place(user, table: LiveTable, sequence: int, spots: dict) -> dict:
    """
    Replace the player's chips for this round with `spots` ({spot: amount}). Only the difference
    moves money: adding chips debits the wallet, removing them (undo/clear) refunds it.
    """
    rnd = current_round(table)
    if rnd.sequence != int(sequence) or rnd.phase(timezone.now()) != "betting":
        raise LiveError("No more bets — wait for the next round")
    c = countries.for_user(user)
    rules = games.RULES[table.game]
    wanted: dict = {}
    for raw, amount in (spots or {}).items():
        spot = rules["spot"](raw)
        try:
            amount = wallet.money(amount)
        except Exception:
            raise LiveError("Invalid amount")
        if amount <= 0:
            continue
        if amount < c.money(table.min_bet):
            raise LiveError(f"Minimum per bet is {c.fmt(c.money(table.min_bet))}")
        wanted[spot] = wanted.get(spot, Decimal("0")) + amount
    if len(wanted) > 60:
        raise LiveError("Too many bets on one round")
    total = sum(wanted.values(), Decimal("0"))
    if total > c.money(table.max_bet):
        raise LiveError(f"Table limit is {c.fmt(c.money(table.max_bet))} per round")
    if total:
        try:
            wallet.validate_stake(user, total, table.min_bet, table.max_bet)
        except wallet.StakeError as exc:
            raise LiveError(str(exc))

    current = {b.spot: b for b in LiveBet.objects.select_for_update().filter(user=user, round=rnd)}
    old_total = sum((b.amount for b in current.values()), Decimal("0"))
    delta = total - old_total
    if delta > 0:
        try:
            wallet.debit(user, delta, Transaction.Kind.LIVE_BET, reference=f"LV{rnd.pk}",
                         note=f"{table.name} #{rnd.sequence}")
        except wallet.InsufficientFunds:
            raise LiveError("Insufficient balance — please deposit")
    elif delta < 0:
        wallet.credit(user, -delta, Transaction.Kind.LIVE_REFUND, reference=f"LV{rnd.pk}",
                      note=f"{table.name} #{rnd.sequence} chips removed")
    for spot, bet in current.items():
        if spot not in wanted:
            bet.delete()
        elif bet.amount != wanted[spot]:
            bet.amount = wanted[spot]
            bet.save(update_fields=["amount"])
    LiveBet.objects.bulk_create([LiveBet(user=user, round=rnd, spot=s, amount=a)
                                 for s, a in wanted.items() if s not in current])
    return {s: str(a) for s, a in wanted.items()}


# ---------------------------------------------------------------------------- state for the client
def _watchers(table, viewer_key):
    """Real head-count: browsers that polled this table in the last 10 seconds."""
    key = f"live:watch:{table.slug}"
    now = timezone.now().timestamp()
    seen = {k: t for k, t in (cache.get(key) or {}).items() if now - t < 10}
    if viewer_key:
        seen[viewer_key] = now
        cache.set(key, seen, 60)
    return len(seen)


def public_result(rnd, now):
    if rnd.phase(now) == "betting":
        return games.public_before_close(rnd.table.game, rnd.result)
    return rnd.result


def history(table, limit=14):
    now = timezone.now()
    rounds = table.rounds.filter(settles_at__lte=now).order_by("-sequence")[:limit]
    return [{"seq": r.sequence, "result": r.result} for r in rounds]


def state(table: LiveTable, user=None, viewer_key=None) -> dict:
    now = timezone.now()
    rnd = current_round(table, now)
    phase = rnd.phase(now)
    data = {
        "round": rnd.sequence, "phase": phase, "seed_hash": rnd.seed_hash,
        "server_time": now.timestamp(),
        "betting_ends_at": rnd.betting_ends_at.timestamp(), "settles_at": rnd.settles_at.timestamp(),
        "next_round_at": rnd.next_round_at.timestamp(),
        "result": public_result(rnd, now), "history": history(table),
        "players": rnd.bets.values("user").distinct().count(), "watching": _watchers(table, viewer_key),
    }
    prev = table.rounds.filter(sequence=rnd.sequence - 1).first()
    if prev:
        data["previous"] = {"seq": prev.sequence, "seed": prev.server_seed if prev.settled else None,
                            "seed_hash": prev.seed_hash}
    if user is not None and user.is_authenticated:
        mine = list(rnd.bets.filter(user=user))
        data["my_bets"] = {b.spot: str(b.amount) for b in mine}
        if phase == "result" and mine:
            data["my_result"] = {"staked": str(sum(b.amount for b in mine)),
                                 "returned": str(min(sum(b.payout for b in mine), wallet.cap(user, CFG["MAX_WIN"])))}
        last = LiveBet.objects.filter(user=user, round__table=table).exclude(round=rnd).order_by("-round__sequence").first()
        data["rebet"] = ({b.spot: str(b.amount) for b in last.round.bets.filter(user=user)} if last else {})
    return data


def lobby_card(table: LiveTable) -> dict:
    now = timezone.now()
    rnd = current_round(table, now)
    return {"slug": table.slug, "phase": rnd.phase(now), "betting_ends_at": rnd.betting_ends_at.timestamp(),
            "server_time": now.timestamp(), "history": history(table, 8),
            "players": rnd.bets.values("user").distinct().count(), "watching": _watchers(table, None)}
