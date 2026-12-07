import json
import math
import random
from decimal import Decimal
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from wallet import services as wallet
from wallet.models import Transaction

from . import fair, games, services
from .models import CasinoBet

EDGE = settings.CASINO["HOUSE_EDGE_PERCENT"] / 100


def card(rank_index, suit=0):
    """rank_index: 0=A, 1=2 … 9=10, 12=K"""
    return suit * 13 + rank_index


@override_settings(DEFAULT_COUNTRY="ZM")   # these tests use kwacha amounts
class MathTests(TestCase):
    def test_fair_floats_are_deterministic(self):
        a = fair.floats("s", "c", 7, 20)
        assert a == fair.floats("s", "c", 7, 20) and len(a) == 20 and all(0 <= f < 1 for f in a)
        assert a != fair.floats("s", "c", 8, 20)

    def test_every_instant_game_keeps_the_edge(self):
        for chance in (2, 10, 49.5, 90):
            assert float(games.dice_multiplier(chance)) * chance / 100 <= 1 - EDGE
        for mines in (1, 3, 10, 24):
            for k in range(1, 26 - mines):
                p = math.comb(25 - mines, k) / math.comb(25, k)
                assert float(games.mines_multiplier(mines, k)) * p <= 1 - EDGE + 1e-9
        for rows in games.PLINKO_ROWS:
            for risk in games.PLINKO_RISKS:
                assert 1 - EDGE - 0.01 < games.plinko_rtp(rows, risk) <= 1 - EDGE
        for risk in games.WHEEL_RISKS:
            t = games.wheel_table(risk)
            assert 1 - EDGE - 0.01 < sum(map(float, t)) / len(t) <= 1 - EDGE

    def test_mines_positions_are_unique(self):
        fs = fair.floats("x", "y", 0, 24)
        for m in (1, 5, 24):
            pos = games.mines_positions(fs, m)
            assert len(set(pos)) == m and all(0 <= p < 25 for p in pos)

    def test_roulette_edge_is_single_zero(self):
        for kind, value in [("number", 17), ("red", None), ("dozen", 2), ("column", 3), ("low", None)]:
            wins = sum(games.roulette_wins(kind, value, n) for n in range(37))
            rtp = wins * (games.ROULETTE_PAYS[kind] + 1) / 37
            assert abs(rtp - 36 / 37) < 1e-9, kind

    def test_baccarat_rules_and_edge(self):
        # Natural 9 vs 7: no draws
        d = games.baccarat_deal([card(8), card(6), card(0 + 9), card(0 + 10), card(1), card(1)])
        assert d["player_total"] == 9 and len(d["player"]) == 2 and d["winner"] == "player"
        # Player 0 draws a 3rd card; banker on 3 does NOT draw against an 8
        d = games.baccarat_deal([card(9), card(1), card(10), card(0), card(7), card(5)])
        assert len(d["player"]) == 3 and d["banker_total"] == 3 and len(d["banker"]) == 2
        rng, n = random.Random(1), 100000
        res = {"player": 0, "banker": 0, "tie": 0}
        for _ in range(n):
            res[games.baccarat_deal([rng.randrange(52) for _ in range(6)])["winner"]] += 1
        p, b, t = (res[k] / n for k in ("player", "banker", "tie"))
        assert abs(p - 0.4462) < 0.01 and abs(b - 0.4586) < 0.01 and abs(t - 0.0952) < 0.006
        banker_rtp = b * 1.95 + t
        assert 0.975 < banker_rtp < 1.0          # ~1.06% edge

    def test_blackjack_values(self):
        assert games.bj_value([card(0), card(12)]) == (21, True)
        assert games.bj_value([card(0), card(0), card(8)]) == (21, True)
        assert games.bj_value([card(9), card(5), card(0)]) == (17, False)
        assert games.bj_is_blackjack([card(0), card(10)])


