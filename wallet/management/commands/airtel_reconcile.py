from django.core.management.base import BaseCommand

from wallet import payments
from wallet.models import MobilePayment


class Command(BaseCommand):
    help = ("Re-check pending Airtel Money deposits/withdrawals with Airtel (run every few minutes from cron). "
            "Nothing is marked failed unless Airtel says so, so a late PIN approval is still credited.")

    def handle(self, *args, **opts):
        pending = list(MobilePayment.objects.filter(status=MobilePayment.Status.PENDING))
        done = [payments.refresh(mp) for mp in pending]
        settled = sum(mp.status != MobilePayment.Status.PENDING for mp in done)
        self.stdout.write(f"Checked {len(pending)} pending payment(s); {settled} settled.")
