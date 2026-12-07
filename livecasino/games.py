"""
Rules for the in-house live tables. Each game has:

    draw(floats)               -> result dict (from provably-fair floats)
    spot(raw)                  -> normalised spot name, or ValueError if it isn't on the layout
    returns(spot, result)      -> what 1 unit staked on `spot` returns (stake included); 0 = lost
    reveal_seconds(result)     -> how long the table animates before bets are paid

These are standard published paytables — the house edge comes from the rules (the green zero,
the banker commission, the sic bo pay-table), never from changing results.
"""
from __future__ import annotations

import math
from decimal import Decimal

from casino import games as cg

D = Decimal

# ============================================================================ roulette (single zero)
WHEEL = [0, 32, 15, 19, 4, 21, 2, 25, 17, 34, 6, 27, 13, 36, 11, 30, 8, 23, 10, 5, 24, 16, 33, 1, 20, 14,
         31, 9, 22, 18, 29, 7, 28, 12, 35, 3, 26]
RED = cg.ROULETTE_RED
OUTSIDE = {"red": 2, "black": 2, "odd": 2, "even": 2, "low": 2, "high": 2}


def roulette_draw(fs):
    n = math.floor(fs[0] * 37)
    return {"number": n, "color": "green" if n == 0 else "red" if n in RED else "black"}


def roulette_spot(raw: str) -> str:
    raw = str(raw).strip().lower()
    if raw in OUTSIDE:
        return raw
    kind, _, val = raw.partition(":")
    if kind in ("dozen", "column") and val in ("1", "2", "3"):
        return raw
    if kind == "n":
        nums = sorted({int(x) for x in val.split("-")})
        # straight, split, street/trio, corner, six-line — each pays 36/k (incl. stake)
        if len(nums) in (1, 2, 3, 4, 6) and all(0 <= x <= 36 for x in nums):
            return "n:" + "-".join(map(str, nums))
    raise ValueError(f"Unknown bet {raw}")


def roulette_returns(spot, r) -> Decimal:
    n = r["number"]
    if spot.startswith("n:"):
        nums = [int(x) for x in spot[2:].split("-")]
        return D(36) / len(nums) if n in nums else D(0)
    if n == 0:
        return D(0)
    kind, _, val = spot.partition(":")
    if kind == "dozen":
        return D(3) if (n - 1) // 12 + 1 == int(val) else D(0)
    if kind == "column":
        return D(3) if (n - 1) % 3 + 1 == int(val) else D(0)
    win = {"red": n in RED, "black": n not in RED, "odd": n % 2 == 1, "even": n % 2 == 0,
           "low": n <= 18, "high": n >= 19}[kind]
    return D(2) if win else D(0)


# ============================================================================ baccarat (punto banco)
BACCARAT_SPOTS = {"player", "banker", "tie", "player_pair", "banker_pair"}


def baccarat_draw(fs):
    cards = cg.cards_from(fs[:6])
    deal = cg.baccarat_deal(cards)
    return {**deal, "player_pair": cg.rank(deal["player"][0]) == cg.rank(deal["player"][1]),
            "banker_pair": cg.rank(deal["banker"][0]) == cg.rank(deal["banker"][1])}


def baccarat_spot(raw):
    raw = str(raw).strip().lower()
    if raw in BACCARAT_SPOTS:
        return raw
    raise ValueError(f"Unknown bet {raw}")


def baccarat_returns(spot, r) -> Decimal:
    w = r["winner"]
    if spot in ("player", "banker"):
        if w == "tie":
            return D(1)                                 # push: player/banker bets are returned on a tie
        return (D(2) if spot == "player" else D("1.95")) if w == spot else D(0)
    if spot == "tie":
        return D(9) if w == "tie" else D(0)             # 8:1
    return D(12) if r[spot] else D(0)                   # pairs 11:1


# ============================================================================ sic bo (three dice)
TOTAL_PAYS = {4: 60, 17: 60, 5: 30, 16: 30, 6: 17, 15: 17, 7: 12, 14: 12, 8: 8, 13: 8, 9: 6, 12: 6, 10: 6, 11: 6}


def sicbo_draw(fs):
    dice = [math.floor(f * 6) + 1 for f in fs[:3]]
    return {"dice": dice, "total": sum(dice), "triple": len(set(dice)) == 1}


def sicbo_spot(raw):
    raw = str(raw).strip().lower()
    if raw in ("small", "big", "odd", "even", "any_triple"):
        return raw
    kind, _, val = raw.partition(":")
    if kind == "total" and val.isdigit() and int(val) in TOTAL_PAYS:
        return raw
    if kind == "single" and val in "123456" and len(val) == 1:
        return raw
    raise ValueError(f"Unknown bet {raw}")


def sicbo_returns(spot, r) -> Decimal:
    t, triple = r["total"], r["triple"]
    if spot == "any_triple":
        return D(31) if triple else D(0)                 # 30:1
    if spot in ("small", "big", "odd", "even"):
        if triple:
            return D(0)                                  # all four lose on any triple
        win = {"small": 4 <= t <= 10, "big": 11 <= t <= 17, "odd": t % 2 == 1, "even": t % 2 == 0}[spot]
        return D(2) if win else D(0)
    kind, _, val = spot.partition(":")
    if kind == "total":
        return D(TOTAL_PAYS[int(val)] + 1) if t == int(val) else D(0)
    hits = r["dice"].count(int(val))                     # single number: 1:1, 2:1, 3:1
    return D(1 + hits) if hits else D(0)


