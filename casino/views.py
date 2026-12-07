import json
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from aviator.engine import mask
from core import countries
from wallet.services import get_wallet

from . import arcade, games, services
from .models import CasinoBet, SeedPair

CFG = settings.CASINO

GAMES = [
    {"slug": "dice", "name": "Dice", "icon": "🎲", "url": "casino:dice", "tag": "Pick your odds",
     "blurb": "Roll over or under your target. Lower chance, bigger multiplier.", "hue": 0},
    {"slug": "mines", "name": "Mines", "icon": "💎", "url": "casino:mines", "tag": "Up to 24 mines",
     "blurb": "Uncover gems, dodge the mines, cash out whenever you like.", "hue": 140},
    {"slug": "plinko", "name": "Plinko", "icon": "🔮", "url": "casino:plinko", "tag": f"Up to {games.plinko_table(16, 'high')[0]:,}x",
     "blurb": "Drop enchanted orbs through the pegs into a multiplier.", "hue": 0},
    {"slug": "wheel", "name": "Wheel", "icon": "🎡", "url": "casino:wheel", "tag": f"Up to {games.wheel_table('high')[-1]}x",
     "blurb": "Spin the wheel of fortune. Choose low, medium or high risk.", "hue": 140},
    {"slug": "roulette", "name": "Roulette", "icon": "🎯", "url": "casino:roulette", "tag": "Single zero · 35:1",
     "blurb": "European roulette. Spread chips across numbers, colours, dozens and columns.", "hue": 0},
    {"slug": "blackjack", "name": "Blackjack", "icon": "🃏", "url": "casino:blackjack", "tag": "Blackjack pays 3:2",
     "blurb": "Beat the dealer to 21. Hit, stand, double or split.", "hue": 140},
    {"slug": "baccarat", "name": "Baccarat", "icon": "👑", "url": "casino:baccarat", "tag": "Tie pays 8:1",
     "blurb": "Player, Banker or Tie — the elegant classic, dealt in an instant.", "hue": 0},
]


def _ctx(request, game, **extra):
    return {"game": next(g for g in GAMES if g["slug"] == game), "cfg": CFG,
            "rtp": 100 - CFG["HOUSE_EDGE_PERCENT"], **extra}


# ----------------------------------------------------------------------------- pages
CATEGORIES = [("all", "🔥 All games"), ("crash", "✈️ Crash"), ("slots", "🎰 Slots"), ("live", "🎥 Live"),
              ("originals", "💎 Originals"), ("table", "🃏 Table & cards"), ("dice", "🎲 Dice"),
              ("lotto", "🎟️ Lotto & scratch"), ("racing", "🏇 Racing")]
CLASSIC_CATEGORY = {"dice": "originals", "mines": "originals", "plinko": "originals", "wheel": "originals",
                    "roulette": "table", "blackjack": "table", "baccarat": "table"}


def catalogue():
    """Every game on the site, for the lobby: Aviator, the classic casino games, the arcade and live tables."""
    from django.urls import reverse
    from livecasino.models import LiveTable
    edge = 100 - CFG["HOUSE_EDGE_PERCENT"]
    games = [{"slug": "aviator", "name": "Aviator", "icon": "✈️", "tag": "Live multiplayer crash", "hue": 20,
              "category": "crash", "href": reverse("core:home"), "badge": "HOT",
              "blurb": "Cash out before the plane flies away."}]
    games += [{**g, "category": CLASSIC_CATEGORY[g["slug"]], "href": reverse(g["url"]), "badge": "",
               "rtp": edge} for g in GAMES]
    games += [{**arcade_card(g), "href": arcade_card(g)["url"], "badge": "NEW"} for g in arcade.REGISTRY.values()]
    icons = {"roulette": "🎡", "baccarat": "👑", "sicbo": "🎲", "andar_bahar": "🃏"}
    games += [{"slug": t.slug, "name": t.name, "icon": icons.get(t.game, "🎥"), "tag": "Live · shared rounds", "hue": 150,
               "category": "live", "href": reverse("live:table", args=[t.slug]), "badge": "LIVE", "blurb": t.tagline}
              for t in LiveTable.objects.filter(is_active=True).exclude(game=LiveTable.Game.PROVIDER)]
    return games


def lobby(request):
    games = catalogue()
    counts = {key: (len(games) if key == "all" else sum(g["category"] == key for g in games)) for key, _ in CATEGORIES}
    return render(request, "casino/lobby.html", {
        "games": games, "categories": [(k, label, counts[k]) for k, label in CATEGORIES if counts[k]],
        "active": request.GET.get("cat", "all"), "total": len(games)})


