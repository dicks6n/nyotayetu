from django.urls import path

from . import views

app_name = "wallet"
urlpatterns = [
    path("deposit/", views.deposit, name="deposit"),
    path("withdraw/", views.withdraw, name="withdraw"),
    path("transactions/", views.transactions, name="transactions"),
    path("airtel/<str:ref>/", views.payment, name="payment"),
    path("airtel/<str:ref>/status/", views.payment_status, name="payment_status"),
    path("airtel-callback/", views.airtel_callback, name="airtel_callback"),
    path("mpesa/callback/", views.mpesa_callback, name="mpesa_callback"),
]
