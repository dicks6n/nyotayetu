import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from wallet import services as wallet
from wallet.models import Transaction

from . import engine, games
from .models import LiveBet, LiveProvider, LiveTable, ProviderTransaction

D = Decimal


@override_settings(DEFAULT_COUNTRY="ZM")   # these tests use kwacha amounts
class RulesTests(TestCase):
    def test_roulette_payouts(self):
        r = {"number": 17, "color": "black"}
        assert games.roulette_returns("n:17", r) == 36
        assert games.roulette_returns("n:14-17", r) == 18
        assert games.roulette_returns("n:16-17-18", r) == 12
        assert games.roulette_returns("n:13-14-16-17", r) == 9
        assert games.roulette_returns("black", r) == 2 and games.roulette_returns("red", r) == 0
        assert games.roulette_returns("dozen:2", r) == 3 and games.roulette_returns("column:2", r) == 3
        assert games.roulette_returns("odd", {"number": 0, "color": "green"}) == 0
        with self.assertRaises(ValueError):
            games.roulette_spot("n:1-2-3-4-5")          # five numbers isn't a bet
        assert games.roulette_spot("n:8-5") == "n:5-8"

    def test_every_roulette_bet_has_the_single_zero_edge(self):
        for spot in ["n:7", "n:0-3", "n:0-2-3", "n:25-26-28-29", "red", "odd", "high", "dozen:3", "column:1"]:
            rtp = sum(games.roulette_returns(spot, {"number": n, "color": ""}) for n in range(37)) / 37
            self.assertAlmostEqual(float(rtp), 36 / 37, places=9, msg=spot)

    def test_baccarat_push_and_rtps(self):
        tie = {"winner": "tie", "player_pair": False, "banker_pair": False}
        assert games.baccarat_returns("player", tie) == 1 and games.baccarat_returns("tie", tie) == 9
        rtp = dict(games.rtp_table("baccarat"))
        self.assertAlmostEqual(rtp["Banker 0.95:1"], 98.94, delta=0.05)
        self.assertAlmostEqual(rtp["Player 1:1"], 98.77, delta=0.05)

    def test_sicbo_and_andar_bahar(self):
        r = {"dice": [5, 5, 5], "total": 15, "triple": True}
        assert games.sicbo_returns("big", r) == 0 and games.sicbo_returns("any_triple", r) == 31
        assert games.sicbo_returns("single:5", r) == 4
        res = games.andar_bahar_draw([0.5] * 51)
        assert games.andar_bahar_returns(res["winner"], res) in (D("1.9"), D(2))
        for _, rtp in games.rtp_table("sicbo") + games.rtp_table("andar_bahar"):
            assert 80 < rtp < 100          # always a house edge, never a player edge


@override_settings(DEFAULT_COUNTRY="ZM")   # these tests use kwacha amounts
class EngineTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("p1", password="x")
        wallet.credit(self.user, 5000, Transaction.Kind.BONUS)
        self.table = LiveTable.objects.get(slug="victoria-falls-roulette")

    def test_result_hidden_while_betting_then_bets_paid_once(self):
        rnd = engine.current_round(self.table)
        state = engine.state(self.table, self.user)
        assert state["phase"] == "betting" and state["result"] == {}
        n = rnd.result["number"]
        engine.place(self.user, self.table, rnd.sequence, {f"n:{n}": 100, "n:" + str((n + 1) % 37): 50})
        assert wallet.get_wallet(self.user).balance == D("4850.00")
        later = rnd.next_round_at + timedelta(seconds=1)
        with mock.patch("django.utils.timezone.now", return_value=later):
            engine.current_round(self.table)
        assert wallet.get_wallet(self.user).balance == D("4850.00") + D("3600.00")
        assert engine.settle(rnd) == 0                     # already paid: no double payout
        assert wallet.get_wallet(self.user).balance == D("8450.00")

    def test_changing_chips_moves_only_the_difference(self):
        rnd = engine.current_round(self.table)
        engine.place(self.user, self.table, rnd.sequence, {"red": 500, "odd": 200})
        engine.place(self.user, self.table, rnd.sequence, {"red": 300})
        assert wallet.get_wallet(self.user).balance == D("4700.00")
        assert LiveBet.objects.filter(user=self.user).count() == 1
        engine.place(self.user, self.table, rnd.sequence, {})
        assert wallet.get_wallet(self.user).balance == D("5000.00")

    def test_limits_and_closed_betting(self):
        rnd = engine.current_round(self.table)
        with self.assertRaises(engine.LiveError):
            engine.place(self.user, self.table, rnd.sequence, {"red": "0.50"})      # below K1
        with self.assertRaises(engine.LiveError):
            engine.place(self.user, self.table, rnd.sequence, {"red": 999999})      # over the table limit
        with self.assertRaises(engine.LiveError):
            engine.place(self.user, self.table, rnd.sequence, {"red": 6000})        # more than the balance
        with mock.patch("django.utils.timezone.now", return_value=rnd.betting_ends_at + timedelta(seconds=1)):
            with self.assertRaises(engine.LiveError):
                engine.place(self.user, self.table, rnd.sequence, {"red": 100})

    def test_result_is_reproducible_from_the_seed(self):
        rnd = engine.current_round(self.table)
        assert engine.compute_result(self.table, rnd.server_seed, rnd.sequence) == rnd.result
        assert hashlib.sha256(rnd.server_seed.encode()).hexdigest() == rnd.seed_hash

    def test_pages_render(self):
        self.client.force_login(self.user)
        assert self.client.get("/live-casino/").status_code == 200
        for t in LiveTable.objects.all():
            assert self.client.get(f"/live-casino/{t.slug}/").status_code == 200
            data = self.client.get(f"/live-casino/api/{t.slug}/state/").json()
            assert data["phase"] == "betting" and "balance" in data
        r = self.client.post("/live-casino/api/copperbelt-baccarat/bet/", json.dumps({"round": 1, "spots": {"banker": 100}}),
                             content_type="application/json")
        assert r.status_code == 200 and r.json()["spots"] == {"banker": "100.00"}