def dice(request):
    return render(request, "casino/dice.html", _ctx(request, "dice", min_chance=games.DICE_MIN_CHANCE,
                                                    max_chance=games.DICE_MAX_CHANCE))


def mines(request):
    return render(request, "casino/mines.html", _ctx(request, "mines"))


def plinko(request):
    tables = {f"{r}-{k}": [str(m) for m in games.plinko_table(r, k)]
              for r in games.PLINKO_ROWS for k in games.PLINKO_RISKS}
    return render(request, "casino/plinko.html", _ctx(request, "plinko", tables=tables))


def wheel(request):
    tables = {k: [str(m) for m in games.wheel_table(k)] for k in games.WHEEL_RISKS}
    return render(request, "casino/wheel.html", _ctx(request, "wheel", tables=tables))


def roulette(request):
    return render(request, "casino/roulette.html", _ctx(request, "roulette", red=sorted(games.ROULETTE_RED)))


def baccarat(request):
    return render(request, "casino/baccarat.html", _ctx(request, "baccarat"))


def blackjack(request):
    return render(request, "casino/blackjack.html", _ctx(request, "blackjack"))


@login_required
def fairness(request):
    if request.method == "POST":
        try:
            old, new = services.rotate_seed(request.user, request.POST.get("client_seed", ""))
            messages.success(request, "New seed pair is active — your previous server seed is now revealed.")
        except services.CasinoError as exc:
            messages.error(request, str(exc))
        return redirect("casino:fairness")
    return render(request, "casino/fairness.html", {
        "active": services.active_seed(request.user),
        "revealed": SeedPair.objects.filter(user=request.user, active=False)[:10],
        "edge": CFG["HOUSE_EDGE_PERCENT"],
    })


# ----------------------------------------------------------------------------- JSON API
def serialize(bet, viewer=None):
    data = {
        "id": bet.id, "game": bet.game, "amount": str(bet.amount), "multiplier": str(bet.multiplier),
        "payout": str(bet.payout), "status": bet.status, "params": bet.params,
        "player": bet.user.username if viewer and bet.user_id == viewer.id else mask(bet.user.username),
        "mine": bool(viewer and bet.user_id == viewer.id), "nonce": bet.nonce,
        "created_at": bet.created_at.isoformat(),
    }
    result = dict(bet.result)
    if bet.game == CasinoBet.Game.BLACKJACK:
        result.pop("shoe", None)
        result.pop("idx", None)
        result["hands"] = [{**h, "total": services.bj_total(h["cards"])} for h in result["hands"]]
        if bet.status == CasinoBet.Status.ACTIVE:
            result["dealer"] = result["dealer"][:1]   # hole card stays face down
        result["dealer_total"] = services.bj_total(result["dealer"])
        if bet.status == CasinoBet.Status.ACTIVE and result["current"] < len(result["hands"]):
            h = result["hands"][result["current"]]
            two = len(h["cards"]) == 2 and not h["split_aces"]
            data["can"] = {"double": two, "split": two and len(result["hands"]) == 1 and
                           games.bj_card_value(h["cards"][0]) == games.bj_card_value(h["cards"][1])}
    if bet.game == CasinoBet.Game.MINES:
        if bet.status == CasinoBet.Status.ACTIVE:
            result.pop("positions", None)   # never leak mine locations mid-game
            n = len(result["revealed"])
            data["next_multiplier"] = str(games.mines_multiplier(bet.params["mines"], n + 1)) \
                if n < games.MINES_TILES - bet.params["mines"] else None
    game = arcade.REGISTRY.get(bet.game)
    if game is not None and game.kind == "steps":
        done = bet.status != CasinoBet.Status.ACTIVE
        result = game.public(bet.result, bet.params, done)   # unplayed outcomes stay secret until the end
        if not done and hasattr(game, "mult_at"):
            data["next_multiplier"] = str(game.mult_at(bet.params, bet.result["step"] + 1))
    data["result"] = result
    return data


