"""
Remove the play money left over from demo mode before taking real payments.

While DEMO_PAYMENTS was on, every deposit was fake, so every balance is fake too. This command:
  * sets every player's wallet balance to 0 (with a "Balance adjustment" transaction in their history)
  * voids open sports bets without refunding them (they were paid for with demo money)
  * closes demo withdrawals waiting for approval

Shows what it would do by default; add --apply to do it. Staff accounts are skipped unless --include-staff.
"""
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from sports.models import SportsBet
from wallet import services
from wallet.models import MobilePayment, Transaction, Wallet


class Command(BaseCommand):
    help = "Zero all demo-mode balances and void open demo bets (dry run unless --apply)."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Actually make the changes")
        parser.add_argument("--include-staff", action="store_true", help="Also clear staff accounts")

    def handle(self, *args, apply=False, include_staff=False, **opts):
        wallets = Wallet.objects.filter(balance__gt=0).select_related("user")
        bets = SportsBet.objects.filter(status=SportsBet.Status.OPEN)
        pending = MobilePayment.objects.filter(status__in=[MobilePayment.Status.PENDING, MobilePayment.Status.APPROVAL])
        if not include_staff:
            wallets = wallets.filter(user__is_staff=False)
            bets = bets.filter(user__is_staff=False)
            pending = pending.filter(user__is_staff=False)

        total = sum((w.balance for w in wallets), Decimal(0))
        self.stdout.write(f"{wallets.count()} wallets holding {total:,.2f} (mixed currencies) in demo money")
        self.stdout.write(f"{bets.count()} open sports bets to void")
        self.stdout.write(f"{pending.count()} pending deposits / withdrawals to close")
        if not apply:
            self.stdout.write(self.style.WARNING("Dry run: nothing changed. Run again with --apply to clear it."))
            return

        with transaction.atomic():
            for w in wallets:
                services.debit(w.user, w.balance, Transaction.Kind.ADJUSTMENT, reference="DEMO-RESET",
                               note="Demo money removed: real payments are now live")
            bets.update(status=SportsBet.Status.VOID)
            Transaction.objects.filter(pk__in=pending.exclude(transaction=None).values("transaction_id")).update(
                status=Transaction.Status.FAILED)
            pending.update(status=MobilePayment.Status.FAILED, message="Closed when demo mode ended")
        self.stdout.write(self.style.SUCCESS("Done: all demo money cleared. Players start from 0 with real deposits."))
