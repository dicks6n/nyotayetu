"""
Arcade: the bigger catalogue of casino games (slots, scratch cards, pick games, step games, card
tables, lotto). Pure rules + maths only — money, seeds and storage live in casino/services.py.

Every game draws its outcome from the player's provably-fair floats (casino/fair.py), and pays from
a table whose return-to-player is either:
  * scaled to CASINO["HOUSE_EDGE_PERCENT"] (slots, scratch, keno, lotto, limbo, ladders, boxes, races), or
  * the game's standard published rules (roulettes, dragon tiger, war, lucky 7, craps, sic bo, video poker,
    teen patti, dice duel).
Each game reports its RTP so the page shows players exactly what they get.

Instant games implement   play(fs, p)            -> (multiplier, result)
Step games implement      start(fs, p)           -> state (secret parts stay server-side)
                          act(state, p, action, data) -> "continue" | "lost" | "won"
                          multiplier(state, p)   -> current cash-out multiplier
                          public(state, p, done) -> what the player may see
"""
from __future__ import annotations

import itertools
import math
import random
from decimal import ROUND_DOWN, Decimal
from functools import lru_cache

from django.conf import settings

from . import games as cg

D = Decimal


class Invalid(ValueError):
    pass


def target_rtp() -> float:
    return 1 - settings.CASINO["HOUSE_EDGE_PERCENT"] / 100


def fl(x, places=2) -> Decimal:
    """Round a payout DOWN (never in the player's favour by rounding)."""
    q = D(1).scaleb(-places)
    return D(repr(float(x))).quantize(q, rounding=ROUND_DOWN)


def shuffled(n, fs, take=None):
    """Fisher–Yates permutation of range(n) from fair floats (first `take` positions are enough)."""
    deck = list(range(n))
    for i in range(min(take or n, n - 1)):
        j = i + math.floor(fs[i] * (n - i))
        deck[i], deck[j] = deck[j], deck[i]
    return deck


def choice(raw, allowed, what="option"):
    if raw not in allowed:
        raise Invalid(f"Choose a valid {what}")
    return raw


def card_rank(c):          # 1 (A) .. 13 (K)
    return c % 13 + 1


REGISTRY: dict = {}


class Game:
    slug = name = icon = tag = blurb = ""
    category = "originals"
    family = "pick"
    kind = "instant"
    hue = 140
    floats = 1

    def __init__(self, **kw):
        self.__dict__.update(kw)
        REGISTRY[self.slug] = self

    # ---- overridables
    def params(self, raw: dict) -> dict:
        return {}

    def nfloats(self, p) -> int:
        return self.floats

    def rtp(self) -> float:
        return target_rtp()

    def info(self) -> dict:
        return {}

    def label(self, p) -> str:
        return ""


# ============================================================================ SLOTS
LINES_5x3 = [[1, 1, 1, 1, 1], [0, 0, 0, 0, 0], [2, 2, 2, 2, 2], [0, 1, 2, 1, 0], [2, 1, 0, 1, 2],
             [0, 0, 1, 2, 2], [2, 2, 1, 0, 0], [1, 0, 0, 0, 1], [1, 2, 2, 2, 1], [0, 1, 1, 1, 0]]
SLOT_TEMPLATES = {   # (weight, {3: x, 4: y, 5: z}) low -> high, the last one is the wild
    "low": [(10, (2, 4, 10)), (10, (2, 5, 12)), (9, (3, 6, 15)), (8, (3, 8, 20)), (7, (4, 10, 30)), (6, (6, 15, 50)),
            (4, (8, 25, 100)), (3, (12, 40, 200))],
    "medium": [(12, (2, 5, 15)), (11, (2, 6, 20)), (10, (3, 8, 25)), (8, (4, 12, 40)), (6, (6, 20, 75)),
               (4, (10, 40, 150)), (3, (20, 80, 400)), (2, (30, 150, 1000))],
    "high": [(14, (2, 4, 10)), (12, (2, 5, 15)), (10, (3, 8, 25)), (8, (5, 15, 60)), (5, (8, 30, 120)),
             (3, (15, 60, 300)), (2, (30, 150, 800)), (2, (50, 300, 2500))],
}


