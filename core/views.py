from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Max, Sum
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.utils import timezone

from aviator.models import AviatorBet
from aviator.views import play
from core import countries


def home(request):
    return play(request)


def promos(request):
    return render(request, "core/promos.html", {
        "referral_bonus": countries.for_request(request).money(settings.REFERRAL_BONUS).normalize(),
    })


def leaderboard(request):
    period = request.GET.get("period", "week")
    since = timezone.now() - {"day": timedelta(days=1), "week": timedelta(days=7),
                              "month": timedelta(days=30)}.get(period, timedelta(days=7))
    c = countries.for_request(request)                 # amounts only compare within one currency
    won = AviatorBet.objects.filter(status=AviatorBet.Status.WON, created_at__gte=since, user__profile__country=c.code)
    top_wins = won.select_related("user", "round").order_by("-payout")[:20]
    top_multipliers = won.select_related("user", "round").order_by("-cashed_out_at", "-payout")[:20]
    top_players = (won.values("user__username").annotate(total=Sum("payout"), wins=Count("id"),
                                                         best=Max("cashed_out_at")).order_by("-total")[:20])
    return render(request, "core/leaderboard.html", {
        "period": period, "top_wins": top_wins, "top_multipliers": top_multipliers, "top_players": top_players,
    })


@login_required
def referral(request):
    profile = request.user.profile
    referrals = request.user.referrals.select_related("user").order_by("-created_at")
    return render(request, "core/referral.html", {
        "link": request.build_absolute_uri(f"/accounts/register/?ref={profile.referral_code}"),
        "referrals": referrals,
        "rewarded": referrals.filter(referral_rewarded=True).count(),
        "bonus": countries.for_request(request).money(settings.REFERRAL_BONUS).normalize(),
    })


def help_page(request):
    return render(request, "core/help.html", {
        "aviator": settings.AVIATOR, "min_withdrawal": countries.for_request(request).money(settings.MIN_WITHDRAWAL).normalize(),
        "rtp": 100 - settings.AVIATOR["HOUSE_EDGE_PERCENT"],
    })


@require_POST
def set_country(request):
    """Visitors choose Kenya, Tanzania or Zambia (currency, payment methods, home league). A player's own
    account keeps the country it was opened in, because their wallet is in that currency."""
    code = request.POST.get("country", "")
    nxt = request.POST.get("next") or "/"
    if not url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        nxt = "/"
    resp = redirect(nxt)
    if code in countries.COUNTRIES and not request.user.is_authenticated:
        request.session["country"] = code
        resp.set_cookie("country", code, max_age=365 * 24 * 3600, samesite="Lax")
    return resp
