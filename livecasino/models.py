"""
Live casino.

* In-house tables (roulette, baccarat, sic bo, andar bahar) run shared, time-driven rounds:
  everyone at a table sees the same countdown and the same result.
* Provider tables (real dealers streamed from a licensed studio) are launched in an iframe and
  pay through the seamless-wallet callback in providers.py.
"""
from decimal import Decimal

from django.conf import settings
from django.db import models


class LiveProvider(models.Model):
    """A licensed live-dealer studio. Its signing secret comes from the environment, never the DB."""
    code = models.SlugField(unique=True, help_text="Used in the wallet callback URL and env var name")
    name = models.CharField(max_length=60)
    launch_url = models.CharField(max_length=500, help_text=(
        "Template with {token}, {game}, {currency}, {lang}, {lobby} — e.g. "
        "https://studio.example/launch?token={token}&table={game}&currency={currency}"))
    enabled = models.BooleanField(default=False)

    def __str__(self):
        return self.name

    @property
    def secret(self):
        import os
        return os.environ.get(f"LIVE_PROVIDER_{self.code.upper().replace('-', '_')}_SECRET", "")

    @property
    def ready(self):
        return self.enabled and bool(self.secret)


class LiveTable(models.Model):
    class Game(models.TextChoices):
        ROULETTE = "roulette", "Roulette"
        BACCARAT = "baccarat", "Baccarat"
        SICBO = "sicbo", "Sic Bo"
        ANDAR_BAHAR = "andar_bahar", "Andar Bahar"
        PROVIDER = "provider", "Provider table"

    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=60)
    tagline = models.CharField(max_length=120, blank=True)
    game = models.CharField(max_length=12, choices=Game.choices)
    provider = models.ForeignKey(LiveProvider, null=True, blank=True, on_delete=models.CASCADE, related_name="tables")
    provider_game = models.CharField(max_length=80, blank=True, help_text="The studio's table / game id")
    category = models.CharField(max_length=20, default="roulette",
                                help_text="Lobby rail: roulette, cards, dice, shows")
    min_bet = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("20"))
    max_bet = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("100000"))
    betting_seconds = models.PositiveSmallIntegerField(default=15)
    is_active = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=False)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.name

    @property
    def in_house(self):
        return self.game != self.Game.PROVIDER


class LiveRound(models.Model):
    table = models.ForeignKey(LiveTable, on_delete=models.CASCADE, related_name="rounds")
    sequence = models.PositiveIntegerField()
    server_seed = models.CharField(max_length=64)          # revealed after the round
    seed_hash = models.CharField(max_length=64)            # sha256(server_seed), shown while betting
    result = models.JSONField(default=dict)
    betting_ends_at = models.DateTimeField()
    settles_at = models.DateTimeField()                    # reveal animation over -> bets paid
    next_round_at = models.DateTimeField()
    settled = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-sequence"]
        constraints = [models.UniqueConstraint(fields=["table", "sequence"], name="unique_live_round")]
        indexes = [models.Index(fields=["table", "-sequence"])]

    def __str__(self):
        return f"{self.table} #{self.sequence}"

    def phase(self, now):
        if now < self.betting_ends_at:
            return "betting"
        if now < self.settles_at:
            return "revealing"
        return "result"


class LiveBet(models.Model):
    """One spot on the layout (e.g. "red", "n:17", "banker") for one player in one round."""
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        WON = "won", "Won"
        LOST = "lost", "Lost"
        PUSH = "push", "Push"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="live_bets")
    round = models.ForeignKey(LiveRound, on_delete=models.CASCADE, related_name="bets")
    spot = models.CharField(max_length=40)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    payout = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "round", "spot"], name="one_live_bet_per_spot")]

    def __str__(self):
        return f"{self.user} {self.amount} on {self.spot} ({self.round})"


class ProviderSession(models.Model):
    token = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="live_sessions")
    provider = models.ForeignKey(LiveProvider, on_delete=models.CASCADE)
    table = models.ForeignKey(LiveTable, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(auto_now=True)


class ProviderTransaction(models.Model):
    """Every wallet call from a studio, keyed by its transaction id so retries are idempotent."""
    class Kind(models.TextChoices):
        DEBIT = "debit", "Debit (bet)"
        CREDIT = "credit", "Credit (win)"
        ROLLBACK = "rollback", "Rollback (refund)"

    provider = models.ForeignKey(LiveProvider, on_delete=models.PROTECT, related_name="transactions")
    transaction_id = models.CharField(max_length=100)
    kind = models.CharField(max_length=8, choices=Kind.choices)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    round_id = models.CharField(max_length=100, blank=True)
    ref_transaction_id = models.CharField(max_length=100, blank=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    wallet_tx = models.ForeignKey("wallet.Transaction", null=True, blank=True, on_delete=models.PROTECT)
    rolled_back = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["provider", "transaction_id"], name="unique_provider_tx")]
