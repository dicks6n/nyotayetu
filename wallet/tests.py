from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
import json

from django.conf import settings
from django.test import TestCase, override_settings
from django.utils import timezone

from aviator import engine
from sports import services as sports
from sports.models import League, Match

from . import airtel, payments, services
from .models import MobilePayment, TaxRecord, Transaction


TAXED = {"AUTHORITY": "ZRA", "DEPOSIT_TAX_PERCENT": 5, "WITHDRAWAL_TAX_PERCENT": 5, "MIN_STAKE": 1}


class TaxTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("mwila", password="x")

    def bal(self):
        return services.get_wallet(self.user).balance

    def test_no_tax_by_default(self):
        _, tax, net = services.deposit_with_tax(self.user, 1000, reference="R1")
        assert tax == 0 and net == Decimal("1000.00") and self.bal() == Decimal("1000.00")
        assert not TaxRecord.objects.exists()

    @override_settings(TAX=TAXED)
    def test_configured_deposit_tax(self):
        _, tax, net = services.deposit_with_tax(self.user, 1000, reference="R1")
        assert tax == Decimal("50.00") and net == Decimal("950.00") and self.bal() == Decimal("950.00")
        rec = TaxRecord.objects.get()
        assert rec.kind == TaxRecord.Kind.EXCISE and rec.tax_amount == Decimal("50.00") and rec.remitted_at is None

    @override_settings(TAX=TAXED)
    def test_configured_withholding_and_refund(self):
        services.deposit_with_tax(self.user, 2000)
        tx, tax, net = services.withdraw_with_tax(self.user, 1000, phone="097 123 4567")
        assert tax == Decimal("50.00") and net == Decimal("950.00") and self.bal() == Decimal("900.00")
        assert tx.status == Transaction.Status.PENDING
        assert services.refund_withdrawal(tx) and self.bal() == Decimal("1900.00")
        assert TaxRecord.objects.get(kind=TaxRecord.Kind.WHT).voided


class PhoneTests(TestCase):
    def test_zambian_numbers(self):
        from core import phones
        for raw in ("0977123456", "+260 977 123 456", "977123456", "260771234567"):
            assert phones.normalize(raw).startswith("260") and phones.is_airtel(raw)
        assert phones.normalize("0961234567") == "260961234567" and not phones.is_airtel("0961234567")   # MTN
        for bad in ("0712345678", "12345", "+254712345678"):
            with self.assertRaises(ValueError):
                phones.normalize(bad)
        assert phones.msisdn("0977123456") == "977123456" and phones.pretty("260977123456") == "097 712 3456"


class AirtelMoneyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("chanda", password="x")
        self.client.force_login(self.user)

    def bal(self):
        return services.get_wallet(self.user).balance

    def test_only_airtel_numbers(self):
        r = self.client.post("/wallet/deposit/", {"phone": "0961234567", "amount": "100"})
        assert "Only Airtel Money numbers" in r.content.decode() and self.bal() == 0

    @override_settings(DEMO_PAYMENTS=True)
    def test_demo_deposit_and_withdrawal(self):
        self.client.post("/wallet/deposit/", {"phone": "0977123456", "amount": "500"})
        assert self.bal() == Decimal("500.00")
        mp = MobilePayment.objects.get(direction="deposit")
        assert mp.status == "success" and mp.msisdn == "260977123456" and mp.transaction.amount == Decimal("500.00")
        self.client.post("/wallet/withdraw/", {"phone": "0977123456", "amount": "200"})
        w = MobilePayment.objects.get(direction="withdrawal")
        assert w.status == "success" and w.transaction.status == Transaction.Status.COMPLETED and self.bal() == Decimal("300.00")

    @override_settings(DEMO_PAYMENTS=False)
    def test_live_deposit_credited_once_after_airtel_confirms(self):
        with mock.patch.object(airtel, "request_payment", return_value={"status": None, "message": "Sent"}) as push:
            r = self.client.post("/wallet/deposit/", {"phone": "0977123456", "amount": "250"})
        mp = MobilePayment.objects.get()
        assert r.status_code == 302 and f"/wallet/airtel/{mp.reference}/" in r["Location"]
        assert push.call_args[0][0] == "977123456" and self.bal() == 0 and mp.status == "pending"
        # a callback alone moves nothing until Airtel's own status API says TS
        with mock.patch.object(airtel, "payment_status", return_value={"status": "TIP"}):
            self.client.post("/wallet/airtel-callback/", json.dumps({"transaction": {"id": mp.reference, "status_code": "TS"}}),
                             content_type="application/json")
        assert self.bal() == 0
        ok = {"status": "TS", "airtel_money_id": "MP123", "message": "Paid"}
        with mock.patch.object(airtel, "payment_status", return_value=ok):
            self.client.post("/wallet/airtel-callback/", json.dumps({"transaction": {"id": mp.reference}}),
                             content_type="application/json")
            assert self.client.get(f"/wallet/airtel/{mp.reference}/status/").json()["status"] == "success"
            payments.refresh(MobilePayment.objects.get())
        mp.refresh_from_db()
        assert self.bal() == Decimal("250.00") and mp.provider_ref == "MP123"
        assert Transaction.objects.filter(kind=Transaction.Kind.DEPOSIT).count() == 1

    @override_settings(DEMO_PAYMENTS=False)
    def test_live_deposit_declined(self):
        with mock.patch.object(airtel, "request_payment", return_value={"status": None, "message": ""}):
            self.client.post("/wallet/deposit/", {"phone": "0977123456", "amount": "250"})
        with mock.patch.object(airtel, "payment_status", return_value={"status": "TF", "message": "Wrong PIN"}):
            payments.refresh(MobilePayment.objects.get())
        assert MobilePayment.objects.get().status == "failed" and self.bal() == 0

    @override_settings(DEMO_PAYMENTS=False, AIRTEL={**settings.AIRTEL, "AUTO_WITHDRAW_LIMIT": 1000})
    def test_live_withdrawals_auto_pay_refund_and_approval(self):
        services.credit(self.user, 5000, Transaction.Kind.DEPOSIT)
        with mock.patch.object(airtel, "disburse", return_value={"status": "TS", "airtel_money_id": "D1"}) as pay:
            self.client.post("/wallet/withdraw/", {"phone": "0977123456", "amount": "300"})
        assert pay.called and MobilePayment.objects.get(amount=300).status == "success" and self.bal() == Decimal("4700.00")
        with mock.patch.object(airtel, "disburse", return_value={"status": "TF", "message": "Limit"}):
            self.client.post("/wallet/withdraw/", {"phone": "0977123456", "amount": "400"})
        assert MobilePayment.objects.get(amount=400).status == "failed" and self.bal() == Decimal("4700.00")   # refunded
        with mock.patch.object(airtel, "disburse") as pay:
            self.client.post("/wallet/withdraw/", {"phone": "0977123456", "amount": "2000"})
        big = MobilePayment.objects.get(amount=2000)
        assert not pay.called and big.status == "approval" and self.bal() == Decimal("2700.00")
        with mock.patch.object(airtel, "disburse", return_value={"status": "TS"}):
            payments.send_withdrawal(big)
        big.refresh_from_db()
        assert big.status == "success" and big.transaction.status == Transaction.Status.COMPLETED


class StakeRuleTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("p", password="x")
        services.credit(self.user, 100000, Transaction.Kind.DEPOSIT)

    def test_legal_minimum_everywhere(self):
        engine.current_round()
        with self.assertRaisesMessage(engine.GameError, "Minimum stake is ZMW 1"):
            engine.place_bet(self.user, Decimal("0.50"), 1)
        from casino import services as casino
        with self.assertRaisesMessage(casino.CasinoError, "Minimum stake is ZMW 1"):
            casino.play_dice(self.user, 0.99, 50, True)
        engine.place_bet(self.user, 1, 1)

    def test_per_player_cap(self):
        self.user.profile.max_stake = Decimal("100")
        self.user.profile.save()
        engine.current_round()
        with self.assertRaisesMessage(engine.GameError, "Your maximum stake is ZMW 100"):
            engine.place_bet(self.user, 150, 1)

    def test_match_liability_cap(self):
        m = Match.objects.create(league=League.objects.create(name="L"), home_team="A", away_team="B",
                                 kickoff=timezone.now() + timedelta(hours=2), home_odds=2, draw_odds=3, away_odds=4)
        with mock.patch.dict(sports.CFG, {"MAX_MATCH_LIABILITY": 1000}):
            sports.place_bet(self.user, 400, [{"match_id": m.id, "pick": "1"}])       # liability 800
            with self.assertRaisesMessage(sports.SlipError, "Betting limit reached"):
                sports.place_bet(self.user, 200, [{"match_id": m.id, "pick": "2"}])   # +800 > 1000
