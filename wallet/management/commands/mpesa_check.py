"""
Diagnose M-Pesa deposits without showing any secrets.

    python manage.py mpesa_check            # settings + the last 10 M-Pesa deposits, and what Safaricom says now
    python manage.py mpesa_check --credit   # also credit any that Safaricom confirms as paid
"""
from django.core.management.base import BaseCommand

from wallet import mpesa, payments
from wallet.models import MobilePayment


class Command(BaseCommand):
    help = "Show M-Pesa settings (no secrets) and the status of recent M-Pesa deposits."

    def add_arguments(self, parser):
        parser.add_argument("--credit", action="store_true", help="Credit deposits Safaricom confirms as paid")
        parser.add_argument("--limit", type=int, default=10)

    def handle(self, *args, credit=False, limit=10, **opts):
        c = mpesa.cfg()
        self.stdout.write("== Settings ==")
        for k in ("ENVIRONMENT", "SHORTCODE", "PARTY_B", "TRANSACTION_TYPE"):
            self.stdout.write(f"  {k}: {c[k] or '(empty)'}")
        for k in ("CONSUMER_KEY", "CONSUMER_SECRET"):
            self.stdout.write(f"  {k}: {'set' if c[k] else 'MISSING'}")
        self.stdout.write(f"  PASSKEY: {'set' if mpesa.passkey() else 'MISSING'}")
        self.stdout.write(f"  CALLBACK_URL: {c['CALLBACK_URL'] or 'MISSING'}")
        self.stdout.write(f"  CALLBACK_TOKEN: {'set' if c['CALLBACK_TOKEN'] else 'MISSING (callbacks will be rejected)'}")

        self.stdout.write(f"\n== Last {limit} M-Pesa deposits ==")
        rows = MobilePayment.objects.filter(provider="mpesa", direction=MobilePayment.Direction.DEPOSIT)
        for mp in rows.select_related("user")[:limit]:
            self.stdout.write(f"\n{mp.reference}  {mp.user.username}  {mp.amount}  status={mp.status}  "
                              f"created={mp.created_at:%Y-%m-%d %H:%M}")
            self.stdout.write(f"  message: {mp.message or '-'}")
            if not mp.checkout_id:
                self.stdout.write("  no CheckoutRequestID: the PIN prompt was never sent")
                continue
            try:
                q = mpesa.stk_query(mp.checkout_id)
            except mpesa.MpesaError as exc:
                self.stdout.write(f"  Safaricom query error: {exc}")
                continue
            self.stdout.write(f"  Safaricom says: {q['status']} ({q['message']})")
            if credit and mp.status == MobilePayment.Status.PENDING and q["status"] != "pending":
                mp = payments.refresh_deposit(mp)
                self.stdout.write(self.style.SUCCESS(f"  -> now {mp.status}"))
