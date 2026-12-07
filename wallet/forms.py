from django import forms
from django.conf import settings

from core import phones


class AirtelNumberField(forms.CharField):
    """An Airtel Zambia number (097 / 077 / 057), returned normalised as 260XXXXXXXXX."""
    def __init__(self, **kwargs):
        kwargs.setdefault("widget", forms.TextInput(attrs={"placeholder": "097 123 4567", "inputmode": "tel",
                                                           "autocomplete": "tel"}))
        kwargs.setdefault("label", "Airtel Money number")
        super().__init__(**kwargs)

    def clean(self, value):
        value = super().clean(value)
        try:
            number = phones.normalize(value)
        except ValueError as exc:
            raise forms.ValidationError(str(exc))
        if not phones.is_airtel(number):
            raise forms.ValidationError("Only Airtel Money numbers are supported (097, 077 or 057).")
        return number


class DepositForm(forms.Form):
    phone = AirtelNumberField()
    amount = forms.DecimalField(
        min_value=settings.MIN_DEPOSIT, max_value=settings.MAX_DEPOSIT, decimal_places=2,
        widget=forms.NumberInput(attrs={"placeholder": "Amount", "step": "1"}),
    )


class WithdrawForm(forms.Form):
    phone = AirtelNumberField()
    amount = forms.DecimalField(
        min_value=settings.MIN_WITHDRAWAL, max_value=settings.MAX_WITHDRAWAL, decimal_places=2,
        widget=forms.NumberInput(attrs={"placeholder": "Amount", "step": "1"}),
    )
