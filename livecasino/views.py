import json

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from core import countries
from wallet.services import get_wallet

from . import engine, games, providers
from .models import LiveProvider, LiveTable

CHIPS = [1, 5, 10, 50, 100, 500, 1000, 5000]
CATEGORIES = [("roulette", "🎡 Roulette"), ("cards", "🃏 Card tables"), ("dice", "🎲 Dice"), ("shows", "🎪 Game shows")]


def _tables():
    """Active in-house tables plus provider tables whose studio is connected."""
    return [t for t in LiveTable.objects.filter(is_active=True).select_related("provider")
            if t.in_house or (t.provider and t.provider.ready)]


def lobby(request):
    tables = _tables()
    house = [t for t in tables if t.in_house]
    featured = [t for t in house if t.is_featured] or house[:3]
    rails = [(key, label, [t for t in tables if t.category == key]) for key, label in CATEGORIES]
    from django.urls import reverse
    c = countries.for_request(request)
    featured_json = [{"slug": t.slug, "name": t.name, "tagline": t.tagline, "url": reverse("live:table", args=[t.slug]),
                      "limits": f"{c.fmt(c.money(t.min_bet))} – {c.money(t.max_bet):,.0f}",
                      "game": t.game} for t in featured]
    return render(request, "livecasino/lobby.html", {
        "tables": tables, "featured": featured, "featured_json": featured_json, "rails": [r for r in rails if r[2]],
        "studio_missing": not any(not t.in_house for t in tables),
    })


def _viewer(request):
    if not request.session.session_key:
        request.session.save()
    return request.session.session_key


def table(request, slug):
    t = get_object_or_404(LiveTable, slug=slug, is_active=True)
    if not t.in_house:
        return provider_launch(request, t)
    c = countries.for_request(request)
    return render(request, "livecasino/table.html", {
        "t": t, "rtp": games.rtp_table(t.game),
        "config": {"slug": t.slug, "game": t.game, "name": t.name, "min": float(c.money(t.min_bet)),
                   "max": float(c.money(t.max_bet)), "chips": [x * c.scale for x in CHIPS if x <= t.max_bet],
                   "betting": t.betting_seconds,
                   "red": sorted(games.RED), "wheel": games.WHEEL, "total_pays": games.TOTAL_PAYS,
                   "loggedIn": request.user.is_authenticated},
    })


@login_required
def provider_launch(request, t):
    if not (t.provider and t.provider.ready):
        raise Http404("This studio isn't connected")
    session = providers.new_session(request.user, t.provider, t)
    return render(request, "livecasino/provider.html", {"t": t, "url": providers.launch_url(session, request)})


# ---------------------------------------------------------------------------- JSON
def api_lobby(request):
    return JsonResponse({"tables": [engine.lobby_card(t) for t in _tables() if t.in_house]})


def api_state(request, slug):
    t = get_object_or_404(LiveTable, slug=slug, is_active=True)
    if not t.in_house:
        raise Http404
    data = engine.state(t, request.user, _viewer(request))
    if request.user.is_authenticated:
        data["balance"] = str(get_wallet(request.user).balance)
    return JsonResponse(data)


@require_POST
def api_bet(request, slug):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Please log in to play", "login": True}, status=401)
    t = get_object_or_404(LiveTable, slug=slug, is_active=True)
    try:
        body = json.loads(request.body or "{}")
        spots = engine.place(request.user, t, body["round"], body.get("spots") or {})
    except (engine.LiveError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse({"error": str(exc) or "Invalid bet", "balance": str(get_wallet(request.user).balance)},
                            status=400)
    return JsonResponse({"spots": spots, "balance": str(get_wallet(request.user).balance)})


def round_detail(request, slug, seq):
    """Fairness check: seed + result of a finished round."""
    t = get_object_or_404(LiveTable, slug=slug)
    rnd = get_object_or_404(t.rounds, sequence=seq, settled=True)
    return JsonResponse({"table": t.slug, "round": rnd.sequence, "seed_hash": rnd.seed_hash,
                         "server_seed": rnd.server_seed, "result": rnd.result,
                         "verify": f'HMAC_SHA256(server_seed, "{t.slug}:{rnd.sequence}:<cursor>") → floats'})


@csrf_exempt
@require_POST
def wallet_callback(request, code):
    provider = get_object_or_404(LiveProvider, code=code)
    return JsonResponse(providers.handle(provider, request.body, request.headers.get("X-Signature", "")))
