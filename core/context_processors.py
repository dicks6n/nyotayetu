from datetime import datetime, time, timedelta

from django.conf import settings
from django.utils import timezone

from . import countries


QUICK = ["safari-riches", "mines", "tower", "limbo", "plinko", "chicken-cross", "roulette", "blackjack", "keno", "lucky-scratch"]


def _quick_games():
    """Highlights for the shortcut bar, side menu and the Aviator page (the lobby has all of them)."""
    from casino.views import catalogue
    by_slug = {g["slug"]: g for g in catalogue() if g["category"] != "live"}
    return [by_slug[s] for s in QUICK if s in by_slug]


def _live_count():
    from sports.models import Match
    return Match.objects.live().count()


def site(request):
    c = countries.for_request(request)
    now = timezone.localtime()
    next_monday = datetime.combine((now + timedelta(days=7 - now.weekday())).date(), time.min,
                                   tzinfo=now.tzinfo)
    ctx = {
        "SITE_NAME": settings.SITE_NAME,
        "C": c,                                   # the visitor's country (currency, scale, payment methods)
        "CURRENCY": c.currency,
        "SCALE": c.scale,
        "COUNTRY": c.name,
        "COUNTRIES": list(countries.COUNTRIES.values()),
        "DEMO_PAYMENTS": settings.DEMO_PAYMENTS,
        "MIN_DEPOSIT": c.money(settings.MIN_DEPOSIT).normalize(), "MIN_WITHDRAWAL": c.money(settings.MIN_WITHDRAWAL).normalize(),
        "MAX_WITHDRAWAL": c.money(settings.MAX_WITHDRAWAL).normalize(),
        "CASHBACK_PERCENT": settings.CASHBACK_PERCENT,
        "cashback_at": int(next_monday.timestamp() * 1000),
        "balance": None,
        "QUICK_GAMES": _quick_games(),
        "LIVE_COUNT": _live_count(),
    }
    if request.user.is_authenticated:
        from wallet.payments import reconcile_user
        from wallet.services import get_wallet
        reconcile_user(request.user)
        ctx["balance"] = get_wallet(request.user).balance
    return ctx