@override_settings(DEFAULT_COUNTRY="ZM")   # these tests use kwacha amounts
class ServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("gambler", password="x")
        wallet.credit(self.user, 10000, Transaction.Kind.DEPOSIT)

    def bal(self):
        return wallet.get_wallet(self.user).balance

    def test_instant_games_settle_and_ledger_balances(self):
        for _ in range(30):
            services.play_dice(self.user, 20, 50.5, True)
            services.play_plinko(self.user, 20, 16, "high")
            services.play_wheel(self.user, 20, "medium")
        staked = Decimal(1800)
        paid = sum(b.payout for b in CasinoBet.objects.filter(user=self.user))
        assert self.bal() == Decimal(10000) - staked + paid
        nonces = list(CasinoBet.objects.filter(user=self.user).order_by("nonce").values_list("nonce", flat=True))
        assert nonces == list(range(90))

    def test_mines_flow_never_leaks_positions(self):
        from .views import serialize
        bet = services.mines_start(self.user, 100, 3)
        data = serialize(bet, self.user)
        assert "positions" not in data["result"]
        safe = [i for i in range(25) if i not in bet.result["positions"]]
        services.mines_reveal(self.user, safe[0])
        bet = services.mines_cashout(self.user)
        assert bet.status == "won" and bet.payout == wallet.money(100 * games.mines_multiplier(3, 1))
        bet = services.mines_start(self.user, 100, 3)
        bet = services.mines_reveal(self.user, bet.result["positions"][0])
        assert bet.status == "lost" and bet.payout == 0

    def test_roulette_payout(self):
        with mock.patch("casino.fair.floats", return_value=[17.5 / 37]):
            bet = services.play_roulette(self.user, [
                {"type": "number", "value": 17, "amount": 10}, {"type": "black", "amount": 20},
                {"type": "even", "amount": 30}])
        # 17 is black & odd: 10*36 + 20*2 = 400 on 60 staked
        assert bet.result["number"] == 17 and bet.payout == Decimal("400.00")

    def test_baccarat_tie_pushes_main_bets(self):
        tie = [card(9), card(9), card(8), card(8), card(1), card(1)]   # 9 v 9
        with mock.patch("casino.fair.floats", return_value=[(c + .5) / 52 for c in tie]):
            bet = services.play_baccarat(self.user, {"player": 50, "banker": 30, "tie": 10})
        assert bet.result["winner"] == "tie" and bet.payout == Decimal("170.00")   # 90 + 50 + 30

    def _bj(self, shoe):
        fs = [(c + .5) / 52 for c in shoe] + [0.01] * (60 - len(shoe))
        return mock.patch("casino.fair.floats", return_value=fs)

    def test_blackjack_natural_pays_3_to_2(self):
        with self._bj([card(0), card(5), card(12), card(6)]):   # player A,K  dealer 6,7
            bet = services.bj_start(self.user, 100)
        assert bet.status == "won" and bet.payout == Decimal("250.00")

    def test_blackjack_double_and_dealer_bust(self):
        # player 5,6 (11) dealer 10,6 → double draws 9 (20); dealer hits 16 draws K → bust
        with self._bj([card(4), card(9), card(5), card(5), card(8), card(12)]):
            services.bj_start(self.user, 100)
            bet = services.bj_action(self.user, "double")
        assert bet.amount == Decimal(200) and bet.payout == Decimal("400.00")
        assert self.bal() == Decimal(10200)

    def test_blackjack_split_and_hidden_hole_card(self):
        from .views import serialize
        # player 8,8  dealer 10,9 (19); split hands get 10 → 18 and 3 → 11, hit 10 → 21
        with self._bj([card(7), card(9), card(7, 1), card(8), card(9, 2), card(2), card(9, 3)]):
            bet = services.bj_start(self.user, 100)
            data = serialize(bet, self.user)
            assert len(data["result"]["dealer"]) == 1 and "shoe" not in data["result"]
            assert data["can"]["split"]
            services.bj_action(self.user, "split")
            services.bj_action(self.user, "stand")            # 18
            bet = services.bj_action(self.user, "hit")       # 11 + 10 = 21 → auto stand → dealer 19
        outcomes = [h["outcome"] for h in bet.result["hands"]]
        assert outcomes == ["lose", "win"] and bet.amount == Decimal(200) and bet.payout == Decimal(200)

    def test_blackjack_simulated_edge(self):
        """Basic-ish strategy over many hands: the house keeps a small edge."""
        rng = random.Random(3)
        staked = paid = Decimal(0)
        for i in range(3000):
            with mock.patch("casino.fair.floats", return_value=[rng.random() for _ in range(60)]):
                bet = services.bj_start(self.user, 20)
                while bet.status == "active":
                    res = bet.result
                    h = res["hands"][res["current"]]
                    total, soft = games.bj_value(h["cards"])
                    up = games.bj_card_value(res["dealer"][0])
                    if len(h["cards"]) == 2 and total in (10, 11) and up < total - 1 and self.bal() > 50:
                        action = "double"
                    elif total < 12 or (total < 17 and up >= 7) or (soft and total < 18):
                        action = "hit"
                    else:
                        action = "stand"
                    bet = services.bj_action(self.user, action)
            staked += bet.amount
            paid += bet.payout
            if self.bal() < 100:
                wallet.credit(self.user, 10000, Transaction.Kind.DEPOSIT)
        rtp = float(paid / staked)
        assert 0.9 < rtp < 1.03, rtp


