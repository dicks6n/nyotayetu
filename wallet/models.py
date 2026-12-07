from decimal import Decimal

from django.conf import settings
from django.db import models


class Wallet(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wallet")
    balance = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user} — {self.balance}"


class Transaction(models.Model):
    class Kind(models.TextChoices):
        DEPOSIT = "deposit", "Deposit"
        WITHDRAWAL = "withdrawal", "Withdrawal"
        AVIATOR_BET = "aviator_bet", "Aviator bet"
        AVIATOR_WIN = "aviator_win", "Aviator win"
        AVIATOR_REFUND = "aviator_refund", "Aviator refund"
        SPORTS_BET = "sports_bet", "Sports bet"
        SPORTS_WIN = "sports_win", "Sports win"
        SPORTS_REFUND = "sports_refund", "Sports refund"
        CASINO_BET = "casino_bet", "Casino bet"
        CASINO_WIN = "casino_win", "Casino win"
        LIVE_BET = "live_bet", "Live casino bet"
        LIVE_WIN = "live_win", "Live casino win"
        LIVE_REFUND = "live_refund", "Live casino refund"
        BONUS = "bonus", "Bonus"
        CASHBACK = "cashback", "Cashback"
        EXCISE_DUTY = "excise_duty", "Deposit tax"
        ADJUSTMENT = "adjustment", "Balance adjustment"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="transactions")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.COMPLETED)
    # Positive = money in, negative = money out.
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    balance_after = models.DecimalField(max_digits=14, decimal_places=2)
    reference = models.CharField(max_length=64, blank=True)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "kind", "created_at"])]

    def __str__(self):
        return f"{self.get_kind_display()} {self.amount} ({self.user})"

    @property
    def is_credit(self):
        return self.amount >= 0


class TaxRecord(models.Model):
    """Tax collected on behalf of the tax authority (settings.TAX). Not house money: it is owed until remitted."""
    class Kind(models.TextChoices):
        EXCISE = "excise", "Tax on deposit"
        WHT = "wht", "Withholding tax on withdrawal"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="tax_records")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    transaction = models.ForeignKey(Transaction, on_delete=models.PROTECT, related_name="tax_records")
    base_amount = models.DecimalField(max_digits=14, decimal_places=2, help_text="Gross deposit / withdrawal")
    rate_percent = models.DecimalField(max_digits=5, decimal_places=2)
    tax_amount = models.DecimalField(max_digits=14, decimal_places=2)
    net_amount = models.DecimalField(max_digits=14, decimal_places=2, help_text="Credited to wallet / paid to Airtel Money")
    voided = models.BooleanField(default=False, help_text="Withdrawal failed and was refunded — nothing owed")
    remitted_at = models.DateTimeField(null=True, blank=True)
    remittance_ref = models.CharField(max_length=64, blank=True, help_text="Tax authority payment reference")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["kind", "remitted_at", "voided"])]

    def __str__(self):
        return f"{self.get_kind_display()} {self.tax_amount} ({self.user})"


class MobilePayment(models.Model):
    """One mobile-money request: M-Pesa (Kenya) or Airtel Money (Tanzania, Zambia). Deposit = collection,
    withdrawal = payout. `reference` is our id; M-Pesa callbacks are matched on `checkout_id`."""
    class Direction(models.TextChoices):
        DEPOSIT = "deposit", "Deposit"
        WITHDRAWAL = "withdrawal", "Withdrawal"

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for the network"
        APPROVAL = "approval", "Needs staff approval"
        SUCCESS = "success", "Completed"
        FAILED = "failed", "Failed"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="mobile_payments")
    direction = models.CharField(max_length=10, choices=Direction.choices)
    provider = models.CharField(max_length=12, default="airtel", help_text="mpesa | airtel | manual")
    country = models.CharField(max_length=2, default="ZM")
    method = models.CharField(max_length=20, default="airtel_zm", help_text="Payment method key, see core/countries.py")
    msisdn = models.CharField(max_length=15)
    amount = models.DecimalField(max_digits=12, decimal_places=2, help_text="Deposit: what the player pays. "
                                                                             "Withdrawal: what is sent to their phone.")
    reference = models.CharField(max_length=40, unique=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    provider_ref = models.CharField(max_length=64, blank=True, help_text="Airtel Money id / M-Pesa receipt")
    checkout_id = models.CharField(max_length=64, blank=True, db_index=True, help_text="M-Pesa CheckoutRequestID")
    message = models.CharField(max_length=255, blank=True)
    transaction = models.ForeignKey(Transaction, null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="mobile_payments")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "direction"])]

    def __str__(self):
        return f"{self.get_direction_display()} {self.amount} {self.msisdn} ({self.status})"
