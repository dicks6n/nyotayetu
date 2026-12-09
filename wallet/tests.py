import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from aviator import engine
from core import countries
from sports import services as sports
from sports.models import League, Match

from . import airtel, mpesa, payments, services
from .models import MobilePayment, TaxRecord, Transaction


def player(name, country):
    user = User.objects.create_user(name, password="x")
    user.profile.country = country
    user.profile.save()
    return user


class CountryTests(TestCase):
    def test_phone_numbers_per_country(self):
        ke, tz, zm = countries.get("KE"), countries.get("TZ"), countries.get("ZM")
        assert ke.normalize("0712 345 678") == "254712345678" == ke.normalize("+254712345678")
        assert tz.normalize("0754123456") == "255754123456"
        assert zm.normalize("977123456") == "260977123456"
        for c, bad in ((ke, "0977123456"), (tz, "12345"), (zm, "+254712345678")):
            with self.assertRaises(ValueError):
                c.normalize(bad)
        assert ke.method("mpesa_ke").accepts("254712345678") and not ke.method("mpesa_ke").accepts("254733123456")
        assert tz.method("airtel_tz").accepts("255688123456") and not tz.method("airtel_tz").accepts("255754123456")

    def test_limits_scale_to_each_currency(self):
        ke, tz, zm = player("ke", "KE"), player("tz", "TZ"), player("zm", "ZM")
        assert services.cap(ke, 250000) == Decimal("5000000.00") and services.cap(zm, 250000) == Decimal("250000.00")
        with self.assertRaisesMessage(services.StakeError, "Minimum stake is KES 20"):
            services.validate_stake(ke, 19)
        with self.assertRaisesMessage(services.StakeError, "Minimum stake is TZS 100"):
            services.validate_stake(tz, 99)
        assert services.validate_stake(zm, 1) == Decimal("1.00")
        with self.assertRaisesMessage(services.StakeError, "Maximum stake is KES 100,000"):
            services.validate_stake(ke, 100001, 1, 5000)       # base max 5,000 × 20

    def test_registration_picks_a_country(self):
        r = self.client.post("/accounts/register/", {
            "country": "TZ", "username": "neema", "phone": "0688 123 456", "password1": "Sup3r-secret-pw",
            "password2": "Sup3r-secret-pw", "age_confirm": "on"})
        assert r.status_code == 302, r.content.decode()[:2000]
        u = User.objects.get(username="neema")
        assert u.profile.country == "TZ" and u.profile.phone == "255688123456"
        self.client.logout()
        r = self.client.post("/accounts/register/", {
            "country": "KE", "username": "otieno", "phone": "0977 123 456", "password1": "Sup3r-secret-pw",
            "password2": "Sup3r-secret-pw", "age_confirm": "on"})
        assert "Enter a Kenya mobile number" in r.content.decode()


class TaxTests(TestCase):
    def bal(self, u):
        return services.get_wallet(u).balance

    def test_kenya_excise_and_withholding(self):
        u = player("kamau", "KE")
        _, tax, net = services.deposit_with_tax(u, 1000, reference="R1")
        assert tax == Decimal("50.00") and net == Decimal("950.00") and self.bal(u) == Decimal("950.00")
        rec = TaxRecord.objects.get()
        assert rec.kind == TaxRecord.Kind.EXCISE and rec.remitted_at is None
        tx, tax, net = services.withdraw_with_tax(u, 500, phone="0712 345 678")
        assert tax == Decimal("25.00") and net == Decimal("475.00") and tx.status == Transaction.Status.PENDING
        assert services.refund_withdrawal(tx) and self.bal(u) == Decimal("950.00")
        assert TaxRecord.objects.get(kind=TaxRecord.Kind.WHT).voided

    def test_zambia_and_tanzania_untaxed_by_default(self):
        for name, code in (("mwila", "ZM"), ("neema", "TZ")):
            u = player(name, code)
            _, tax, net = services.deposit_with_tax(u, 1000)
            assert tax == 0 and net == Decimal("1000.00")
        assert not TaxRecord.objects.exists()