@mock.patch.dict("os.environ", {"LIVE_PROVIDER_STUDIO_SECRET": "s3cret"})
@override_settings(DEFAULT_COUNTRY="ZM")   # these tests use kwacha amounts
class ProviderWalletTests(TestCase):
    def setUp(self):
        from .providers import new_session
        self.user = User.objects.create_user("p2", password="x")
        wallet.credit(self.user, 1000, Transaction.Kind.BONUS)
        self.provider = LiveProvider.objects.create(code="studio", name="Studio", launch_url="https://x/{token}", enabled=True)
        self.token = new_session(self.user, self.provider).token

    def call(self, signed=True, **body):
        raw = json.dumps({"token": self.token, **body}).encode()
        sig = hmac.new(b"s3cret", raw, hashlib.sha256).hexdigest() if signed else "bad"
        return self.client.post("/live-casino/wallet/studio/", raw, content_type="application/json",
                                HTTP_X_SIGNATURE=sig).json()

    def test_signature_required(self):
        assert self.call(signed=False, action="balance")["status"] == "INVALID_SIGNATURE"
        assert self.call(action="balance") == {"status": "OK", "balance": "1000.00", "currency": "ZMW"}

    def test_debit_credit_are_idempotent(self):
        assert self.call(action="debit", transaction_id="t1", round_id="r1", amount="100")["balance"] == "900.00"
        assert self.call(action="debit", transaction_id="t1", round_id="r1", amount="100")["balance"] == "900.00"
        assert self.call(action="credit", transaction_id="t2", round_id="r1", amount="250")["balance"] == "1150.00"
        assert self.call(action="credit", transaction_id="t2", round_id="r1", amount="250")["balance"] == "1150.00"
        assert self.call(action="debit", transaction_id="t3", amount="5000")["status"] == "INSUFFICIENT_FUNDS"
        assert self.call(action="debit", transaction_id="t4", amount="0.5")["status"] == "BET_LIMIT"   # K1 minimum stake

    def test_rollback_refunds_once_and_blocks_late_debits(self):
        self.call(action="debit", transaction_id="t1", amount="100")
        assert self.call(action="rollback", transaction_id="rb1", ref_transaction_id="t1")["balance"] == "1000.00"
        assert self.call(action="rollback", transaction_id="rb1", ref_transaction_id="t1")["balance"] == "1000.00"
        self.call(action="rollback", transaction_id="rb2", ref_transaction_id="never-seen")
        assert self.call(action="debit", transaction_id="never-seen", amount="100")["status"] == "TRANSACTION_ROLLED_BACK"
        assert wallet.get_wallet(self.user).balance == D("1000.00")
        assert ProviderTransaction.objects.filter(kind="rollback").count() == 2

    def test_expired_session_cannot_bet_but_can_be_paid(self):
        from .models import ProviderSession
        ProviderSession.objects.update(last_seen=timezone.now() - timedelta(days=1))
        assert self.call(action="debit", transaction_id="t1", amount="100")["status"] == "INVALID_TOKEN"
        assert self.call(action="credit", transaction_id="t2", amount="100")["balance"] == "1100.00"