def api(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({"error": "Please log in to play", "login": True}, status=401)
        try:
            data = json.loads(request.body or "{}") if request.method == "POST" else request.GET
            bet = view(request, data)
        except (services.CasinoError, ValueError, TypeError, KeyError) as exc:
            return JsonResponse({"error": str(exc) or "Invalid request"}, status=400)
        except json.JSONDecodeError:
            return JsonResponse({"error": "Bad request"}, status=400)
        return JsonResponse({"bet": serialize(bet, request.user) if bet else None,
                             "balance": str(get_wallet(request.user).balance)})
    return wrapped


@require_POST
@api
def api_dice(request, d):
    return services.play_dice(request.user, d.get("amount"), d.get("target"), bool(d.get("over", True)))


@require_POST
@api
def api_plinko(request, d):
    return services.play_plinko(request.user, d.get("amount"), d.get("rows", 12), d.get("risk", "medium"))


@require_POST
@api
def api_wheel(request, d):
    return services.play_wheel(request.user, d.get("amount"), d.get("risk", "medium"))


@require_POST
@api
def api_mines_start(request, d):
    return services.mines_start(request.user, d.get("amount"), d.get("mines", 3))


@require_POST
@api
def api_mines_reveal(request, d):
    return services.mines_reveal(request.user, d.get("tile"))


@require_POST
@api
def api_mines_cashout(request, d):
    return services.mines_cashout(request.user)


@require_POST
@api
def api_roulette(request, d):
    return services.play_roulette(request.user, d.get("chips"))


@require_POST
@api
def api_baccarat(request, d):
    return services.play_baccarat(request.user, d.get("bets"))


@require_POST
@api
def api_blackjack_deal(request, d):
    return services.bj_start(request.user, d.get("amount"))


@require_POST
@api
def api_blackjack_action(request, d):
    return services.bj_action(request.user, d.get("action"))


@require_GET
@api
def api_blackjack_state(request, d):
    return services.active_blackjack(request.user)


@require_GET
@api
def api_mines_state(request, d):
    return services.active_mines(request.user)


@require_GET
def api_feed(request):
    """Recent settled bets for a game (all players, masked) plus the viewer's own."""
    game = request.GET.get("game")
    qs = CasinoBet.objects.exclude(status=CasinoBet.Status.ACTIVE).select_related("user")
    if game in CasinoBet.Game.values or game in arcade.REGISTRY:
        qs = qs.filter(game=game)
    viewer = request.user if request.user.is_authenticated else None
    mine = qs.filter(user=viewer)[:15] if viewer else []
    return JsonResponse({"all": [serialize(b, viewer) for b in qs[:20]],
                         "mine": [serialize(b, viewer) for b in mine]})


# ----------------------------------------------------------------------------- Arcade games (casino/arcade.py)
def arcade_card(g):
    return {"slug": g.slug, "name": g.name, "icon": g.icon, "tag": g.tag, "blurb": g.blurb, "hue": g.hue,
            "category": g.category, "family": g.family, "kind": g.kind, "url": f"/casino/play/{g.slug}/"}


def arcade_page(request, slug):
    g = arcade.REGISTRY.get(slug)
    if g is None:
        from django.http import Http404
        raise Http404("Unknown game")
    rtp = round(g.rtp() * 100, 2)
    c = countries.for_request(request)
    return render(request, "casino/arcade.html", {
        "game": arcade_card(g), "cfg": CFG, "rtp": f"{rtp:g}",
        "config": {"slug": g.slug, "name": g.name, "family": g.family, "kind": g.kind, "info": g.info(),
                   "minBet": float(c.money(CFG["MIN_BET"])), "maxBet": float(c.money(CFG["MAX_BET"]))}})


def _arcade_api(fn):
    @wraps(fn)
    def wrapped(request, slug):
        if not request.user.is_authenticated:
            return JsonResponse({"error": "Please log in to play", "login": True}, status=401)
        try:
            data = json.loads(request.body or "{}") if request.method == "POST" else {}
            bet = fn(request, slug, data)
        except (services.CasinoError, ValueError, TypeError, KeyError) as exc:
            return JsonResponse({"error": str(exc) or "Invalid request"}, status=400)
        return JsonResponse({"bet": serialize(bet, request.user) if bet else None,
                             "balance": str(get_wallet(request.user).balance)})
    return wrapped


@require_POST
@_arcade_api
def api_arcade_play(request, slug, d):
    return services.arcade_play(request.user, slug, d.get("amount"), d.get("params"))


@require_POST
@_arcade_api
def api_arcade_start(request, slug, d):
    return services.arcade_start(request.user, slug, d.get("amount"), d.get("params"))


@require_POST
@_arcade_api
def api_arcade_act(request, slug, d):
    return services.arcade_act(request.user, slug, d.get("action", ""), d.get("data") or {})


@require_POST
@_arcade_api
def api_arcade_cashout(request, slug, d):
    return services.arcade_cashout(request.user, slug)


@_arcade_api
def api_arcade_state(request, slug, d):
    return services.arcade_active(request.user, slug)