@override_settings(MPESA={**settings.MPESA, "CALLBACK_TOKEN": "s3cret", "CALLBACK_URL": "https://x/wallet/mpesa/callback/"})
class MpesaTests(TestCase):
    def setUp(self):
        self.user = player("wanjiru", "KE")
        ready = mock.patch("wallet.payments.ready", return_value=True)   # network calls are mocked
        ready.start()
        self.addCleanup(ready.stop)
        self.client.force_login(self.user)

    def bal(self):
        return services.get_wallet(self.user).balance

    def callback(self, checkout_id, amount, code=0, token="s3cret"):
        body = {"Body": {"stkCallback": {"MerchantRequestID": "m1", "CheckoutRequestID": checkout_id, "ResultCode": code,
                "ResultDesc": "ok" if code == 0 else "Request cancelled by user",
                "CallbackMetadata": {"Item": [{"Name": "Amount", "Value": amount},
                                              {"Name": "MpesaReceiptNumber", "Value": "SGH12AB34C"},
                                              {"Name": "PhoneNumber", "Value": 254712345678}]}}}}
        return self.client.post(f"/wallet/mpesa/callback/?t={token}", json.dumps(body), content_type="application/json")

    @override_settings(DEMO_PAYMENTS=True)
    def test_demo_deposit(self):
        self.client.post("/wallet/deposit/", {"method": "mpesa_ke", "phone": "0712345678", "amount": "1000"})
        assert self.bal() == Decimal("950.00")          # 5% excise
        mp = MobilePayment.objects.get()
        assert mp.provider == "mpesa" and mp.country == "KE" and mp.status == "success"

    @override_settings(DEMO_PAYMENTS=False)
    def test_stk_push_then_token_protected_callback_credits_once(self):
        with mock.patch.object(mpesa, "stk_push", return_value={"checkout_id": "ws_CO_1", "merchant_id": "m1",
                                                                "message": "Check your phone"}) as push:
            r = self.client.post("/wallet/deposit/", {"method": "mpesa_ke", "phone": "0712 345 678", "amount": "500"})
        mp = MobilePayment.objects.get()
        assert r.status_code == 302 and push.call_args[0][0] == "254712345678" and mp.checkout_id == "ws_CO_1"
        assert self.callback("ws_CO_1", 500, token="wrong").status_code == 403 and self.bal() == 0
        assert self.callback("ws_CO_1", 100).status_code == 200 and self.bal() == 0     # underpaid: refused
        mp.refresh_from_db()
        assert mp.status == "failed"

    @override_settings(DEMO_PAYMENTS=False)
    def test_callback_and_query_paths(self):
        with mock.patch.object(mpesa, "stk_push", return_value={"checkout_id": "ws_CO_2", "merchant_id": "", "message": ""}):
            self.client.post("/wallet/deposit/", {"method": "mpesa_ke", "phone": "0712345678", "amount": "200"})
        self.callback("ws_CO_2", 200)
        self.callback("ws_CO_2", 200)                     # Safaricom retries: still credited once
        mp = MobilePayment.objects.get()
        assert mp.status == "success" and mp.provider_ref == "SGH12AB34C" and self.bal() == Decimal("190.00")
        with mock.patch.object(mpesa, "stk_push", return_value={"checkout_id": "ws_CO_3", "merchant_id": "", "message": ""}):
            self.client.post("/wallet/deposit/", {"method": "mpesa_ke", "phone": "0712345678", "amount": "100"})
        with mock.patch.object(mpesa, "stk_query", return_value={"status": "paid", "message": "ok"}):
            assert self.client.get(f"/wallet/airtel/{MobilePayment.objects.latest('id').reference}/status/").json()["status"] == "success"
        assert self.bal() == Decimal("285.00")

    @override_settings(DEMO_PAYMENTS=False)
    def test_mpesa_withdrawals_wait_for_staff(self):
        services.credit(self.user, 5000, Transaction.Kind.DEPOSIT)
        self.client.post("/wallet/withdraw/", {"method": "mpesa_ke", "phone": "0712345678", "amount": "1000"})
        mp = MobilePayment.objects.get()
        assert mp.status == "approval" and mp.amount == Decimal("950.00") and self.bal() == Decimal("4000.00")
        payments.mark_paid_manually(mp, "SGH99")
        mp.refresh_from_db()
        assert mp.status == "success" and mp.transaction.status == Transaction.Status.COMPLETED

    def test_non_safaricom_number_refused(self):
        r = self.client.post("/wallet/deposit/", {"method": "mpesa_ke", "phone": "0733123456", "amount": "500"})
        assert "isn&#x27;t on M-Pesa" in r.content.decode() and not MobilePayment.objects.exists()


