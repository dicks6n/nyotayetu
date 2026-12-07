"""All balance changes go through these helpers so every movement is recorded."""
from decimal import ROUND_DOWN, Decimal

from django.conf import settings
from django.db import transaction as db_transaction

from .models import Transaction, Wallet


class InsufficientFunds(Exception):
    pass


def money(value) -> Decimal:
    # str() first so floats from JSON (e.g. 1.2) don't become 1.1999… and round down.
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)


def get_wallet(user, lock=False) -> Wallet:
    qs = Wallet.objects.select_for_update() if lock else Wallet.objects
    wallet, _ = qs.get_or_create(user=user)
    return wallet


@db_transaction.atomic
def credit(user, amount, kind, reference="", note="", status=Transaction.Status.COMPLETED) -> Transaction:
    amount = money(amount)
    if amount <= 0:
        raise ValueError("Credit amount must be positive")
    wallet = get_wallet(user, lock=True)
    wallet.balance = money(wallet.balance + amount)
    wallet.save(update_fields=["balance", "updated_at"])
    return Transaction.objects.create(
        user=user, kind=kind, amount=amount, balance_after=wallet.balance,
        reference=reference, note=note, status=status,
    )


@db_transaction.atomic
def debit(user, amount, kind, reference="", note="", status=Transaction.Status.COMPLETED) -> Transaction:
    amount = money(amount)
    if amount <= 0:
        raise ValueError("Debit amount must be positive")
    wallet = get_wallet(user, lock=True)
    if wallet.balance < amount:
        raise InsufficientFunds("Insufficient balance")
    wallet.balance = money(wallet.balance - amount)
    wallet.save(update_fields=["balance", "updated_at"])
    return Transaction.objects.create(
        user=user, kind=kind, amount=-amount, balance_after=wallet.balance,
        reference=reference, note=note, status=status,
    )


# ---------------------------------------------------------------------------- gaming taxes (settings.TAX)
def _rate(key):
    return Decimal(str(settings.TAX[key]))


def tax_on(amount, key):
    """Tax rounded to the ngwee (half-up)."""
    from decimal import ROUND_HALF_UP
    return (Decimal(str(amount)) * _rate(key) / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@db_transaction.atomic
def deposit_with_tax(user, gross, reference="", note=""):
    """Gross Airtel Money deposit → wallet gets gross minus any deposit tax, recorded as owed to the tax authority."""
    from .models import TaxRecord
    gross = money(gross)
    tax = tax_on(gross, "DEPOSIT_TAX_PERCENT")
    dep = credit(user, gross, Transaction.Kind.DEPOSIT, reference=reference, note=note)
    if tax > 0:
        duty = debit(user, tax, Transaction.Kind.EXCISE_DUTY, reference=reference,
                     note=f"{settings.TAX['DEPOSIT_TAX_PERCENT']:g}% tax on deposit ({settings.TAX['AUTHORITY']})")
        TaxRecord.objects.create(user=user, kind=TaxRecord.Kind.EXCISE, transaction=duty, base_amount=gross,
                                 rate_percent=_rate("DEPOSIT_TAX_PERCENT"), tax_amount=tax, net_amount=gross - tax)
    return dep, tax, gross - tax


@db_transaction.atomic
def withdraw_with_tax(user, amount, reference="", phone=""):
    """Debit the full amount (pending until Airtel pays it); the player receives it minus any withholding tax."""
    from .models import TaxRecord
    amount = money(amount)
    tax = tax_on(amount, "WITHDRAWAL_TAX_PERCENT")
    net = amount - tax
    note = f"To Airtel Money {phone}" + (f": you receive {net:,.2f} after {settings.TAX['WITHDRAWAL_TAX_PERCENT']:g}% "
                                         f"withholding tax" if tax > 0 else "")
    tx = debit(user, amount, Transaction.Kind.WITHDRAWAL, reference=reference, status=Transaction.Status.PENDING,
               note=note)
    if tax > 0:
        TaxRecord.objects.create(user=user, kind=TaxRecord.Kind.WHT, transaction=tx, base_amount=amount,
                                 rate_percent=_rate("WITHDRAWAL_TAX_PERCENT"), tax_amount=tax, net_amount=net)
    return tx, tax, net


@db_transaction.atomic
def refund_withdrawal(tx):
    """A withdrawal that could not be paid: return the money and cancel the tax on it."""
    tx = Transaction.objects.select_for_update().get(pk=tx.pk)
    if tx.kind != Transaction.Kind.WITHDRAWAL or tx.status != Transaction.Status.PENDING:
        return False
    tx.status = Transaction.Status.FAILED
    tx.save(update_fields=["status"])
    credit(tx.user, -tx.amount, Transaction.Kind.WITHDRAWAL, reference=tx.reference, note="Withdrawal refunded")
    tx.tax_records.update(voided=True)
    return True


# ---------------------------------------------------------------------------- stake limits
class StakeError(Exception):
    pass


def validate_stake(user, amount, product_min=0, product_max=None):
    """Every bet on every product passes here: legal minimum, product limits, per-player limit."""
    amount = money(amount)
    floor = max(Decimal(str(settings.TAX["MIN_STAKE"])), Decimal(str(product_min or 0)))
    if amount < floor:
        raise StakeError(f"Minimum stake is {settings.CURRENCY} {floor:,.2f}".replace(".00", ""))
    if product_max is not None and amount > Decimal(str(product_max)):
        raise StakeError(f"Maximum stake is {settings.CURRENCY} {Decimal(str(product_max)):,.0f}")
    profile = getattr(user, "profile", None)
    if profile is not None and profile.max_stake is not None and amount > profile.max_stake:
        raise StakeError(f"Your maximum stake is {settings.CURRENCY} {profile.max_stake:,.0f}")
    return amount
