from django import forms
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator

from core import countries


class MobileMoneyForm(forms.Form):
    """Deposit / withdrawal form for the player's own country: amount limits in their currency, and the
    phone number must be on the payment network they choose."""
    method = forms.ChoiceField(widget=forms.RadioSelect)
    phone = forms.CharField(label="Mobile money number",
                            widget=forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "tel"}))
    amount = forms.DecimalField(decimal_places=2, widget=forms.NumberInput(attrs={"placeholder": "Amount", "step": "1"}))
    direction = "deposit"

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.country = countries.for_user(user)
        from .payments import methods
        self.methods = methods(self.country)
        usable = [m for m in self.methods if getattr(m, self.direction + "s")]
        self.fields["method"].choices = [(m.key, m.name) for m in usable]
        if usable:
            self.fields["method"].initial = usable[0].key
        lo, hi = self.limits()
        self.fields["amount"].validators += [MinValueValidator(lo), MaxValueValidator(hi)]
        self.fields["amount"].widget.attrs.update(min=f"{lo:f}", max=f"{hi:f}")
        self.fields["phone"].widget.attrs["placeholder"] = {"KE": "0712 345 678", "TZ": "0754 123 456",
                                                             "ZM": "0977 123 456"}[self.country.code]

    def limits(self):
        if self.direction == "deposit":
            return self.country.money(settings.MIN_DEPOSIT), self.country.money(settings.MAX_DEPOSIT)
        return self.country.money(settings.MIN_WITHDRAWAL), self.country.money(settings.MAX_WITHDRAWAL)

    def clean(self):
        data = super().clean()
        method = next((m for m in self.methods if m.key == data.get("method")), None)
        if data.get("phone") and method:
            try:
                number = self.country.normalize(data["phone"])
            except ValueError as exc:
                self.add_error("phone", str(exc))
            else:
                if not method.accepts(number):
                    self.add_error("phone", f"That number isn't on {method.name}.")
                data["phone"] = number
        return data


class DepositForm(MobileMoneyForm):
    direction = "deposit"


class WithdrawForm(MobileMoneyForm):
    direction = "withdrawal"


class PhoneField(forms.CharField):
    """A mobile number for whichever country the form has chosen (normalised in the form's clean())."""
    def __init__(self, **kwargs):
        kwargs.setdefault("widget", forms.TextInput(attrs={"placeholder": "Mobile number", "inputmode": "tel",
                                                           "autocomplete": "tel"}))
        kwargs.setdefault("label", "Mobile number")
        super().__init__(**kwargs)