@override_settings(DEFAULT_COUNTRY="ZM")   # these tests use kwacha amounts
class ArcadeTests(TestCase):
    SAMPLE = {"limbo": {"target": "2"}, "coin-flip": {"side": "heads"}, "rock-paper-scissors": {"hand": "rock"},
              "lucky-number": {"number": 7}, "mystery-box": {"risk": "high", "box": "2"},
              "dragon-tiger": {"bet": "tie"}, "lucky-7": {"bet": "seven"}, "dice-duel": {"side": "you"},
              "craps": {"bet": "pass"}, "keno": {"picks": [1, 5, 9, 13, 22]}, "lotto-649": {"picks": [3, 11, 19, 27, 35, 49]},
              "derby-dash": {"runner": 2}, "dog-sprint": {"runner": 0},
              "mini-roulette": {"chips": {"red": 5, "n:7": 2}}, "american-roulette": {"chips": {"n:37": 3, "dozen:2": 4}},
              "sic-bo": {"chips": {"big": 5, "total:10": 1, "single:6": 2}}}

    def setUp(self):
        from wallet.services import credit, get_wallet
        self.user = User.objects.create_user("arcade", password="x")
        credit(self.user, 100000, Transaction.Kind.DEPOSIT)
        self.bal = lambda: get_wallet(self.user).balance

    def test_catalogue_and_rtps(self):
        from casino import arcade
        assert len(arcade.REGISTRY) >= 37
        for slug, g in arcade.REGISTRY.items():
            assert 0.9 <= g.rtp() <= 0.99, slug                  # always a house edge, never a player edge
            assert self.client.get(f"/casino/play/{slug}/").status_code == 200, slug

    def test_every_instant_game_settles_and_pays_correctly(self):
        from casino import arcade, fair
        for slug, g in arcade.REGISTRY.items():
            if g.kind != "instant":
                continue
            before = self.bal()
            bet = services.arcade_play(self.user, slug, 10, self.SAMPLE.get(slug, {}))
            assert bet.status in ("won", "lost"), slug
            assert self.bal() == before - bet.amount + bet.payout, slug
            # provably fair: the stored seed pair + nonce reproduce the same result
            fs = fair.floats(bet.seed_pair.server_seed, bet.seed_pair.client_seed, bet.nonce, g.nfloats(bet.params))
            assert g.play(fs, bet.params)[1] == bet.result, slug

    def test_chip_games_stake_is_the_sum_of_chips(self):
        before = self.bal()
        bet = services.arcade_play(self.user, "american-roulette", None, {"chips": {"red": 5, "black": 5}})
        assert bet.amount == 10 and self.bal() == before - 10 + bet.payout
        with self.assertRaises(services.CasinoError):
            services.arcade_play(self.user, "mini-roulette", None, {"chips": {"n:99": 5}})

    def test_step_games_hide_the_future_and_cash_out(self):
        from casino.views import serialize
        bet = services.arcade_start(self.user, "tower", 10, {"mode": "easy"})
        assert "bombs" not in json.dumps(serialize(bet, self.user)["result"]) or serialize(bet, self.user)["result"]["bombs"] == []
        safe = [c for c in range(4) if c not in bet.result["bombs"][0]][0]
        bet = services.arcade_act(self.user, "tower", "pick", {"col": safe})
        assert bet.status == "active" and bet.multiplier > 1
        assert len(serialize(bet, self.user)["result"]["bombs"]) == 1            # only floors already played
        before = self.bal()
        bet = services.arcade_cashout(self.user, "tower")
        assert bet.status == "won" and self.bal() == before + bet.payout
        with self.assertRaises(services.CasinoError):
            services.arcade_cashout(self.user, "tower")

    def test_hilo_and_video_poker(self):
        bet = services.arcade_start(self.user, "hi-lo", 10, {})
        from casino.views import serialize
        assert len(serialize(bet, self.user)["result"]["cards"]) == 1                # only the face-up card
        bet = services.arcade_act(self.user, "hi-lo", "skip", {})
        assert bet.status == "active"
        bet = services.arcade_start(self.user, "video-poker", 10, {})
        bet = services.arcade_act(self.user, "video-poker", "draw", {"held": [0, 1]})
        assert bet.status in ("won", "lost") and bet.result["hand"][:2] == bet.result["deck"][:2]

    def test_api(self):
        self.client.force_login(self.user)
        r = self.client.post("/casino/api/x/lucky-sevens/play/", json.dumps({"amount": 5, "params": {}}),
                             content_type="application/json")
        assert r.status_code == 200 and r.json()["bet"]["game"] == "lucky-sevens"
        r = self.client.post("/casino/api/x/penalty-kicks/start/", json.dumps({"amount": 5}), content_type="application/json")
        assert r.status_code == 200 and r.json()["bet"]["next_multiplier"]
        r = self.client.post("/casino/api/x/penalty-kicks/act/", json.dumps({"data": {"zone": 9}}), content_type="application/json")
        assert r.status_code == 400
