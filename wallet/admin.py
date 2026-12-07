from django.contrib import admin

from django.utils import timezone

from . import services
from . import payments
from .models import MobilePayment, TaxRecord, Transaction, Wallet


@admin.register(Wallet)
class WalletAdmin(admin.ModelAdmin):
    list_display = ("user", "balance", "updated_at")
    search_fields = ("user__username",)
    readonly_fields = ("balance",)


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ("created_at", "user", "kind", "status", "amount", "balance_after", "reference")
    list_filter = ("kind", "status", "created_at")
    search_fields = ("user__username", "reference")
    actions = ["mark_completed", "refund_withdrawals"]

    @admin.action(description="Mark selected as completed (e.g. withdrawals paid)")
    def mark_completed(self, request, queryset):
        queryset.update(status=Transaction.Status.COMPLETED)

    @admin.action(description="Withdrawal failed: refund the player (cancels any tax on it)")
    def refund_withdrawals(self, request, queryset):
        n = sum(services.refund_withdrawal(tx) for tx in queryset.filter(kind=Transaction.Kind.WITHDRAWAL))
        self.message_user(request, f"Refunded {n} withdrawal(s).")


@admin.register(TaxRecord)
class TaxRecordAdmin(admin.ModelAdmin):
    list_display = ("created_at", "user", "kind", "base_amount", "rate_percent", "tax_amount", "net_amount",
                    "voided", "remitted_at", "remittance_ref")
    list_filter = ("kind", "voided", ("remitted_at", admin.EmptyFieldListFilter))
    search_fields = ("user__username", "remittance_ref", "transaction__reference")
    readonly_fields = ("user", "kind", "transaction", "base_amount", "rate_percent", "tax_amount", "net_amount", "voided")
    actions = ["mark_remitted"]

    @admin.action(description="Mark selected as remitted to the tax authority (today)")
    def mark_remitted(self, request, queryset):
        n = queryset.filter(remitted_at__isnull=True, voided=False).update(remitted_at=timezone.now())
        self.message_user(request, f"{n} record(s) marked as remitted. Add the payment reference on each.")


@admin.register(MobilePayment)
class MobilePaymentAdmin(admin.ModelAdmin):
    list_display = ("created_at", "user", "country", "method", "direction", "status", "amount", "msisdn", "reference",
                    "provider_ref", "message")
    list_filter = ("direction", "status", "country", "method")
    search_fields = ("user__username", "msisdn", "reference", "provider_ref", "checkout_id")
    readonly_fields = [f.name for f in MobilePayment._meta.fields]
    actions = ["approve_and_pay", "mark_paid", "check_status"]

    def has_add_permission(self, request):
        return False

    @admin.action(description="Airtel: approve & send selected withdrawals")
    def approve_and_pay(self, request, queryset):
        done = [payments.send_withdrawal(mp) for mp in queryset.filter(
            direction=MobilePayment.Direction.WITHDRAWAL, provider="airtel",
            status__in=[MobilePayment.Status.APPROVAL, MobilePayment.Status.PENDING], provider_ref="")]
        paid = sum(mp.status == MobilePayment.Status.SUCCESS for mp in done)
        self.message_user(request, f"Sent {len(done)} Airtel withdrawal(s); {paid} confirmed paid so far.")

    @admin.action(description="M-Pesa / manual: I have sent the money — mark selected withdrawals paid")
    def mark_paid(self, request, queryset):
        done = [payments.mark_paid_manually(mp) for mp in queryset.filter(
            direction=MobilePayment.Direction.WITHDRAWAL, status=MobilePayment.Status.APPROVAL)]
        self.message_user(request, f"Marked {len(done)} withdrawal(s) as paid. Put the M-Pesa receipt in your records.")

    @admin.action(description="Check status with the network")
    def check_status(self, request, queryset):
        for mp in queryset.filter(status=MobilePayment.Status.PENDING):
            payments.refresh(mp)
        self.message_user(request, "Status refreshed.")
