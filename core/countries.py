"""
The three markets: Kenya, Tanzania and Zambia.

Every money limit in settings (AVIATOR, CASINO, SPORTS, LIVE_CASINO, MIN_DEPOSIT, ...) is written in BASE UNITS.
A country turns base units into its own currency with `scale` (Zambia 1 = kwacha, Kenya 20 = shillings,
Tanzania 100 = Tanzanian shillings), so one set of limits works everywhere and the same chip ladder feels
natural in each currency. A player's wallet is always in their own country's currency.

Taxes are per country and come from the environment, because they change with each budget. Confirm current
rates with KRA (Kenya), TRA (Tanzania) and ZRA (Zambia) before taking real money.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from decimal import Decimal

from django.conf import settings


def _pct(name, default):
    return float(os.environ.get(name, default))


@dataclass(frozen=True)
class Country:
    code: str
    name: str
    flag: str
    currency: str          # ISO code, also what the payment APIs expect
    symbol: str            # shown to players
    dial: str              # international dialling code
    scale: int             # base units -> local currency
    min_stake: int         # legal minimum stake, local currency
    timezone: str
    league_country: str    # its football is pinned first for players from here
    mobile_prefixes: tuple  # first two digits of the 9-digit national number
    methods: tuple          # payment methods, in display order
    tax_authority: str
    deposit_tax: float = 0.0
    withdrawal_tax: float = 0.0
    tagline: str = ""
    extra: dict = field(default_factory=dict)

    # ---- money
    def money(self, base) -> Decimal:
        """Base units -> this country's currency."""
        return (Decimal(str(base)) * self.scale).quantize(Decimal("0.01"))

    def fmt(self, amount) -> str:
        v = Decimal(str(amount))
        return f"{self.currency} {v:,.0f}" if v == v.to_integral() else f"{self.currency} {v:,.2f}"

    # ---- phones
    def normalize(self, raw) -> str:
        """Any local / international format -> '<dial><9 digits>'. ValueError if it isn't a mobile here."""
        digits = re.sub(r"[\s\-()]", "", str(raw or ""))
        m = re.match(rf"^(?:\+?{self.dial}|0)?(\d{{9}})$", digits)
        if not m or m.group(1)[:2] not in self.mobile_prefixes:
            example = {"KE": "0712 345 678", "TZ": "0754 123 456", "ZM": "0977 123 456"}[self.code]
            raise ValueError(f"Enter a {self.name} mobile number, e.g. {example}")
        return self.dial + m.group(1)

    def method(self, key):
        return next((m for m in self.methods if m.key == key), None)


@dataclass(frozen=True)
class Method:
    key: str              # mpesa_ke, airtel_zm, ...
    name: str             # "M-Pesa"
    provider: str         # mpesa | airtel | manual
    prefixes: tuple       # national-number prefixes this network serves
    deposits: bool = True
    withdrawals: bool = True
    note: str = ""

    def accepts(self, number) -> bool:
        return number[-9:][:2] in self.prefixes


SAFARICOM = ("70", "71", "72", "74", "75", "76", "79", "11")      # M-Pesa Kenya (Safaricom ranges)
KE_MOBILE = SAFARICOM + ("73", "78", "10", "77")                  # + Airtel Kenya, Telkom
TZ_AIRTEL = ("68", "69", "78")
TZ_VODACOM = ("74", "75", "76")
TZ_MIXX = ("65", "67", "71", "77")
TZ_MOBILE = TZ_AIRTEL + TZ_VODACOM + TZ_MIXX + ("61", "62", "73")
ZM_AIRTEL = ("97", "77", "57")
ZM_MOBILE = ZM_AIRTEL + ("96", "76", "95", "75")


COUNTRIES = {
    "KE": Country(
        code="KE", name="Kenya", flag="🇰🇪", currency="KES", symbol="KSh", dial="254", scale=20, min_stake=20,
        timezone="Africa/Nairobi", league_country="Kenya", mobile_prefixes=KE_MOBILE,
        methods=(Method("mpesa_ke", "M-Pesa", "mpesa", SAFARICOM, withdrawals=True,
                        note="Lipa na M-Pesa — PIN prompt on your phone"),),
        tax_authority="KRA", deposit_tax=_pct("KE_DEPOSIT_TAX_PERCENT", "5"),
        withdrawal_tax=_pct("KE_WITHDRAWAL_TAX_PERCENT", "5"), tagline="Karibu"),
    "TZ": Country(
        code="TZ", name="Tanzania", flag="🇹🇿", currency="TZS", symbol="TSh", dial="255", scale=100, min_stake=100,
        timezone="Africa/Dar_es_Salaam", league_country="Tanzania", mobile_prefixes=TZ_MOBILE,
        methods=(Method("airtel_tz", "Airtel Money", "airtel", TZ_AIRTEL),
                 Method("mpesa_tz", "M-Pesa (Vodacom)", "manual", TZ_VODACOM, deposits=False, withdrawals=False,
                        note="Coming soon"),
                 Method("mixx_tz", "Mixx by Yas", "manual", TZ_MIXX, deposits=False, withdrawals=False,
                        note="Coming soon")),
        tax_authority="TRA", deposit_tax=_pct("TZ_DEPOSIT_TAX_PERCENT", "0"),
        withdrawal_tax=_pct("TZ_WITHDRAWAL_TAX_PERCENT", "0"), tagline="Karibu"),
    "ZM": Country(
        code="ZM", name="Zambia", flag="🇿🇲", currency="ZMW", symbol="K", dial="260", scale=1, min_stake=1,
        timezone="Africa/Lusaka", league_country="Zambia", mobile_prefixes=ZM_MOBILE,
        methods=(Method("airtel_zm", "Airtel Money", "airtel", ZM_AIRTEL),),
        tax_authority="ZRA", deposit_tax=_pct("ZM_DEPOSIT_TAX_PERCENT", "0"),
        withdrawal_tax=_pct("ZM_WITHDRAWAL_TAX_PERCENT", "0"), tagline="Mwaiseni"),
}
CHOICES = [(c.code, f"{c.flag} {c.name}") for c in COUNTRIES.values()]


def default_code() -> str:
    return getattr(settings, "DEFAULT_COUNTRY", "KE")


def get(code) -> Country:
    return COUNTRIES.get(code) or COUNTRIES[default_code()]


def for_user(user) -> Country:
    profile = getattr(user, "profile", None) if user is not None and getattr(user, "is_authenticated", False) else None
    return get(getattr(profile, "country", None))


def for_request(request) -> Country:
    if request.user.is_authenticated:
        return for_user(request.user)
    return get(request.session.get("country") or request.COOKIES.get("country"))


def money(user, base) -> Decimal:
    """Base units -> the user's currency (limits, caps, chip values)."""
    return for_user(user).money(base)
