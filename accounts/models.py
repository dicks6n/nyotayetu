import secrets
import string

from django.conf import settings
from django.db import models

from core import countries


def generate_referral_code():
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(7))


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    country = models.CharField(max_length=2, choices=countries.CHOICES, default=countries.default_code,
                               help_text="Sets the player's currency, payment methods, limits and taxes")
    phone = models.CharField(max_length=20, blank=True)
    referral_code = models.CharField(max_length=12, unique=True, default=generate_referral_code)
    referred_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="referrals"
    )
    referral_rewarded = models.BooleanField(default=False)
    sound_enabled = models.BooleanField(default=True)
    max_stake = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                    help_text="Risk team: cap this player's stake on every product (blank = normal limits)")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Profile({self.user})"