class AirtelMoneyTests(TestCase):
    def setUp(self):
        self.user = player("chanda", "ZM")
        ready = mock.patch("wallet.payments.ready", return_value=True)   # network calls are mocked
        ready.start()
        self.addCleanup(ready.stop)
        self.client.force_login(self.user)

    def bal(self):
        return services.get_wallet(self.user).balance

    def test_only_airtel_numbers(self):
        r = self.client.post("/wallet/deposit/", {"method": "airtel_zm", "phone": "0961234567", "amount": "100"})
        assert "isn&#x27;t on Airtel Money" in r.content.decode() and self.bal() == 0

    @override_settings(DEMO_PAYMENTS=True)
    def test_demo_deposit_and_withdrawal(self):
        self.client.post("/wallet/deposit/", {"method": "airtel_zm", "phone": "0977123456", "amount": "500"})
        assert self.bal() == Decimal("500.00")
        self.client.post("/wallet/withdraw/", {"method": "airtel_zm", "phone": "0977123456", "amount": "200"})
        w = MobilePayment.objects.get(direction="withdrawal")
        assert w.status == "success" and w.transaction.status == Transaction.Status.COMPLETED and self.bal() == Decimal("300.00")

    @override_settings(DEMO_PAYMENTS=False)
    def test_live_deposit_credited_once_after_airtel_confirms(self):
        with mock.patch.object(airtel, "request_payment", return_value={"status": None, "message": "Sent"}) as push:
            r = self.client.post("/wallet/deposit/", {"method": "airtel_zm", "phone": "0977123456", "amount": "250"})
        mp = MobilePayment.objects.get()
        assert r.status_code == 302 and push.call_args[0][0] == "977123456" and push.call_args[0][4] == "ZM"
        with mock.patch.object(airtel, "payment_status", return_value={"status": "TIP"}):
            self.client.post("/wallet/airtel-callback/", json.dumps({"transaction": {"id": mp.reference, "status_code": "TS"}}),
                             content_type="application/json")
        assert self.bal() == 0                               # a callback alone moves nothing
        with mock.patch.object(airtel, "payment_status", return_value={"status": "TS", "airtel_money_id": "MP1"}):
            self.client.post("/wallet/airtel-callback/", json.dumps({"transaction": {"id": mp.reference}}),
                             content_type="application/json")
            payments.refresh(MobilePayment.objects.get())
        assert self.bal() == Decimal("250.00") and Transaction.objects.filter(kind=Transaction.Kind.DEPOSIT).count() == 1

    @override_settings(DEMO_PAYMENTS=False, AIRTEL={**settings.AIRTEL, "AUTO_WITHDRAW_LIMIT": 1000})
    def test_live_withdrawals_auto_pay_refund_and_approval(self):
        services.credit(self.user, 5000, Transaction.Kind.DEPOSIT)
        with mock.patch.object(airtel, "disburse", return_value={"status": "TS", "airtel_money_id": "D1"}):
            self.client.post("/wallet/withdraw/", {"method": "airtel_zm", "phone": "0977123456", "amount": "300"})
        assert MobilePayment.objects.get(amount=300).status == "success" and self.bal() == Decimal("4700.00")
        with mock.patch.object(airtel, "disburse", return_value={"status": "TF", "message": "Limit"}):
            self.client.post("/wallet/withdraw/", {"method": "airtel_zm", "phone": "0977123456", "amount": "400"})
        assert MobilePayment.objects.get(amount=400).status == "failed" and self.bal() == Decimal("4700.00")
        with mock.patch.object(airtel, "disburse") as pay:
            self.client.post("/wallet/withdraw/", {"method": "airtel_zm", "phone": "0977123456", "amount": "2000"})
        big = MobilePayment.objects.get(amount=2000)
        assert not pay.called and big.status == "approval"
        with mock.patch.object(airtel, "disburse", return_value={"status": "TS"}):
            payments.send_withdrawal(big)
        big.refresh_from_db()
        assert big.status == "success"

    @override_settings(DEMO_PAYMENTS=False)
    def test_tanzania_uses_airtel_tz(self):
        tz = player("neema", "TZ")
        self.client.force_login(tz)
        with mock.patch.object(airtel, "request_payment", return_value={"status": None, "message": ""}) as push:
            self.client.post("/wallet/deposit/", {"method": "airtel_tz", "phone": "0688123456", "amount": "5000"})
        assert push.call_args[0][4] == "TZ" and MobilePayment.objects.get().country == "TZ"
        r = self.client.post("/wallet/deposit/", {"method": "mpesa_tz", "phone": "0754123456", "amount": "5000"})
        assert MobilePayment.objects.count() == 1 and r.status_code == 200       # M-Pesa TZ: coming soon