class Slot(Game):
    category, family = "slots", "slot"
    reels, rows = 5, 3
    lines = LINES_5x3
    volatility = "medium"

    def __init__(self, symbols, **kw):
        super().__init__(**kw)
        tpl = self.template if hasattr(self, "template") else SLOT_TEMPLATES[self.volatility]
        self.symbols = symbols
        self.weights = [w for w, _ in tpl]
        self.raw_pays = [dict(zip((3, 4, 5), pays)) for _, pays in tpl]
        self.floats = self.reels
        rng = random.Random(f"strip:{self.slug}")
        self.strips = []
        for r in range(self.reels):
            strip = [i for i, w in enumerate(self.weights) for _ in range(w)]
            rng.shuffle(strip)
            self.strips.append(strip)

    @property
    def wild(self):
        return len(self.symbols) - 1

    def _line(self, seq, pays):
        """(pay, symbol index, count) for one line read left to right; wilds substitute."""
        n, wild = len(seq), self.wild
        first = next((s for s in seq if s != wild), None)
        best = (0, None, 0)
        if first is not None:
            c = 0
            while c < n and seq[c] in (first, wild):
                c += 1
            best = max(best, (pays[first].get(c, 0), first, c), key=lambda t: t[0])
        w = 0
        while w < n and seq[w] == wild:
            w += 1
        return max(best, (pays[wild].get(w, 0), wild, w), key=lambda t: t[0])

    def _expected(self, pays):
        probs = [w / sum(self.weights) for w in self.weights]
        total = 0.0
        for seq in itertools.product(range(len(self.weights)), repeat=self.reels):
            pay = self._line(seq, pays)[0]
            if pay:
                pr = 1.0
                for s in seq:
                    pr *= probs[s]
                total += pr * pay
        return total

    @property
    @lru_cache(maxsize=None)
    def pays(self):
        """Pay table (multiples of the line bet) scaled so every line returns the target RTP."""
        scale = target_rtp() / self._expected(self.raw_pays)
        return [{k: float(fl(v * scale)) for k, v in row.items()} for row in self.raw_pays]

    def rtp(self):
        return self._expected(self.pays)

    def play(self, fs, p):
        stops = [math.floor(f * len(self.strips[r])) for r, f in enumerate(fs)]
        grid = [[self.strips[r][(stops[r] + row - (self.rows // 2)) % len(self.strips[r])] for r in range(self.reels)]
                for row in range(self.rows)]
        wins, total = [], 0.0
        for i, line in enumerate(self.lines):
            seq = [grid[row][r] for r, row in enumerate(line)]
            pay, sym, count = self._line(seq, self.pays)
            if pay:
                wins.append({"line": i, "symbol": sym, "count": count, "pay": pay})
                total += pay
        mult = fl(total / len(self.lines), 4)
        return mult, {"grid": grid, "wins": wins}

    def info(self):
        return {"symbols": self.symbols, "reels": self.reels, "rows": self.rows, "lines": self.lines,
                "pays": [{str(k): v for k, v in row.items()} for row in self.pays], "wild": self.wild,
                "volatility": self.volatility}


class ClassicSlot(Slot):
    reels, rows = 3, 1
    lines = [[0, 0, 0]]
    template = [(8, (5,)), (7, (8,)), (6, (12,)), (5, (18,)), (4, (30,)), (3, (60,)), (2, (150,)), (1, (750,))]

    def __init__(self, symbols, **kw):
        self.template = [(w, pays) for w, pays in self.template]
        super().__init__(symbols, **kw)
        self.raw_pays = [{3: pays[0]} for _, pays in self.template]
        self.raw_pays[0] = {1: 1, 2: 3, 3: 5}          # cherries pay from the left: one, two or three


# ============================================================================ SCRATCH CARDS
class Scratch(Game):
    category, family, floats = "lotto", "scratch", 12

    def __init__(self, symbols, tiers, **kw):
        super().__init__(**kw)
        self.symbols = symbols                     # one symbol per prize tier (same order)
        weight = sum(m * p for m, p in tiers)
        k = target_rtp() / weight                  # scale the win probabilities to hit the RTP exactly
        self.tiers = [(m, p * k) for m, p in tiers]
        assert sum(p for _, p in self.tiers) < 1

    def play(self, fs, p):
        u, acc, tier = fs[0], 0.0, None
        for i, (m, pr) in enumerate(self.tiers):
            acc += pr
            if u < acc:
                tier = i
                break
        rng = random.Random(int(fs[1] * 2 ** 52))        # layout only; the prize is already decided above
        others = [i for i in range(len(self.symbols)) if i != tier]
        cells = [tier] * 3 if tier is not None else []
        pool = [i for i in others for _ in range(2)]       # every other symbol at most twice: no false triple
        rng.shuffle(pool)
        cells += pool[:9 - len(cells)]
        rng.shuffle(cells)
        mult = D(str(self.tiers[tier][0])) if tier is not None else D(0)
        return mult, {"cells": cells, "tier": tier}

    def info(self):
        return {"symbols": self.symbols, "prizes": [m for m, _ in self.tiers],
                "odds": [round(1 / p) for _, p in self.tiers]}


# ============================================================================ ORIGINALS (instant)
class Limbo(Game):
    family = "limbo"

    def params(self, raw):
        try:
            t = fl(float(raw.get("target", 2)))
        except (TypeError, ValueError):
            raise Invalid("Enter a target multiplier")
        if not D("1.01") <= t <= D(10000):
            raise Invalid("Target must be between 1.01x and 10,000x")
        return {"target": str(t)}

    def play(self, fs, p):
        res = max(1.0, math.floor(target_rtp() / (1 - fs[0]) * 100) / 100)
        res = min(res, 1_000_000)
        t = D(p["target"])
        return (t if D(repr(res)) >= t else D(0)), {"result": res}

    def info(self):
        return {"rtp": target_rtp()}


class CoinFlip(Game):
    def params(self, raw):
        return {"side": choice(raw.get("side"), ("heads", "tails"), "side")}

    def play(self, fs, p):
        side = "heads" if fs[0] < 0.5 else "tails"
        return (fl(2 * target_rtp()) if side == p["side"] else D(0)), {"side": side}

    def info(self):
        x = float(fl(2 * target_rtp()))
        return {"groups": [{"key": "side", "options": [["heads", "🪙 Heads", f"{x}x"], ["tails", "🦅 Tails", f"{x}x"]]}]}


class RockPaperScissors(Game):
    BEATS = {"rock": "scissors", "paper": "rock", "scissors": "paper"}

    def params(self, raw):
        return {"hand": choice(raw.get("hand"), tuple(self.BEATS), "hand")}

    def win(self):
        return fl(3 * target_rtp() - 1)            # win x, tie 1 (stake back): (x + 1) / 3 = RTP

    def play(self, fs, p):
        house = ("rock", "paper", "scissors")[math.floor(fs[0] * 3)]
        if house == p["hand"]:
            return D(1), {"house": house, "outcome": "tie"}
        won = self.BEATS[p["hand"]] == house
        return (self.win() if won else D(0)), {"house": house, "outcome": "win" if won else "lose"}

    def info(self):
        x = float(self.win())
        return {"groups": [{"key": "hand", "options": [["rock", "✊ Rock", f"{x}x"], ["paper", "✋ Paper", f"{x}x"],
                                                        ["scissors", "✌️ Scissors", f"{x}x"]]}], "note": "A draw returns your stake."}


class LuckyNumber(Game):
    def params(self, raw):
        try:
            n = int(raw.get("number"))
        except (TypeError, ValueError):
            raise Invalid("Pick a number from 0 to 9")
        if not 0 <= n <= 9:
            raise Invalid("Pick a number from 0 to 9")
        return {"number": n}

    def play(self, fs, p):
        n = math.floor(fs[0] * 10)
        return (fl(10 * target_rtp()) if n == p["number"] else D(0)), {"number": n}

    def info(self):
        x = float(fl(10 * target_rtp()))
        return {"groups": [{"key": "number", "options": [[str(i), str(i), f"{x}x"] for i in range(10)]}]}


class MysteryBox(Game):
    TABLES = {"low": [(0.5, 30), (1, 30), (1.5, 20), (2, 12), (3, 6), (5, 2)],
              "medium": [(0, 40), (0.5, 15), (1, 15), (2, 13), (3, 8), (5, 6), (10, 2), (25, 1)],
              "high": [(0, 70), (1, 10), (2, 8), (5, 6), (10, 3.5), (25, 1.5), (100, 0.8), (500, 0.2)]}

    @lru_cache(maxsize=None)
    def table(self, risk):
        rows = self.TABLES[risk]
        w = sum(x for _, x in rows)
        k = target_rtp() / sum(m * x / w for m, x in rows)
        return [(float(fl(m * k)), x / w) for m, x in rows]

    def params(self, raw):
        return {"risk": choice(raw.get("risk", "medium"), tuple(self.TABLES), "risk"),
                "box": choice(str(raw.get("box", "1")), ("1", "2", "3"), "box")}

    def rtp(self):
        return min(sum(m * w for m, w in self.table(r)) for r in self.TABLES)

    def play(self, fs, p):
        acc = 0.0
        for m, w in self.table(p["risk"]):
            acc += w
            if fs[0] < acc:
                return D(repr(m)), {"prize": m}
        m = self.table(p["risk"])[-1][0]
        return D(repr(m)), {"prize": m}

    def info(self):
        return {"groups": [{"key": "risk", "options": [[r, r.title(), ""] for r in self.TABLES]},
                           {"key": "box", "options": [["1", "🎁", "Box 1"], ["2", "🧰", "Box 2"], ["3", "💼", "Box 3"]]}],
                "tables": {r: self.table(r) for r in self.TABLES}}


# ============================================================================ STEP GAMES
class Ladder(Game):
    """Tower / Chicken Cross / Penalty Kicks: survive each step; multiplier = RTP / P(survive all steps so far)."""
    kind, family = "steps", "ladder"

    def mult_at(self, p, k):
        return D(1) if k == 0 else fl(target_rtp() / self.survive(p) ** k)

    def multiplier(self, state, p):
        return self.mult_at(p, state["step"])

    def table(self, p):
        return [str(self.mult_at(p, k)) for k in range(1, self.steps(p) + 1)]


class Tower(Ladder):
    MODES = {"easy": (4, 1), "medium": (3, 1), "hard": (2, 1), "expert": (3, 2)}
    LEVELS = 8
    floats = 16

    def params(self, raw):
        return {"mode": choice(raw.get("mode", "medium"), tuple(self.MODES), "difficulty")}

    def steps(self, p):
        return self.LEVELS

    def survive(self, p):
        cols, bombs = self.MODES[p["mode"]]
        return (cols - bombs) / cols

    def start(self, fs, p):
        cols, bombs = self.MODES[p["mode"]]
        rows = [sorted(shuffled(cols, fs[2 * i:2 * i + 2], take=bombs)[:bombs]) for i in range(self.LEVELS)]
        return {"bombs": rows, "picks": [], "step": 0}

    def act(self, state, p, action, data):
        cols, _ = self.MODES[p["mode"]]
        col = int(data.get("col", -1))
        if not 0 <= col < cols:
            raise Invalid("Pick a tile on the next floor")
        state["picks"].append(col)
        if col in state["bombs"][state["step"]]:
            return "lost"
        state["step"] += 1
        return "won" if state["step"] == self.LEVELS else "continue"

    def public(self, state, p, done):
        n = len(state["picks"])
        return {"picks": state["picks"], "step": state["step"],
                "bombs": state["bombs"] if done else state["bombs"][:n]}

    def info(self):
        return {"groups": [{"key": "mode", "options": [[m, m.title(), f"{c - b}/{c} safe"] for m, (c, b) in self.MODES.items()]}],
                "tables": {m: self.table({"mode": m}) for m in self.MODES}, "cols": {m: c for m, (c, _) in self.MODES.items()},
                "levels": self.LEVELS}


class ChickenCross(Ladder):
    MODES = {"easy": 0.96, "medium": 0.88, "hard": 0.8, "daredevil": 0.6}
    LANES = 15
    floats = 15

    def params(self, raw):
        return {"mode": choice(raw.get("mode", "medium"), tuple(self.MODES), "difficulty")}

    def steps(self, p):
        return self.LANES

    def survive(self, p):
        return self.MODES[p["mode"]]

    def start(self, fs, p):
        return {"deadly": [i for i, f in enumerate(fs) if f >= self.MODES[p["mode"]]], "step": 0}

    def act(self, state, p, action, data):
        if state["step"] in state["deadly"]:
            state["hit"] = state["step"]
            return "lost"
        state["step"] += 1
        return "won" if state["step"] == self.LANES else "continue"

    def public(self, state, p, done):
        return {"step": state["step"], "hit": state.get("hit"), "deadly": state["deadly"] if done else []}

    def info(self):
        return {"groups": [{"key": "mode", "options": [[m, m.title(), f"{round((1 - s) * 100)}% per lane"] for m, s in self.MODES.items()]}],
                "tables": {m: self.table({"mode": m}) for m in self.MODES}, "lanes": self.LANES}


class PenaltyKicks(Ladder):
    ZONES, KICKS = 5, 5
    floats = 5

    def steps(self, p):
        return self.KICKS

    def survive(self, p):
        return (self.ZONES - 1) / self.ZONES

    def start(self, fs, p):
        return {"keeper": [math.floor(f * self.ZONES) for f in fs], "shots": [], "step": 0}

    def act(self, state, p, action, data):
        zone = int(data.get("zone", -1))
        if not 0 <= zone < self.ZONES:
            raise Invalid("Aim for one of the five spots")
        state["shots"].append(zone)
        if state["keeper"][state["step"]] == zone:
            return "lost"
        state["step"] += 1
        return "won" if state["step"] == self.KICKS else "continue"

    def public(self, state, p, done):
        n = len(state["shots"])
        return {"shots": state["shots"], "step": state["step"], "keeper": state["keeper"][:n]}

    def info(self):
        return {"table": self.table({}), "zones": self.ZONES}


class HiLo(Game):
    kind, family, floats = "steps", "hilo", 52

    def start(self, fs, p):
        return {"cards": cg.cards_from(fs), "i": 0, "factor": 1.0, "guesses": [], "step": 0}

    @staticmethod
    def chance(rank, guess):
        return (14 - rank) / 13 if guess == "higher" else rank / 13

    def act(self, state, p, action, data):
        if state["i"] >= 51:
            raise Invalid("No cards left — cash out")
        cur = card_rank(state["cards"][state["i"]])
        state["i"] += 1
        nxt = card_rank(state["cards"][state["i"]])
        if action == "skip":
            state["guesses"].append("skip")
            return "continue"
        if action not in ("higher", "lower"):
            raise Invalid("Guess higher or lower")
        ok = nxt >= cur if action == "higher" else nxt <= cur
        state["guesses"].append(action)
        if not ok:
            return "lost"
        state["factor"] /= self.chance(cur, action)
        state["step"] += 1
        return "continue"

    def multiplier(self, state, p):
        return D(1) if state["step"] == 0 else fl(target_rtp() * state["factor"])

    def public(self, state, p, done):
        shown = state["cards"][:state["i"] + 1]
        cur = card_rank(shown[-1])
        nxt = {g: str(fl(target_rtp() * state["factor"] / self.chance(cur, g))) for g in ("higher", "lower")}
        return {"cards": shown, "guesses": state["guesses"], "step": state["step"],
                "chance": {g: round(self.chance(cur, g) * 100, 1) for g in ("higher", "lower")}, "next": nxt}


class VideoPoker(Game):
    """Jacks or Better, 8/5 pay table (97.3% with perfect strategy)."""
    category, kind, family, floats = "table", "steps", "poker", 10
    PAYS = [("Royal flush", 800), ("Straight flush", 50), ("Four of a kind", 25), ("Full house", 8), ("Flush", 5),
            ("Straight", 4), ("Three of a kind", 3), ("Two pair", 2), ("Jacks or better", 1)]

    def rtp(self):
        return 0.973

    def start(self, fs, p):
        deck = shuffled(52, fs, take=10)
        return {"deck": deck[:10], "hand": deck[:5], "held": None, "hand_name": None, "step": 0}

    @classmethod
    def evaluate(cls, hand):
        vals = sorted((14 if c % 13 == 0 else c % 13 + 1) for c in hand)
        counts = sorted((vals.count(v), v) for v in set(vals))[::-1]
        flush = len({c // 13 for c in hand}) == 1
        straight = len(set(vals)) == 5 and (vals[4] - vals[0] == 4 or vals == [2, 3, 4, 5, 14])
        if straight and flush:
            return ("Royal flush", 800) if vals[0] == 10 else ("Straight flush", 50)
        if counts[0][0] == 4:
            return "Four of a kind", 25
        if counts[0][0] == 3 and counts[1][0] == 2:
            return "Full house", 8
        if flush:
            return "Flush", 5
        if straight:
            return "Straight", 4
        if counts[0][0] == 3:
            return "Three of a kind", 3
        if counts[0][0] == 2 and counts[1][0] == 2:
            return "Two pair", 2
        if counts[0][0] == 2 and counts[0][1] >= 11:
            return "Jacks or better", 1
        return None, 0

    def act(self, state, p, action, data):
        held = data.get("held") or []
        if not isinstance(held, list) or any(not isinstance(i, int) or not 0 <= i < 5 for i in held):
            raise Invalid("Choose which cards to hold")
        nxt = iter(state["deck"][5:])
        state["hand"] = [c if i in held else next(nxt) for i, c in enumerate(state["hand"])]
        state["held"] = sorted(set(held))
        name, pay = self.evaluate(state["hand"])
        state["hand_name"], state["pay"] = name, pay
        return "won" if pay else "lost"

    def multiplier(self, state, p):
        return D(state.get("pay", 0))

    def public(self, state, p, done):
        return {"hand": state["hand"], "held": state["held"], "hand_name": state["hand_name"],
                "hint": self.evaluate(state["hand"])[0] if not done else None}

    def info(self):
        return {"pays": self.PAYS}


# ============================================================================ CARD TABLES (instant)
class DragonTiger(Game):
    category, floats = "table", 2

    def params(self, raw):
        return {"bet": choice(raw.get("bet"), ("dragon", "tiger", "tie"), "bet")}

    def rtp(self):
        return (6 / 13) * 2 + (1 / 13) * 0.5          # dragon/tiger bets: 96.15% (tie bet: 92.3%)

    def play(self, fs, p):
        d, t = cg.cards_from(fs)
        rd, rt = card_rank(d), card_rank(t)
        w = "dragon" if rd > rt else "tiger" if rt > rd else "tie"
        if p["bet"] == "tie":
            m = D(12) if w == "tie" else D(0)
        else:
            m = D(2) if w == p["bet"] else (D("0.5") if w == "tie" else D(0))
        return m, {"dragon": d, "tiger": t, "winner": w}

    def info(self):
        return {"groups": [{"key": "bet", "options": [["dragon", "🐉 Dragon", "1:1"], ["tie", "Tie", "11:1"], ["tiger", "🐯 Tiger", "1:1"]]}],
                "note": "Highest card wins (A low, K high). On a tie, Dragon and Tiger bets return half."}


class CasinoWar(Game):
    category, floats = "table", 2

    def rtp(self):
        return (6 / 13) * 2 + (1 / 13) * 0.5

    def play(self, fs, p):
        you, dealer = cg.cards_from(fs)
        high = lambda c: 14 if card_rank(c) == 1 else card_rank(c)                 # aces high
        a, b = high(you), high(dealer)
        out = "win" if a > b else "lose" if b > a else "war"
        return {"win": D(2), "lose": D(0), "war": D("0.5")}[out], {"you": you, "dealer": dealer, "outcome": out}

    def info(self):
        return {"groups": [], "note": "Higher card wins 1:1 (aces high). A tie surrenders half your stake."}


class LuckySeven(Game):
    category, floats = "table", 1

    def params(self, raw):
        return {"bet": choice(raw.get("bet"), ("under", "seven", "over"), "bet")}

    def rtp(self):
        return 12 / 13

    def play(self, fs, p):
        c = cg.cards_from(fs)[0]
        r = card_rank(c)
        side = "under" if r < 7 else "over" if r > 7 else "seven"
        m = (D(12) if side == "seven" else D(2)) if side == p["bet"] else D(0)
        return m, {"card": c, "side": side}

    def info(self):
        return {"groups": [{"key": "bet", "options": [["under", "A – 6", "1:1"], ["seven", "Lucky 7", "11:1"], ["over", "8 – K", "1:1"]]}]}


class TeenPatti(Game):
    category, floats = "table", 6
    WIN = D("1.95")

    def rtp(self):
        return 0.975

    @staticmethod
    def rank(hand):
        vals = sorted((14 if c % 13 == 0 else c % 13 + 1 for c in hand), reverse=True)
        flush = len({c // 13 for c in hand}) == 1
        seq = None
        if vals == [14, 3, 2]:
            seq = 13.5                                  # A-2-3: second-best sequence
        elif vals[0] - vals[1] == 1 and vals[1] - vals[2] == 1:
            seq = vals[0]
        if vals[0] == vals[2]:
            return (6, vals[0])
        if seq and flush:
            return (5, seq)
        if seq:
            return (4, seq)
        if flush:
            return (3, *vals)
        if vals[0] == vals[1] or vals[1] == vals[2]:
            pair = vals[1]
            kicker = vals[2] if vals[0] == vals[1] else vals[0]
            return (2, pair, kicker)
        return (1, *vals)

    NAMES = {6: "Trail", 5: "Pure sequence", 4: "Sequence", 3: "Colour", 2: "Pair", 1: "High card"}

    def play(self, fs, p):
        deck = shuffled(52, fs, take=6)
        you, dealer = deck[:3], deck[3:6]
        a, b = self.rank(you), self.rank(dealer)
        out = "win" if a > b else "lose" if b > a else "tie"
        m = {"win": self.WIN, "lose": D(0), "tie": D(1)}[out]
        return m, {"you": you, "dealer": dealer, "outcome": out, "you_hand": self.NAMES[a[0]], "dealer_hand": self.NAMES[b[0]]}

    def info(self):
        return {"groups": [], "note": "Your three cards against the dealer's. Win pays 0.95:1, a tie returns your stake. "
                                      "Trail > pure sequence > sequence > colour > pair > high card."}


# ============================================================================ DICE
def die(f):
    return math.floor(f * 6) + 1


class DiceDuel(Game):
    category, floats = "dice", 4
    WIN = D("1.95")

    def params(self, raw):
        return {"side": choice(raw.get("side", "you"), ("you", "house"), "side")}

    def rtp(self):
        tie = sum(min(s - 1, 13 - s) ** 2 for s in range(2, 13)) / 1296
        return (1 - tie) / 2 * 1.95 + tie

    def play(self, fs, p):
        you, house = [die(f) for f in fs[:2]], [die(f) for f in fs[2:4]]
        a, b = sum(you), sum(house)
        w = "you" if a > b else "house" if b > a else "tie"
        m = D(1) if w == "tie" else (self.WIN if w == p["side"] else D(0))
        return m, {"you": you, "house": house, "winner": w}

    def info(self):
        return {"groups": [{"key": "side", "options": [["you", "🙋 You win", "0.95:1"], ["house", "🏠 House wins", "0.95:1"]]}],
                "note": "Two dice each; the higher total wins. A tie returns your stake."}


class Craps(Game):
    category, floats = "dice", 200

    def params(self, raw):
        return {"bet": choice(raw.get("bet", "pass"), ("pass", "dont", "field"), "bet")}

    def rtp(self):
        return 0.9859

    def play(self, fs, p):
        rolls = [(die(fs[i]), die(fs[i + 1])) for i in range(0, len(fs) - 1, 2)]
        first = sum(rolls[0])
        if p["bet"] == "field":
            m = D(3) if first == 2 else D(4) if first == 12 else D(2) if first in (3, 4, 9, 10, 11) else D(0)
            return m, {"rolls": rolls[:1], "point": None}
        point, used = None, 1
        if first in (7, 11):
            res = "natural"
        elif first in (2, 3, 12):
            res = "craps"
        else:
            point, res = first, None
            for used, r in enumerate(rolls[1:], start=2):
                if sum(r) == point:
                    res = "point"
                    break
                if sum(r) == 7:
                    res = "seven"
                    break
            else:
                return D(1), {"rolls": rolls, "point": point, "result": "unresolved"}   # practically never
        pass_wins = res in ("natural", "point")
        if p["bet"] == "pass":
            m = D(2) if pass_wins else D(0)
        else:
            m = D(1) if (res == "craps" and first == 12) else (D(0) if pass_wins else D(2))
        return m, {"rolls": rolls[:used], "point": point, "result": res}

    def info(self):
        return {"groups": [{"key": "bet", "options": [["pass", "Pass line", "1:1"], ["dont", "Don't pass", "1:1"], ["field", "Field", "1:1 · 2:1 · 3:1"]]}],
                "note": "Pass: 7/11 wins, 2/3/12 loses, otherwise roll the point again before a 7. "
                        "Don't pass is the opposite (12 pushes). Field is one roll: 2 pays 2:1, 12 pays 3:1."}


# ============================================================================ CHIP GAMES (roulettes, sic bo)
class ChipGame(Game):
    """Many bets at once: params.chips = {spot: amount}; the stake is their sum."""
    family = "chips"

    def spot(self, raw):
        raise NotImplementedError

    def chips(self, raw):
        chips = raw.get("chips") or {}
        if not isinstance(chips, dict) or not chips:
            raise Invalid("Place at least one chip")
        out = {}
        for k, v in chips.items():
            try:
                amt = D(str(v)).quantize(D("0.01"))
            except Exception:
                raise Invalid("Invalid chip")
            if amt <= 0:
                continue
            out[self.spot(str(k))] = out.get(self.spot(str(k)), D(0)) + amt
        if not out or len(out) > 60:
            raise Invalid("Place between 1 and 60 bets")
        return out

    def params(self, raw):
        return {"chips": {k: str(v) for k, v in self.chips(raw).items()}}

    def settle(self, p, outcome):
        stake = sum(D(v) for v in p["chips"].values())
        ret = sum(D(v) * self.returns(k, outcome) for k, v in p["chips"].items())
        return (ret / stake).quantize(D("0.0001"), rounding=ROUND_DOWN), ret


class MiniRoulette(ChipGame):
    """13 pockets (0-12). Straight 11:1, even-money bets lose on 0."""
    category, floats = "table", 1
    RED = {1, 3, 5, 7, 9, 11}

    def rtp(self):
        return 12 / 13

    def spot(self, raw):
        if raw in ("red", "black", "odd", "even", "low", "high"):
            return raw
        if raw.startswith("n:") and raw[2:].isdigit() and 0 <= int(raw[2:]) <= 12:
            return raw
        raise Invalid(f"Unknown bet {raw}")

    def returns(self, spot, n):
        if spot.startswith("n:"):
            return D(12) if int(spot[2:]) == n else D(0)
        if n == 0:
            return D(0)
        win = {"red": n in self.RED, "black": n not in self.RED, "odd": n % 2 == 1, "even": n % 2 == 0,
               "low": n <= 6, "high": n >= 7}[spot]
        return D(2) if win else D(0)

    def play(self, fs, p):
        n = math.floor(fs[0] * 13)
        m, ret = self.settle(p, n)
        return m, {"number": n, "color": "green" if n == 0 else "red" if n in self.RED else "black", "returned": str(ret)}

    def info(self):
        return {"layout": "mini", "red": sorted(self.RED)}


class AmericanRoulette(ChipGame):
    """Double zero (pocket 37 = '00'). Every bet returns 36/38 = 94.74%."""
    category, floats = "table", 1
    WHEEL = [0, 28, 9, 26, 30, 11, 7, 20, 32, 17, 5, 22, 34, 15, 3, 24, 36, 13, 1, 37, 27, 10, 25, 29, 12, 8, 19, 31, 18,
             6, 21, 33, 16, 4, 23, 35, 14, 2]

    def rtp(self):
        return 36 / 38

    def spot(self, raw):
        if raw in ("red", "black", "odd", "even", "low", "high"):
            return raw
        kind, _, val = raw.partition(":")
        if kind in ("dozen", "column") and val in ("1", "2", "3"):
            return raw
        if kind == "n" and val.isdigit() and 0 <= int(val) <= 37:
            return raw
        raise Invalid(f"Unknown bet {raw}")

    def returns(self, spot, n):
        if spot.startswith("n:"):
            return D(36) if int(spot[2:]) == n else D(0)
        if n in (0, 37):
            return D(0)
        kind, _, val = spot.partition(":")
        if kind == "dozen":
            return D(3) if (n - 1) // 12 + 1 == int(val) else D(0)
        if kind == "column":
            return D(3) if (n - 1) % 3 + 1 == int(val) else D(0)
        win = {"red": n in cg.ROULETTE_RED, "black": n not in cg.ROULETTE_RED, "odd": n % 2 == 1, "even": n % 2 == 0,
               "low": n <= 18, "high": n >= 19}[kind]
        return D(2) if win else D(0)

    def play(self, fs, p):
        n = math.floor(fs[0] * 38)
        m, ret = self.settle(p, n)
        return m, {"number": n, "label": "00" if n == 37 else str(n), "returned": str(ret),
                   "color": "green" if n in (0, 37) else "red" if n in cg.ROULETTE_RED else "black"}

    def info(self):
        return {"layout": "american", "red": sorted(cg.ROULETTE_RED)}


class SicBoInstant(ChipGame):
    category, floats = "dice", 3

    def rtp(self):
        return 0.9722

    def spot(self, raw):
        from livecasino import games as lg
        try:
            return lg.sicbo_spot(raw)
        except ValueError as exc:
            raise Invalid(str(exc))

    def returns(self, spot, r):
        from livecasino import games as lg
        return lg.sicbo_returns(spot, r)

    def play(self, fs, p):
        from livecasino import games as lg
        r = lg.sicbo_draw(fs)
        m, ret = self.settle(p, r)
        return m, {**r, "returned": str(ret)}

    def info(self):
        from livecasino import games as lg
        return {"layout": "sicbo", "total_pays": lg.TOTAL_PAYS}


# ============================================================================ LOTTO & KENO
def hyper(N, D_, n, h):
    return math.comb(n, h) * math.comb(N - n, D_ - h) / math.comb(N, D_)


class Keno(Game):
    category, family = "lotto", "keno"
    N, DRAWN, MAX_PICKS = 40, 10, 10

    @lru_cache(maxsize=None)
    def table(self, n):
        """Multiplier for each number of hits when you pick n numbers (scaled to the target RTP)."""
        P = [hyper(self.N, self.DRAWN, n, h) for h in range(n + 1)]
        hmin = max(1, math.ceil(n * 0.4))
        shape = [0.0] * (n + 1)
        for h in range(hmin, n + 1):
            tail = sum(P[h:])
            shape[h] = min(1 / tail, 20000)
        k = target_rtp() / sum(P[h] * shape[h] for h in range(n + 1))
        return [float(fl(k * s)) for s in shape]

    def rtp(self):
        return min(sum(hyper(self.N, self.DRAWN, n, h) * m for h, m in enumerate(self.table(n)))
                   for n in range(1, self.MAX_PICKS + 1))

    def nfloats(self, p):
        return self.DRAWN

    def params(self, raw):
        picks = raw.get("picks") or []
        try:
            picks = sorted({int(x) for x in picks})
        except (TypeError, ValueError):
            raise Invalid("Pick your numbers")
        if not 1 <= len(picks) <= self.MAX_PICKS or picks[0] < 1 or picks[-1] > self.N:
            raise Invalid(f"Pick 1 to {self.MAX_PICKS} numbers between 1 and {self.N}")
        return {"picks": picks}

    def play(self, fs, p):
        drawn = sorted(x + 1 for x in shuffled(self.N, fs, take=self.DRAWN)[:self.DRAWN])
        hits = sorted(set(drawn) & set(p["picks"]))
        return D(repr(self.table(len(p["picks"]))[len(hits)])), {"drawn": drawn, "hits": hits}

    def info(self):
        return {"n": self.N, "drawn": self.DRAWN, "max": self.MAX_PICKS,
                "tables": {str(n): self.table(n) for n in range(1, self.MAX_PICKS + 1)}}


class Lotto(Keno):
    N, DRAWN, MAX_PICKS = 49, 6, 6


# ============================================================================ RACING
class Race(Game):
    category, family = "racing", "race"

    def __init__(self, runners, probs, **kw):
        super().__init__(**kw)
        self.runners, self.probs = runners, probs
        self.floats = 1 + len(runners)

    def odds(self):
        return [float(fl(target_rtp() / p)) for p in self.probs]

    def rtp(self):
        return min(o * p for o, p in zip(self.odds(), self.probs))

    def params(self, raw):
        try:
            i = int(raw.get("runner"))
        except (TypeError, ValueError):
            raise Invalid("Pick a runner")
        if not 0 <= i < len(self.runners):
            raise Invalid("Pick a runner")
        return {"runner": i}

    def play(self, fs, p):
        acc, win = 0.0, len(self.probs) - 1
        for i, pr in enumerate(self.probs):
            acc += pr
            if fs[0] < acc:
                win = i
                break
        rest = [i for i in range(len(self.runners)) if i != win]
        order = [win] + [rest[j] for j in shuffled(len(rest), fs[1:])]
        m = D(repr(self.odds()[win])) if win == p["runner"] else D(0)
        return m, {"winner": win, "order": order}

    def info(self):
        return {"runners": self.runners, "odds": self.odds()}


# ============================================================================ the catalogue
def _slots():
    S = [
        ("safari-riches", "Safari Riches", "🦁", "medium", ["🦓", "🦒", "🐃", "🦏", "🐆", "🐘", "🦁", "🌍"], 30),
        ("victoria-falls", "Victoria Falls", "🌈", "high", ["💧", "🪨", "🛶", "🐊", "🦛", "🌅", "🌈", "🌊"], 200),
        ("copper-rush", "Copper Rush", "⛏️", "high", ["🪨", "⛏️", "🔦", "🪙", "💰", "🏆", "👑", "🔶"], 25),
        ("zambezi-gold", "Zambezi Gold", "🦅", "medium", ["🐟", "🦩", "🛶", "🐊", "🌅", "🪙", "💰", "🦅"], 45),
        ("lucky-sevens", "Lucky Sevens", "7️⃣", "low", ["🍒", "🍋", "🍊", "🍇", "🔔", "⭐", "7️⃣", "💎"], 0),
        ("fruit-party", "Fruit Party", "🍉", "low", ["🍌", "🍓", "🍉", "🍍", "🥭", "🍒", "🍇", "🎉"], 320),
        ("diamond-mine", "Diamond Mine", "💎", "high", ["🔹", "🔸", "💠", "💍", "👑", "💎", "🏆", "🌟"], 200),
        ("kafue-wilds", "Kafue Wilds", "🐘", "medium", ["🦌", "🐗", "🦓", "🐃", "🐆", "🐘", "🦁", "🌳"], 120),
        ("lusaka-nights", "Lusaka Nights", "🌃", "medium", ["🎵", "🍸", "🎷", "🎤", "💃", "🎰", "💰", "🌃"], 280),
        ("savannah-sunset", "Savannah Sunset", "🌅", "low", ["🌾", "🦗", "🦜", "🦓", "🦒", "🐘", "🌳", "🌅"], 30),
    ]
    for slug, name, icon, vol, symbols, hue in S:
        Slot(symbols, slug=slug, name=name, icon=icon, volatility=vol, hue=hue,
             tag={"low": "Low volatility", "medium": "Medium volatility", "high": "High volatility"}[vol],
             blurb=f"5 reels · 10 lines · {symbols[-1]} is wild")
    ClassicSlot(["🍒", "🍋", "🍊", "🍇", "🔔", "⭐", "7️⃣", "💎"], slug="classic-777", name="Classic 777", icon="🎰",
                tag="3 reels · 1 line", blurb="The old-school one-armed bandit. Cherries always pay; 💎 is wild.", hue=0)


_slots()
Scratch(["💵", "💰", "🪙", "💎", "👑", "🏆", "🌟", "🚀"],
        [(1, .12), (2, .06), (5, .025), (10, .012), (20, .005), (50, .002), (100, .0008), (500, .0002)],
        slug="lucky-scratch", name="Lucky Scratch", icon="🎟️", tag="Up to 500x", hue=30,
        blurb="Match three of the same prize to win it.")
Scratch(["🦓", "🦒", "🐃", "🦏", "🐆", "🐘", "🦁", "🦅"],
        [(1, .1), (3, .05), (5, .03), (10, .015), (25, .006), (50, .003), (200, .0008), (1000, .0002)],
        slug="big-five-scratch", name="Big Five Scratch", icon="🦏", tag="Up to 1,000x", hue=120,
        blurb="Find three matching animals — the lion and the eagle pay the most.")
Scratch(["🔸", "🔹", "🟠", "🟢", "💠", "💍", "👑", "💎"],
        [(2, .15), (3, .06), (5, .03), (8, .015), (15, .008), (40, .002), (150, .0006), (2500, .00004)],
        slug="copper-scratch", name="Copper Scratch", icon="🪙", tag="Up to 2,500x", hue=20,
        blurb="A high-volatility card from the Copperbelt.")

Limbo(slug="limbo", name="Limbo", icon="🚀", tag="Up to 10,000x", blurb="Pick a target multiplier. If the rocket flies higher, you win it.", hue=260)
CoinFlip(slug="coin-flip", name="Coin Flip", icon="🪙", tag="Heads or tails", blurb="Call it — heads or the eagle.", hue=40)
RockPaperScissors(slug="rock-paper-scissors", name="Rock Paper Scissors", icon="✊", tag="Beat the house",
                  blurb="The playground classic. A draw gives your stake back.", hue=200)
LuckyNumber(slug="lucky-number", name="Lucky Number", icon="🔢", tag="9.6x", blurb="Pick one number from 0 to 9.", hue=300)
MysteryBox(slug="mystery-box", name="Mystery Box", icon="🎁", tag="Up to 500x", blurb="Choose a box and a risk level — what's inside?", hue=330)
Tower(slug="tower", name="Tower", icon="🗼", tag="8 floors", blurb="Climb floor by floor, avoid the traps, cash out any time.", hue=180)
ChickenCross(slug="chicken-cross", name="Chicken Cross", icon="🐔", tag="15 lanes", blurb="Help the chicken cross the road — every lane raises the multiplier.", hue=50)
PenaltyKicks(slug="penalty-kicks", name="Penalty Kicks", icon="⚽", tag="Beat the keeper", blurb="Five kicks. Pick a corner, score, and the multiplier grows.", hue=100)
HiLo(slug="hi-lo", name="Hi-Lo", icon="🃏", tag="Higher or lower", blurb="Guess whether the next card is higher or lower — or skip it.", hue=0)
VideoPoker(slug="video-poker", name="Video Poker", icon="🂡", tag="Jacks or Better", blurb="Deal five, hold the best, draw once. Royal flush pays 800x.", hue=220)
DragonTiger(slug="dragon-tiger", name="Dragon Tiger", icon="🐉", tag="One card each", blurb="Dragon or Tiger — the higher card wins.", hue=0)
CasinoWar(slug="casino-war", name="Casino War", icon="⚔️", tag="High card wins", blurb="Your card against the dealer's. Simple and fast.", hue=10)
LuckySeven(slug="lucky-7", name="Lucky 7", icon="7️⃣", tag="Seven pays 11:1", blurb="Will the card be under 7, over 7 — or exactly 7?", hue=280)
TeenPatti(slug="teen-patti", name="Teen Patti", icon="🎴", tag="Three-card showdown", blurb="Three cards each against the dealer.", hue=310)
MiniRoulette(slug="mini-roulette", name="Mini Roulette", icon="🎡", tag="13 pockets", blurb="A quick 0–12 wheel. Straight bets pay 11:1.", hue=150)
AmericanRoulette(slug="american-roulette", name="American Roulette", icon="🇺🇸", tag="Double zero", blurb="The 0 and 00 wheel. Straight bets pay 35:1.", hue=0)
DiceDuel(slug="dice-duel", name="Dice Duel", icon="🎲", tag="You vs the house", blurb="Two dice each — the higher total wins.", hue=60)
Craps(slug="craps", name="Craps", icon="🎯", tag="Pass · Don't · Field", blurb="The classic dice table, resolved in one click.", hue=90)
SicBoInstant(slug="sic-bo", name="Sic Bo", icon="🀄", tag="Three dice", blurb="Big, small, totals and singles — instantly.", hue=350)
Keno(slug="keno", name="Keno", icon="🔟", tag="Pick up to 10", blurb="Pick up to 10 numbers from 40. Ten are drawn.", hue=210)
Lotto(slug="lotto-649", name="Lotto 6/49", icon="🎱", tag="Instant draw", blurb="Pick up to six numbers from 49 and see them drawn now.", hue=230)
Race(["Copper King", "Zambezi Flash", "Lusaka Lightning", "Mosi Thunder", "Kafue Breeze", "Eagle's Pride"],
     [0.30, 0.22, 0.17, 0.13, 0.10, 0.08], slug="derby-dash", name="Derby Dash", icon="🏇", tag="6 horses",
     blurb="Pick the winner of a six-horse sprint.", hue=30)
Race(["Rocket", "Shadow", "Blaze", "Spark", "Lucky", "Bolt"], [0.28, 0.21, 0.17, 0.14, 0.11, 0.09],
     slug="dog-sprint", name="Dog Sprint", icon="🐕", tag="6 greyhounds", blurb="Back a greyhound in a 480m dash.", hue=200)

CHOICES = [(slug, g.name) for slug, g in REGISTRY.items()]