# ============================================================================ andar bahar (one deck)
def andar_bahar_draw(fs):
    deck = list(range(52))
    for i in range(51):                                  # Fisher–Yates from the fair floats
        j = i + math.floor(fs[i] * (52 - i))
        deck[i], deck[j] = deck[j], deck[i]
    joker, rest = deck[0], deck[1:]
    for k, c in enumerate(rest):                         # first card goes to Andar, then alternate
        if cg.rank(c) == cg.rank(joker):
            dealt = rest[:k + 1]
            return {"joker": joker, "dealt": dealt, "winner": "andar" if k % 2 == 0 else "bahar"}
    raise AssertionError("unreachable: a deck always holds three more cards of the joker's rank")


def andar_bahar_spot(raw):
    raw = str(raw).strip().lower()
    if raw in ("andar", "bahar"):
        return raw
    raise ValueError(f"Unknown bet {raw}")


def andar_bahar_returns(spot, r) -> Decimal:
    if r["winner"] != spot:
        return D(0)
    return D("1.9") if spot == "andar" else D(2)         # Andar 0.9:1 (it gets the first card), Bahar 1:1


# ============================================================================ registry
RULES = {
    "roulette": dict(floats=1, draw=roulette_draw, spot=roulette_spot, returns=roulette_returns,
                     reveal=lambda r: 10),
    "baccarat": dict(floats=6, draw=baccarat_draw, spot=baccarat_spot, returns=baccarat_returns,
                     reveal=lambda r: 2 + 1.2 * (len(r["player"]) + len(r["banker"]))),
    "sicbo": dict(floats=3, draw=sicbo_draw, spot=sicbo_spot, returns=sicbo_returns,
                  reveal=lambda r: 7),
    "andar_bahar": dict(floats=51, draw=andar_bahar_draw, spot=andar_bahar_spot, returns=andar_bahar_returns,
                        reveal=lambda r: min(3 + 0.5 * len(r["dealt"]), 18)),
}


def public_before_close(game, result):
    """What players may see while bets are open (Andar Bahar's joker is dealt face up first)."""
    return {"joker": result["joker"]} if game == "andar_bahar" else {}


# ---------------------------------------------------------------------------- exact RTPs (for the info panel)
def rtp_table(game) -> list[tuple[str, float]]:
    """(bet, return-to-player %) computed from the rules, shown to players in the table's info panel."""
    if game == "roulette":
        return [("Any number / split / corner / line", 36 / 37 * 100), ("Red/Black, Odd/Even, 1-18/19-36", 36 / 37 * 100),
                ("Dozens / columns", 36 / 37 * 100)]
    if game == "baccarat":
        p = _baccarat_probs()
        return [("Player 1:1", (p["player"] * 2 + p["tie"]) * 100), ("Banker 0.95:1", (p["banker"] * 1.95 + p["tie"]) * 100),
                ("Tie 8:1", p["tie"] * 9 * 100), ("Player / Banker pair 11:1", 12 / 13 * 100)]
    if game == "sicbo":
        import itertools
        rolls = list(itertools.product(range(1, 7), repeat=3))

        def rtp(spot):
            return sum(float(sicbo_returns(spot, {"dice": list(d), "total": sum(d), "triple": len(set(d)) == 1}))
                       for d in rolls) / len(rolls) * 100
        return [("Big / Small / Odd / Even", rtp("big")), ("Single number", rtp("single:1")),
                ("Total 4 or 17 (60:1)", rtp("total:4")), ("Total 10 or 11 (6:1)", rtp("total:10")),
                ("Any triple (30:1)", rtp("any_triple"))]
    if game == "andar_bahar":
        # P(Andar wins) with a single 52-card deck where Andar gets the first card
        pa = _andar_prob()
        return [("Andar 0.9:1", pa * 1.9 * 100), ("Bahar 1:1", (1 - pa) * 2 * 100)]
    return []


_BAC_CACHE: dict = {}


def _baccarat_probs():
    """Exact infinite-deck probabilities: enumerate card *values* (0 has weight 4/13, 1-9 weight 1/13 each)."""
    if _BAC_CACHE:
        return _BAC_CACHE
    w = {v: (4 if v == 0 else 1) / 13 for v in range(10)}
    out = {"player": 0.0, "banker": 0.0, "tie": 0.0}

    def finish(p, b, pr):
        out["player" if p > b else "banker" if b > p else "tie"] += pr

    for p1 in range(10):
        for b1 in range(10):
            for p2 in range(10):
                for b2 in range(10):
                    pr = w[p1] * w[b1] * w[p2] * w[b2]
                    p, b = (p1 + p2) % 10, (b1 + b2) % 10
                    if p >= 8 or b >= 8:
                        finish(p, b, pr)
                    elif p >= 6:                                  # player stands; banker draws on 0-5
                        if b <= 5:
                            for b3 in range(10):
                                finish(p, (b + b3) % 10, pr * w[b3])
                        else:
                            finish(p, b, pr)
                    else:
                        for t in range(10):
                            pp = (p + t) % 10
                            draw = (b <= 2 or (b == 3 and t != 8) or (b == 4 and 2 <= t <= 7)
                                    or (b == 5 and 4 <= t <= 7) or (b == 6 and t in (6, 7)))
                            if draw:
                                for b3 in range(10):
                                    finish(pp, (b + b3) % 10, pr * w[t] * w[b3])
                            else:
                                finish(pp, b, pr * w[t])
    _BAC_CACHE.update(out)
    return out


def _andar_prob():
    # Joker rank leaves 3 matching cards among 51. Card k (0-based) is the first match with probability
    # C(51-k-1, 2) / C(51, 3); Andar takes even k.
    total = math.comb(51, 3)
    return sum(math.comb(51 - k - 1, 2) for k in range(0, 49, 2)) / total
