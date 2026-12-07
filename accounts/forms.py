from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User

from core import countries
from wallet.forms import PhoneField

from .models import Profile


class RegisterForm(UserCreationForm):
    country = forms.ChoiceField(choices=countries.CHOICES, initial=countries.default_code,
                                help_text="Sets your currency and how you deposit (M-Pesa in Kenya, Airtel Money in "
                                          "Tanzania and Zambia)")
    phone = PhoneField(help_text="The mobile money number you'll deposit from")
    referral_code = forms.CharField(required=False, max_length=12,
                                    widget=forms.TextInput(attrs={"placeholder": "Optional"}))
    age_confirm = forms.BooleanField(label="I am 18 years or older and accept the terms",
                                     error_messages={"required": "You must be 18+ to play."})

    field_order = ["country", "username", "phone", "password1", "password2", "referral_code", "age_confirm"]

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username",)

    def clean(self):
        data = super().clean()
        if data.get("phone") and data.get("country"):
            try:
                data["phone"] = countries.get(data["country"]).normalize(data["phone"])
            except ValueError as exc:
                self.add_error("phone", str(exc))
            else:
                if Profile.objects.filter(phone=data["phone"]).exists():
                    self.add_error("phone", "An account with this phone number already exists.")
        return data

    def clean_referral_code(self):
        code = self.cleaned_data.get("referral_code", "").strip().upper()
        if code and not Profile.objects.filter(referral_code=code).exists():
            raise forms.ValidationError("That referral code doesn't exist.")
        return code

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            profile = user.profile
            profile.phone = self.cleaned_data["phone"]
            profile.country = self.cleaned_data["country"]
            code = self.cleaned_data.get("referral_code")
            if code:
                profile.referred_by = Profile.objects.get(referral_code=code).user
            profile.save()
        return user


class LoginForm(AuthenticationForm):
    username = forms.CharField(widget=forms.TextInput(attrs={"placeholder": "Username", "autofocus": True}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={"placeholder": "Password"}))
