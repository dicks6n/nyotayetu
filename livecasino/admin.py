from django.contrib import admin

from .models import LiveBet, LiveProvider, LiveRound, LiveTable, ProviderTransaction


@admin.register(LiveTable)
class LiveTableAdmin(admin.ModelAdmin):
    list_display = ("name", "game", "category", "min_bet", "max_bet", "betting_seconds",
                    "is_featured", "is_active", "order")
    list_editable = ("is_featured", "is_active", "order")
    prepopulated_fields = {"slug": ("name",)}
    fieldsets = (
        (None, {"fields": ("name", "slug", "tagline", "game", "category", "order", "is_active", "is_featured")}),
        ("Limits & timing", {"fields": ("min_bet", "max_bet", "betting_seconds")}),
        ("Studio table", {"fields": ("provider", "provider_game"), "classes": ("collapse",)}),
    )


@admin.register(LiveRound)
class LiveRoundAdmin(admin.ModelAdmin):
    list_display = ("table", "sequence", "betting_ends_at", "settled", "result")
    list_filter = ("table", "settled")
    readonly_fields = [f.name for f in LiveRound._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(LiveBet)
class LiveBetAdmin(admin.ModelAdmin):
    list_display = ("user", "round", "spot", "amount", "payout", "status", "created_at")
    list_filter = ("status", "round__table")
    search_fields = ("user__username",)
    readonly_fields = [f.name for f in LiveBet._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(LiveProvider)
class LiveProviderAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "enabled", "is_ready")
    readonly_fields = ("wallet_url", "secret_env")

    @admin.display(boolean=True, description="Secret set")
    def is_ready(self, obj):
        return obj.ready

    @admin.display(description="Wallet callback URL")
    def wallet_url(self, obj):
        return f"/live-casino/wallet/{obj.code}/" if obj.code else "—"

    @admin.display(description="Signing secret env var")
    def secret_env(self, obj):
        return f"LIVE_PROVIDER_{obj.code.upper().replace('-', '_')}_SECRET" if obj.code else "—"


@admin.register(ProviderTransaction)
class ProviderTransactionAdmin(admin.ModelAdmin):
    list_display = ("provider", "transaction_id", "kind", "user", "amount", "round_id", "rolled_back", "created_at")
    list_filter = ("provider", "kind", "rolled_back")
    search_fields = ("transaction_id", "round_id", "user__username")
    readonly_fields = [f.name for f in ProviderTransaction._meta.fields]