class StakeRuleTests(TestCase):
    def setUp(self):
        self.user = player("p", "ZM")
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

    def test_match_liability_adds_up_across_currencies(self):
        m = Match.objects.create(league=League.objects.create(name="L"), home_team="A", away_team="B",
                                 kickoff=timezone.now() + timedelta(hours=2), home_odds=2, draw_odds=3, away_odds=4)
        ke = player("k", "KE")
        services.credit(ke, 100000, Transaction.Kind.DEPOSIT)
        with mock.patch.dict(sports.CFG, {"MAX_MATCH_LIABILITY": 1000}):
            sports.place_bet(self.user, 200, [{"match_id": m.id, "pick": "1"}])       # K400 = 400 base
            sports.place_bet(ke, 4000, [{"match_id": m.id, "pick": "X"}])            # KES 8,000 = 400 base
            with self.assertRaisesMessage(sports.SlipError, "Betting limit reached"):
                sports.place_bet(self.user, 200, [{"match_id": m.id, "pick": "2"}])   # +400 > 1000


@override_settings(DEFAULT_COUNTRY="KE", DEMO_PAYMENTS=False)
class LiveModeTests(TestCase):
    """With demo mode off, only networks whose keys are set take deposits; demo money can be cleared."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        self.user = get_user_model().objects.create_user("ke_live", password="pass12345")
        self.client.force_login(self.user)

    @override_settings(MPESA={**settings.MPESA, "CONSUMER_KEY": "", "CONSUMER_SECRET": ""})
    def test_unconfigured_mpesa_is_closed(self):
        from core import countries
        from wallet import payments
        m = payments.methods(countries.get("KE"))[0]
        self.assertFalse(m.deposits)
        self.assertTrue(m.withdrawals)                 # staff still pay M-Pesa withdrawals by hand
        r = self.client.get("/wallet/deposit/")
        self.assertContains(r, "open very soon")
        with self.assertRaises(payments.PaymentError):
            payments.start_deposit(self.user, "0712345678", 100, "mpesa_ke")

    @override_settings(MPESA={**settings.MPESA, "CONSUMER_KEY": "k", "CONSUMER_SECRET": "s",
                              "CALLBACK_URL": "https://x.test/wallet/mpesa/callback/"})
    def test_configured_mpesa_is_open(self):
        from core import countries
        from wallet import payments
        self.assertTrue(payments.methods(countries.get("KE"))[0].deposits)
        self.assertNotContains(self.client.get("/wallet/deposit/"), "open very soon")

    def test_clear_demo_money(self):
        from django.core.management import call_command
        from wallet import services
        from wallet.models import Transaction
        services.credit(self.user, 500, Transaction.Kind.DEPOSIT)
        call_command("clear_demo_money", stdout=open("/dev/null", "w"))
        self.assertEqual(services.get_wallet(self.user).balance, 500)       # dry run changes nothing
        call_command("clear_demo_money", "--apply", stdout=open("/dev/null", "w"))
        self.assertEqual(services.get_wallet(self.user).balance, 0)
        self.assertTrue(Transaction.objects.filter(user=self.user, kind=Transaction.Kind.ADJUSTMENT).exists())


@override_settings(DEMO_PAYMENTS=False)
class ReconcileOnPageLoadTests(TestCase):
    """A paid M-Pesa deposit whose callback never arrived is credited the next time the player opens a page."""

    def test_pending_deposit_credited_on_page_load(self):
        from django.core.cache import cache
        cache.clear()
        user = player("otieno", "KE")
        self.client.force_login(user)
        mp = MobilePayment.objects.create(user=user, direction=MobilePayment.Direction.DEPOSIT, provider="mpesa",
                                          country="KE", method="mpesa_ke", msisdn="254712345678",
                                          amount=Decimal("100"), reference="DEPTEST1", checkout_id="ws_CO_1")
        with mock.patch("wallet.mpesa.stk_query", return_value={"status": "paid", "message": "ok"}):
            self.client.get("/wallet/transactions/")
            self.client.get("/wallet/transactions/")          # throttled: no second credit
        mp.refresh_from_db()
        self.assertEqual(mp.status, MobilePayment.Status.SUCCESS)
        self.assertEqual(services.get_wallet(user).balance, Decimal("95.00"))   # 5% Kenyan excise
